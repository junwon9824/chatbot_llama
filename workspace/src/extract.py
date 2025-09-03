# -*- coding: utf-8 -*-

from pathlib import Path

# 선택적 의존성: 있으면 사용, 없으면 건너뜀
_HAS_PYMUPDF = False
_HAS_PDFPLUMBER = False

try:
    import fitz  # PyMuPDF
    _HAS_PYMUPDF = True
except Exception:
    pass

try:
    import pdfplumber
    _HAS_PDFPLUMBER = True
except Exception:
    pass

import PyPDF2
from docx import Document
from langchain.text_splitter import RecursiveCharacterTextSplitter


def _normalize_text(s: str) -> str:
    if not s:
        return ""
    s = s.replace("\r\n", "\n").replace("\r", "\n")
    return "\n".join(line.strip() for line in s.split("\n")).strip()


def extract_text_from_pdf(pdf_path: str) -> str:
    text = ""

    # 1) PyMuPDF
    if _HAS_PYMUPDF:
        try:
            with fitz.open(pdf_path) as doc:
                parts = [page.get_text("text") or "" for page in doc]
                text = "\n".join(parts)
        except Exception as e:
            print(f"[WARN] PyMuPDF 추출 실패({pdf_path}): {e}")

    # 2) pdfplumber
    if not text and _HAS_PDFPLUMBER:
        try:
            with pdfplumber.open(pdf_path) as pdf:
                parts = [(pg.extract_text() or "") for pg in pdf.pages]
                text = "\n".join(parts)
        except Exception as e:
            print(f"[WARN] pdfplumber 추출 실패({pdf_path}): {e}")

    # 3) PyPDF2
    if not text:
        try:
            with open(pdf_path, "rb") as f:
                reader = PyPDF2.PdfReader(f)
                parts = []
                for p in reader.pages:
                    try:
                        parts.append(p.extract_text() or "")
                    except Exception:
                        parts.append("")
                text = "\n".join(parts)
        except Exception as e:
            print(f"[ERROR] PyPDF2 추출 실패({pdf_path}): {e}")

    return _normalize_text(text)


def extract_text_from_docx(docx_path: str) -> str:
    """문단 + 테이블 텍스트까지 추출(표 기반 문서 대응)."""
    try:
        doc = Document(docx_path)
        parts = []

        # 본문 단락
        parts.extend(p.text for p in doc.paragraphs if p.text)

        # 표 안 텍스트
        for table in doc.tables:
            for row in table.rows:
                for cell in row.cells:
                    if cell.text:
                        parts.append(cell.text)

        text = "\n".join(parts)
        return _normalize_text(text)
    except Exception as e:
        print(f"[ERROR] DOCX 추출 실패({docx_path}): {e}")
        return ""


def load_and_chunk_documents(
    doc_dir: str,
    chunk_size: int = 500,
    chunk_overlap: int = 50,
    allowed_exts: tuple = (".pdf", ".docx"),
):
    """
    지정 폴더에서 허용 확장자 파일만 로드하여 텍스트 추출 후 청크로 변환합니다.
    반환값: langchain.schema.Document 리스트
    """
    base = Path(doc_dir)
    if not base.exists():
        print(f"[WARN] 입력 디렉터리가 없습니다: {base.resolve()}")
        return []

    # 대상 파일 수집
    targets = []
    for ext in allowed_exts:
        targets.extend(base.rglob(f"*{ext}"))

    if not targets:
        print(f"[WARN] 처리할 파일이 없습니다: {base.resolve()}")
        return []

    splitter = RecursiveCharacterTextSplitter(
        chunk_size=chunk_size,
        chunk_overlap=chunk_overlap,
        length_function=len,
        add_start_index=True,
    )

    all_documents = []
    for p in targets:
        path = str(p)
        ext = p.suffix.lower()

        try:
            if ext == ".pdf":
                text = extract_text_from_pdf(path)
            elif ext == ".docx":
                text = extract_text_from_docx(path)
            else:
                continue

            if not text:
                print(f"[INFO] 내용 비어 건너뜀: {path}")
                continue

            docs = splitter.create_documents(
                texts=[text],
                metadatas=[{"source": path}],
            )
            all_documents.extend(docs)

        except Exception as e:
            print(f"[ERROR] 처리 실패({path}): {e}")

    print(f"[INFO] 총 청크 수: {len(all_documents)} (파일 수: {len(targets)})")
    return all_documents
