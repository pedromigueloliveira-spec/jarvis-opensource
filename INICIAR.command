#!/bin/bash
# Start JARVIS from this folder on macOS.
set -e
cd "$(dirname "$0")"
if [ -x ".venv/bin/python" ]; then
  PYTHON=".venv/bin/python"
elif command -v python3 >/dev/null 2>&1; then
  PYTHON="$(command -v python3)"
else
  echo "Python 3 não foi encontrado. Instale Python 3.11–3.13."
  read -r -p "Pressione Enter para fechar..."
  exit 1
fi
"$PYTHON" main.py
status=$?
if [ "$status" -ne 0 ]; then
  echo
  echo "O JARVIS terminou com erro (código $status)."
  read -r -p "Pressione Enter para fechar..."
fi
