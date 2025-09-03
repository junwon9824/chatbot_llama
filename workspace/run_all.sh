#!/usr/bin/env bash
GW=$(ip route | awk '/default/ {print $3}')
export OLLAMA_BASE_URL="http://ollama-server:11434"

set -Eeuo pipefail

PROJECT_ROOT="$(cd "$(dirname "$0")" && pwd)"
APP_HOME="$PROJECT_ROOT"
DB_DIR="$APP_HOME/data/chroma_db_store"
PY_LOG="$APP_HOME/log/prepare_data_test_run.log"
ST_LOG="$APP_HOME/log/streamlit_run.log"
PORT="${PORT:-8501}"

export LANG=C.UTF-8
export LC_ALL=C.UTF-8
export PYTHONIOENCODING=UTF-8
export PYTHONUTF8=1

mkdir -p "$APP_HOME/log"

if [ -z "${GITLAB_PRIVATE_TOKEN:-}" ]; then
  echo "오류: GITLAB_PRIVATE_TOKEN 환경변수가 없습니다."
  exit 1
fi

echo "[1/4] 기존 벡터 DB 제거: $DB_DIR"
rm -rf "$DB_DIR"

echo "[2/4] 데이터 준비(다운로드→청크→인덱싱) 시작..."
python -u "$APP_HOME/src/prepare_data.py" 2>&1 | tee "$PY_LOG"

if [ ! -d "$DB_DIR" ]; then
  echo "오류: 벡터 DB 디렉터리가 생성되지 않았습니다: $DB_DIR"
  echo "자세한 내용은 로그 확인: $PY_LOG"
  exit 2
fi

echo "[3/4] 준비 완료. 로그: $PY_LOG"
echo "[4/4] Streamlit 실행 (포트: $PORT)"
streamlit run "$APP_HOME/src/app.py" --server.port "$PORT" 2>&1 | tee -a "$ST_LOG"
