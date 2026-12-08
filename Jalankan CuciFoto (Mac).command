#!/bin/bash
cd "$(dirname "$0")"
if [ ! -d .venv ]; then
  echo "Menyiapkan CuciFoto pertama kali, tunggu sebentar..."
  python3 -m venv .venv
  .venv/bin/pip install -r requirements.txt
  echo "Memasang pemisah background AI (opsional)..."
  .venv/bin/pip install "rembg[cpu]"
  .venv/bin/pip install pillow-heif
fi
.venv/bin/python -c "import rembg" 2>/dev/null || .venv/bin/pip install -q "rembg[cpu]"
.venv/bin/python app.py
