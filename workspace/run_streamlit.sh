#!/usr/bin/env bash
set -Eeuo pipefail

# 기본 경로/변수(비어 있으면 기본값으로 채움)
PROJECT_ROOT="$(cd "$(dirname "$0")" && pwd)"
: "${APP_HOME:=$PROJECT_ROOT}"
: "${PORT:=8501}"

LOG_DIR="${LOG_DIR:-$APP_HOME/log}"
ST_LOG="${ST_LOG:-$LOG_DIR/streamlit_run.log}"

# 로케일/파이썬 출력(UTF-8 고정)
export LANG="${LANG:-ko_KR.UTF-8}"
export LC_ALL="${LC_ALL:-ko_KR.UTF-8}"
export PYTHONIOENCODING=UTF-8
export PYTHONUTF8=1

# Ollama 주소 자동 설정(환경변수 우선 → 컨테이너명 → 게이트웨이 → 로컬)
if [ -z "${OLLAMA_BASE_URL:-}" ]; then
  if getent hosts ollama-server >/dev/null 2>&1; then
    export OLLAMA_BASE_URL="http://ollama-server:11434"
  else
    GW="$(ip route 2>/dev/null | awk '/default/ {print $3}' || true)"
    if [ -n "$GW" ]; then
      export OLLAMA_BASE_URL="http://$GW:11434"
    else
      export OLLAMA_BASE_URL="http://localhost:11434"
    fi
  fi
fi

# 로그 디렉터리 보장
mkdir -p "$LOG_DIR"

echo "[RUN] APP_HOME=$APP_HOME"
echo "[RUN] PORT=$PORT"
echo "[RUN] OLLAMA_BASE_URL=$OLLAMA_BASE_URL"
echo "[RUN] LOG=$ST_LOG"

# 기존 Streamlit 종료(없으면 무시) — pgrep 미탑재 환경 대비 ps 사용
if ps -ef | grep -E "streamlit .*app.py" | grep -v grep >/dev/null; then
  ps -ef | grep -E "streamlit .*app.py" | grep -v grep | awk '{print $2}' | xargs -r kill -9 || true
  sleep 1
fi

# 실행
cd "$APP_HOME"
# streamlit run "$APP_HOME/src/app.py" --server.port "$PORT" 2>&1 | tee -a "$ST_LOG"
nohup streamlit run "APP_HOME/src/app.py"−−server.port"PORT" >> "$ST_LOG" 2>&1 & disown
echo "[OK] Streamlit started in background. Log: $ST_LOG"

