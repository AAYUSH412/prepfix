#!/bin/sh
# Start the PDF fixer's web page on this computer: http://127.0.0.1:8765
cd "$(dirname "$0")" || exit 1
command -v gs >/dev/null || { echo "Ghostscript missing. Mac: brew install ghostscript"; exit 1; }
if [ ! -x .venv/bin/python ]; then
  echo "Setting up Python (first run)..."
  uv venv -q --python 3.13 .venv && uv pip install -q --python .venv/bin/python -e ".[mcp]" || exit 1
fi
( sleep 1; open "http://127.0.0.1:${PORT:-8765}" 2>/dev/null || xdg-open "http://127.0.0.1:${PORT:-8765}" 2>/dev/null ) &
exec .venv/bin/python -m prepfix.server
