#!/usr/bin/env bash
# Run the scene-graph MCP chat backend (serves the 3D viewer + POST /chat).
#
# Usage:
#   ./run_chat.sh              # start the server on :8000
#   PORT=8080 ./run_chat.sh    # custom port
#   ./run_chat.sh --setup      # create the 'scenegraph' env + install deps, then run
#   ./run_chat.sh --build      # rebuild scene_graph.json (habitat env) first, then run
#
# LLM: fill mcp_service/.env (see mcp_service/.env.example) for a real model;
#      without it the chat uses the rule-based fallback. Both call the real MCP tools.
set -euo pipefail
cd "$(dirname "$0")"

ENV=scenegraph
PORT="${PORT:-8000}"
DO_SETUP=0
DO_BUILD=0
for a in "$@"; do
  case "$a" in
    --setup) DO_SETUP=1 ;;
    --build) DO_BUILD=1 ;;
    -h|--help) sed -n '2,12p' "$0"; exit 0 ;;
    *) echo "unknown arg: $a (try --help)"; exit 1 ;;
  esac
done

if [ "$DO_SETUP" = 1 ]; then
  echo "==> creating conda env '$ENV' (python 3.11) + installing deps"
  conda create -n "$ENV" python=3.11 -y
  conda run -n "$ENV" pip install -r mcp_service/requirements.txt
fi

if ! conda env list | awk '{print $1}' | grep -qx "$ENV"; then
  echo "conda env '$ENV' not found. First run: ./run_chat.sh --setup"
  exit 1
fi

if [ "$DO_BUILD" = 1 ]; then
  echo "==> rebuilding scene_graph.json (habitat env)"
  conda run -n habitat python build_scene_graph.py
fi

if [ ! -f room_102344193/output/scene_graph.json ]; then
  echo "scene_graph.json missing. Run: ./run_chat.sh --build"
  echo "  (or: conda run -n habitat python build_scene_graph.py)"
  exit 1
fi

# Free the port if something is already listening (e.g. a previous run).
if lsof -ti ":$PORT" >/dev/null 2>&1; then
  echo "==> port $PORT busy; stopping the existing process"
  lsof -ti ":$PORT" | xargs kill -9 2>/dev/null || true
  sleep 1
fi

if [ -f mcp_service/.env ]; then
  echo "==> mcp_service/.env found -> real LLM (OpenAI protocol)"
else
  echo "==> no mcp_service/.env -> rule-based fallback (still calls MCP tools)"
fi
echo "==> starting on http://localhost:$PORT"
echo "    open: http://localhost:$PORT/output/scene_graph_viewer.html"
echo "    (Ctrl+C to stop)"

exec conda run --no-capture-output -n "$ENV" \
  python -m uvicorn mcp_service.app:app --host 127.0.0.1 --port "$PORT"
