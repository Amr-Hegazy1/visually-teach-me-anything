#!/usr/bin/env bash
# Installs visually-teach-me-anything into ./.venv (macOS / Linux).
set -euo pipefail
cd "$(dirname "$0")/.."

pick_python() {
  for p in python3.12 python3.11 python3.10 python3 python; do
    if command -v "$p" >/dev/null 2>&1; then
      v=$("$p" -c 'import sys; print("%d.%d" % sys.version_info[:2])')
      case "$v" in 3.10|3.11|3.12) echo "$p"; return;; esac
    fi
  done
  for p in python3.13 python3; do
    command -v "$p" >/dev/null 2>&1 && { echo "$p"; return; }
  done
}

PY=$(pick_python || true)
if [ -z "${PY:-}" ]; then
  echo "Python 3.10-3.12 is required. Install it from https://www.python.org/downloads/ (or: brew install python@3.12)." >&2
  exit 1
fi
echo "Using $PY ($($PY --version))"

if [ "$(uname)" = "Linux" ]; then
  if ! pkg-config --exists pangocairo 2>/dev/null; then
    echo
    echo "NOTE: Manim (the Chalkboard engine) needs Cairo and Pango development files:"
    echo "  Debian/Ubuntu: sudo apt install -y libcairo2-dev libpango1.0-dev pkg-config python3-dev ffmpeg"
    echo "  Fedora:        sudo dnf install -y cairo-devel pango-devel pkgconf-pkg-config python3-devel"
    echo "  Arch:          sudo pacman -S cairo pango pkgconf"
    echo "Install them first if the next step fails while building manimpango or pycairo."
    echo
  fi
fi

if command -v uv >/dev/null 2>&1; then
  [ -d .venv ] || uv venv --python "$PY" .venv
  uv pip install --python .venv/bin/python -e ".[all]"
else
  [ -d .venv ] || "$PY" -m venv .venv
  .venv/bin/python -m pip install --upgrade pip
  if ! .venv/bin/python -m pip install -e ".[all]"; then
    echo
    echo "Full install failed (usually Manim's system libraries). Installing without Manim so Storybook still works."
    .venv/bin/python -m pip install -e ".[canvas]"
  fi
fi

echo "Downloading a headless Chromium for the Storybook engine…"
.venv/bin/python -m playwright install chromium || echo "(skipped: you can point Settings > Rendering at your Chrome instead)"

[ -f .env ] || cp .env.example .env

cat <<'MSG'

Installed. Next:

  source .venv/bin/activate
  # use your ChatGPT subscription (default connection):
  npm install -g @openai/codex && codex login
  vtma doctor
  vtma serve        # opens http://localhost:8765

MSG
