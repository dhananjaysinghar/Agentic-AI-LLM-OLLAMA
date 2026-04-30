#!/usr/bin/env bash
set -euo pipefail

APP_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$APP_DIR"

if [ ! -d ".venv" ]; then
  python3 -m venv .venv
  .venv/bin/pip install --upgrade pip
  .venv/bin/pip install -r requirements.txt
fi

if [ ! -f ".env" ]; then
  echo "No .env file found."
  echo "Creating Ollama defaults in .env."
  cp .env.example .env
  echo
fi

set -a
. ./.env
set +a

OLLAMA_URL="${LLM_BASE_URL:-http://localhost:11434}"
OLLAMA_MODEL="${LLM_MODEL:-llama3.2}"

if ! command -v ollama >/dev/null 2>&1; then
  echo "Ollama is not installed."
  echo "Install it from https://ollama.com, then run this launcher again."
  exit 1
fi

if ! curl -fsS "$OLLAMA_URL/api/tags" >/dev/null 2>&1; then
  echo "Starting Ollama at $OLLAMA_URL"
  ollama serve > /tmp/chainlit-mcp-ollama.log 2>&1 &
  sleep 3
fi

if ! curl -fsS "$OLLAMA_URL/api/tags" >/dev/null 2>&1; then
  echo "Ollama did not respond at $OLLAMA_URL."
  echo "Open the Ollama app manually, then run this launcher again."
  exit 1
fi

if ! ollama list | awk '{print $1}' | grep -qx "$OLLAMA_MODEL"; then
  echo "Pulling Ollama model: $OLLAMA_MODEL"
  ollama pull "$OLLAMA_MODEL"
fi

echo "Starting Chainlit on http://localhost:8000"
echo "Ollama is ready with model: $OLLAMA_MODEL"
echo "The MCP LLM backend starts automatically when Chainlit receives a message."

if command -v open >/dev/null 2>&1; then
  (sleep 2 && open "http://localhost:8000") >/dev/null 2>&1 &
fi

.venv/bin/python app.py
