#!/bin/bash
cd "$(dirname "$0")"
# update otomatis dari GitHub (kalau folder ini hasil git clone)
if [ -d .git ] && command -v git >/dev/null 2>&1; then
  echo "Memeriksa update CuciFoto..."
  git pull --ff-only -q origin main || true
fi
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
