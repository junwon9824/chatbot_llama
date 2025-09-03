# -*- coding: utf-8 -*-
"""
GitLab 문서 다운로드 → 문서 청크화 → 임베딩 → Chroma DB 적재
- archive(압축본) 우선 다운로드(매우 빠름) + 파일 단위 병렬 폴백
- 확장자 필터, 전체 트리 조회(페이지네이션), raw/base64 폴백
- 최신 Chroma 연동(persist() 호출 없음, persist_directory 지정만으로 영속화)
- Chromadb–sqlite3 호환(pysqlite3 remap)
- 호스트/컨테이너 겸용 경로(프로젝트 루트 자동 인식, 환경변수로 덮어쓰기 가능)
"""

import os
import sys
import base64
from io import BytesIO
import tarfile
from pathlib import Path
from typing import List, Dict, Any
from concurrent.futures import ThreadPoolExecutor, as_completed

# 표준 출력/에러 UTF-8 고정(안전장치)
os.environ.setdefault("PYTHONIOENCODING", "utf-8")
os.environ.setdefault("PYTHONUTF8", "1")
try:
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")
except Exception:
    pass

# Chroma–sqlite3 이슈 우회: chroma 관련 import보다 먼저
os.environ.setdefault("SQLITE_IGNORE_SQLITE_VERSION_CHECK", "1")
try:
    import pysqlite3  # pip install pysqlite3-binary
    sys.modules["sqlite3"] = pysqlite3
except ImportError:
    print("WARNING: 'pysqlite3-binary' 미설치. 시스템 sqlite3 사용(Chroma 오류 가능성).")

# 외부 의존
import gitlab  # pip install python-gitlab

# 내부: PDF/DOCX 로딩·청크화
from extract import load_and_chunk_documents

# 임베딩/벡터DB
try:
    # 경고 최소화를 원하시면: pip install -U langchain-huggingface
    from langchain_huggingface import HuggingFaceEmbeddings
    _USE_HF = True
except Exception:
    from langchain_community.embeddings import SentenceTransformerEmbeddings
    _USE_HF = False

from langchain_chroma import Chroma

# --------------------------
# 경로/환경 설정(호스트/컨테이너 겸용)
# --------------------------
ROOT = Path(__file__).resolve().parents[1]  # 프로젝트 루트(…/workspace)

# GitLab 설정(환경변수로 덮어쓰기 가능)
GITLAB_URL = os.getenv("GITLAB_URL", "https://gitlab.inance.co.kr/")
GITLAB_PRIVATE_TOKEN = os.getenv("GITLAB_PRIVATE_TOKEN")
GITLAB_PROJECT_ID = os.getenv("GITLAB_PROJECT_ID", "160")
GITLAB_BRANCH = os.getenv("GITLAB_BRANCH", "main")  # 비우면 default_branch 사용

# 디렉터리/컬렉션
LOCAL_DOWNLOAD_DIR = os.getenv("LOCAL_DOWNLOAD_DIR", str(ROOT / "documents_from_gitlab"))
PERSIST_DIRECTORY = os.getenv("PERSIST_DIRECTORY", str(ROOT / "data" / "chroma_db_store"))
COLLECTION_NAME = os.getenv("COLLECTION_NAME", "gitlab_docs")

# 다운로드 대상 확장자(다운로드는 넓게, 파싱은 extract.py에서 .pdf/.docx 제한)
ALLOWED_EXTS = (".pdf", ".docx", ".doc", ".hwp", ".xlsx", ".pptx")

# 병렬 다운로드 워커 수(환경변수로 조정 가능)
MAX_WORKERS = int(os.getenv("DL_MAX_WORKERS", "12"))

# --------------------------
# GitLab 유틸
# --------------------------
def _list_repo_files(project, branch: str) -> List[Dict[str, Any]]:
    """저장소 전체 트리(재귀) 조회. 버전별 파라미터 차이 대응."""
    try:
        return project.repository_tree(path="", ref=branch, recursive=True, get_all=True)
    except TypeError:
        try:
            return project.repository_tree(path="", ref=branch, recursive=True, all=True)
        except TypeError:
            all_items, page = [], 1
            while True:
                chunk = project.repository_tree(path="", ref=branch, recursive=True, per_page=100, page=page)
                if not chunk:
                    break
                all_items.extend(chunk)
                page += 1
            return all_items

def _download_raw(gl, project, branch: str, rel: str) -> bytes:
    """raw 엔드포인트로 파일 다운로드."""
    from urllib.parse import quote
    encoded = quote(rel, safe="")  # '/' 포함 완전 인코딩
    resp = gl.http_get(
        f"/projects/{project.id}/repository/files/{encoded}/raw",
        query={"ref": branch},
        streamed=True,
    )
    # bytes로 통일
    if isinstance(resp, (bytes, bytearray)):
        return resp
    if hasattr(resp, "content") and resp.content is not None:
        return resp.content
    if hasattr(resp, "body") and resp.body is not None:
        return resp.body
    if hasattr(resp, "iter_content"):
        chunks = []
        for ch in resp.iter_content(chunk_size=1024 * 1024):
            if ch:
                chunks.append(ch)
        return b"".join(chunks)
    # 마지막 폴백(혹시 모를 str)
    if isinstance(resp, str):
        return resp.encode("utf-8", "replace")
    raise RuntimeError("raw 응답에서 바이트 데이터를 추출하지 못했습니다.")

def _download_content(project, branch: str, rel: str) -> bytes:
    """files.get(content base64) 다운로드."""
    pf = project.files.get(file_path=rel, ref=branch)
    return base64.b64decode(pf.content)

def _download_one_parallel(gl, project, branch: str, rel: str, base_dir: str) -> None:
    """단일 파일 다운로드(병렬 워커용): raw → content 폴백."""
    dst = Path(base_dir) / rel
    dst.parent.mkdir(parents=True, exist_ok=True)
    last_err = None
    # 1) raw
    try:
        data = _download_raw(gl, project, branch, rel)
        with open(dst, "wb") as f:
            f.write(data)
        return
    except Exception as e:
        last_err = e
    # 2) base64 content
    try:
        data = _download_content(project, branch, rel)
        with open(dst, "wb") as f:
            f.write(data)
        return
    except Exception as e:
        last_err = e
    raise RuntimeError(last_err or "unknown download error")

def download_gitlab_documents_parallel(gl_url: str, gl_token: str, project_id: str, branch_name: str, local_dir: str) -> bool:
    """파일 단위 병렬 다운로드."""
    if not gl_token:
        print("오류: GITLAB_PRIVATE_TOKEN 미설정.")
        return False

    gl = gitlab.Gitlab(gl_url, private_token=gl_token)
    try:
        project = gl.projects.get(project_id)
    except Exception as e:
        print(f"오류: 프로젝트 조회 실패: {e}")
        return False

    if not branch_name:
        try:
            branch_name = project.default_branch or "main"
        except Exception:
            branch_name = "main"

    dl_dir = Path(local_dir)
    if dl_dir.exists():
        import shutil
        shutil.rmtree(dl_dir)
    dl_dir.mkdir(parents=True, exist_ok=True)

    print(f"GitLab 프로젝트 '{project.name}' 병렬 다운로드 시작 (브랜치: {branch_name}, 워커={MAX_WORKERS})...")

    files = _list_repo_files(project, branch_name)
    blobs = [f for f in files if f.get("type") == "blob"]
    targets = [f for f in blobs if f["name"].lower().endswith(ALLOWED_EXTS)]
    print(f"트리 항목={len(files)}, 파일(blob)={len(blobs)}, 대상 확장자={len(targets)}")

    ok = fail = 0
    with ThreadPoolExecutor(max_workers=MAX_WORKERS) as ex:
        futs = {}
        for t in targets:
            rel = t["path"]
            futs[ex.submit(_download_one_parallel, gl, project, branch_name, rel, local_dir)] = rel
        for i, fut in enumerate(as_completed(futs), 1):
            rel = futs[fut]
            try:
                fut.result()
                ok += 1
            except Exception as e:
                print(f"   -> 다운로드 실패: {rel} ({e})")
                fail += 1
            if i % 50 == 0:
                print(f"   -> 진행: {i}/{len(targets)} (성공={ok}, 실패={fail})")

    print(f"다운로드 결과(병렬): 성공={ok}, 실패={fail}")
    return ok > 0

def download_gitlab_documents_via_archive(gl_url: str, gl_token: str, project_id: str, branch_name: str, local_dir: str) -> bool:
    """저장소 압축본(archive.tar.gz)으로 한 번에 받아 필요한 확장자만 추출."""
    if not gl_token:
        print("오류: GITLAB_PRIVATE_TOKEN 미설정.")
        return False

    gl = gitlab.Gitlab(gl_url, private_token=gl_token)
    try:
        project = gl.projects.get(project_id)
    except Exception as e:
        print(f"오류: 프로젝트 조회 실패: {e}")
        return False

    if not branch_name:
        try:
            branch_name = project.default_branch or "main"
        except Exception:
            branch_name = "main"

    dl_dir = Path(local_dir)
    if dl_dir.exists():
        import shutil
        shutil.rmtree(dl_dir)
    dl_dir.mkdir(parents=True, exist_ok=True)

    print(f"GitLab 프로젝트 '{project.name}' archive 다운로드 시작 (브랜치: {branch_name})...")
    # 1) archive 요청
    try:
        resp = gl.http_get(
            f"/projects/{project.id}/repository/archive.tar.gz",
            query={"sha": branch_name},
            streamed=True,
        )
    except Exception as e:
        print(f"오류: archive 다운로드 실패: {e}")
        return False

    # 2) bytes로 통일
    data_bytes = None
    try:
        if isinstance(resp, (bytes, bytearray)):
            data_bytes = resp
        elif hasattr(resp, "content") and resp.content is not None:
            data_bytes = resp.content
        elif hasattr(resp, "body") and resp.body is not None:
            data_bytes = resp.body
        elif hasattr(resp, "iter_content"):
            chunks = []
            for ch in resp.iter_content(chunk_size=1024 * 1024):
                if ch:
                    chunks.append(ch)
            data_bytes = b"".join(chunks)
        elif isinstance(resp, str):
            data_bytes = resp.encode("utf-8", "replace")
    except Exception as e:
        print(f"오류: archive 응답 처리 실패: {e}")
        return False

    if not data_bytes:
        print("오류: archive 응답에서 바이트 데이터를 추출하지 못했습니다.")
        return False

    # 3) 필요한 확장자만 안전하게 추출
    try:
        count = 0
        lower_exts = tuple(ext.lower() for ext in ALLOWED_EXTS)
        with tarfile.open(fileobj=BytesIO(data_bytes), mode="r:gz") as tf:
            for m in tf.getmembers():
                if not m.isfile():
                    continue
                name_lower = m.name.lower()
                if not name_lower.endswith(lower_exts):
                    continue
                src = tf.extractfile(m)
                if not src:
                    continue
                # tar 내부는 보통 "topdir/..." 구조 → prefix 제거
                rel = m.name.split("/", 1)[1] if "/" in m.name else m.name
                dst = Path(local_dir) / rel
                dst.parent.mkdir(parents=True, exist_ok=True)
                with open(dst, "wb") as out:
                    out.write(src.read())
                count += 1
        if count == 0:
            print("경고: archive 내 대상 확장자 파일이 없습니다.")
        else:
            print(f"archive 추출 완료. 대상 파일 수: {count}")
        return count > 0
    except Exception as e:
        print(f"오류: archive 추출 실패: {e}")
        return False

# --------------------------
# 파이프라인
# --------------------------
def prepare_chatbot_data_from_gitlab() -> None:
    # 1) 다운로드 (archive 우선 → 실패 시 병렬 폴백)
    print("1. GitLab 문서 다운로드 시작...")
    ok = download_gitlab_documents_via_archive(
        GITLAB_URL, GITLAB_PRIVATE_TOKEN, GITLAB_PROJECT_ID, GITLAB_BRANCH, LOCAL_DOWNLOAD_DIR
    )
    if not ok:
        print("archive 방식 실패 → 파일 단위 병렬 다운로드로 폴백합니다.")
        ok = download_gitlab_documents_parallel(
            GITLAB_URL, GITLAB_PRIVATE_TOKEN, GITLAB_PROJECT_ID, GITLAB_BRANCH, LOCAL_DOWNLOAD_DIR
        )
    if not ok:
        print("GitLab 문서 다운로드 실패. 데이터 준비 중단.")
        return

    # 2) 청크화 (extract.py: .pdf/.docx만 처리)
    print("2. 다운로드된 문서 로드 및 청크화 시작...")
    try:
        documents = load_and_chunk_documents(LOCAL_DOWNLOAD_DIR)
    except Exception as e:
        print(f"오류: 문서 로드/청크화 실패: {e}")
        return

    if not documents:
        print(f"경고: '{LOCAL_DOWNLOAD_DIR}'에서 처리할 문서가 없습니다.")
        return
    print(f"   -> 총 {len(documents)}개의 문서 청크 생성 완료.")

    # 3) 임베딩
    print("3. 임베딩 모델 로드...")
    try:
        if _USE_HF:
            embeddings = HuggingFaceEmbeddings(model_name="sentence-transformers/all-MiniLM-L6-v2")
        else:
            embeddings = SentenceTransformerEmbeddings(model_name="all-MiniLM-L6-v2")
    except Exception as e:
        print(f"오류: 임베딩 모델 로드 실패: {e}")
        return

    # 4) 벡터 DB 적재(자동 영속화)
    print("4. 벡터 데이터베이스 인덱싱 시작...")
    try:
        os.makedirs(PERSIST_DIRECTORY, exist_ok=True)
        _ = Chroma.from_documents(
            documents=documents,
            embedding=embeddings,
            persist_directory=PERSIST_DIRECTORY,
            collection_name=COLLECTION_NAME,
        )
        # 최신 Chroma는 persist() 메서드가 없습니다.
        print(f"   -> 벡터 DB 생성 및 저장 완료: {PERSIST_DIRECTORY} (컬렉션: {COLLECTION_NAME})")
    except Exception as e:
        print(f"오류: 벡터 DB 생성/저장 실패: {e}")

if __name__ == "__main__":
    prepare_chatbot_data_from_gitlab()
