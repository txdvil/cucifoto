@echo off
cd /d "%~dp0"
rem bersihkan file versi lama (nama lama: PilahFoto)
if exist "Jalankan PilahFoto (Windows).bat" del "Jalankan PilahFoto (Windows).bat" >nul 2>&1
if exist "Jalankan PilahFoto (Mac).command" del "Jalankan PilahFoto (Mac).command" >nul 2>&1
set PY=
py -3.12 --version >nul 2>&1 && set PY=py -3.12
if not defined PY py -3 --version >nul 2>&1 && set PY=py -3
if not defined PY python --version >nul 2>&1 && set PY=python
if not defined PY (
  echo.
  echo  Python belum terpasang atau tidak ditemukan.
  echo  Install Python 3.12 dari python.org dan centang "Add python.exe to PATH".
  echo.
  pause
  exit /b 1
)
if not exist .venv (
  echo Menyiapkan CuciFoto pertama kali, tunggu sebentar...
  %PY% -m venv .venv
  .venv\Scripts\python -m pip install -r requirements.txt
  if errorlevel 1 ( echo Gagal install library. Cek koneksi internet lalu coba lagi. & rmdir /s /q .venv & pause & exit /b 1 )
  echo Memasang pemisah background AI ^(opsional^)...
  .venv\Scripts\python -m pip install "rembg[cpu]"
  .venv\Scripts\python -m pip install pillow-heif
)
if not exist ".venv\Lib\site-packages\rembg" .venv\Scripts\python -m pip install -q "rembg[cpu]"
if not exist ".venv\Lib\site-packages\pillow_heif" .venv\Scripts\python -m pip install -q pillow-heif
rem Jalankan tanpa jendela cmd. Untuk melihat pesan error, jalankan dengan:  "Jalankan CuciFoto (Windows).bat" debug
if /i "%~1"=="debug" (
  .venv\Scripts\python app.py
  pause
  exit /b
)
start "" ".venv\Scripts\pythonw.exe" app.py
exit /b
