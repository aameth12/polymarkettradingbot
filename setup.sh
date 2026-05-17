#!/usr/bin/env bash
set -e

echo "=== Polymarket Whale Bot — Setup ==="

if ! command -v python3 &>/dev/null; then
  echo "ERROR: python3 not found. Install Python 3.9+ and re-run." && exit 1
fi

PYTHON_VERSION=$(python3 -c 'import sys; print(sys.version_info.minor)')
if [ "$PYTHON_VERSION" -lt 9 ]; then
  echo "ERROR: Python 3.9+ required (found 3.${PYTHON_VERSION})" && exit 1
fi

if [ ! -d "venv" ]; then
  python3 -m venv venv
  echo "Created virtual environment"
fi

source venv/bin/activate
pip install --upgrade pip -q
pip install -r requirements.txt -q
echo "Dependencies installed"

if [ ! -f ".env" ]; then
  cp .env.example .env
  echo "Created .env from .env.example — fill in your API keys before running"
else
  echo ".env already exists"
fi

mkdir -p data logs
echo "Directories ready"

echo ""
echo "=== Setup complete ==="
echo "Next steps:"
echo "  1. Edit .env with your API keys"
echo "  2. Run: source venv/bin/activate && python main.py"
echo "  3. (Optional) Install systemd service: sudo cp polymarket-bot.service /etc/systemd/system/"
echo "                                          sudo systemctl enable --now polymarket-bot"
