#!/bin/sh
# Starts Propsmith on Linux and Mac. The first start downloads Python and Blender (about 250 to 400 MB).
cd "$(dirname "$0")" || exit 1
PATH="$HOME/.local/bin:$PATH"
if ! command -v uv >/dev/null 2>&1; then
  echo "Installing uv, a small tool that fetches Python and Blender for this folder..."
  curl -LsSf https://astral.sh/uv/install.sh | sh || { echo "uv could not be installed. Get it from https://docs.astral.sh/uv"; exit 1; }
fi
exec uv run --no-project propsmith/app.py
