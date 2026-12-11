@echo off
rem Peluncur dijalankan dari salinan sementara, supaya update otomatis boleh mengganti file ini
if /i not "%~1"=="_run" (
  copy /y "%~f0" "%TEMP%\cucifoto_launch.bat" >nul
  "%TEMP%\cucifoto_launch.bat" _run "%~dp0" %1
  exit /b
)
cd /d "%~2"
echo [%date% %time%] peluncur mulai di "%cd%" > peluncur.log
rem bersihkan file versi lama (nama lama: PilahFoto)
if exist "Jalankan PilahFoto (Windows).bat" del "Jalankan PilahFoto (Windows).bat" >nul 2>&1
if exist "Jalankan PilahFoto (Mac).command" del "Jalankan PilahFoto (Mac).command" >nul 2>&1

rem ---- update otomatis dari GitHub (kalau folder ini sudah dihubungkan) ----
rem folder aplikasi disamakan persis dengan GitHub; foto, .venv dan log tidak tersentuh
if exist .git (
  where git >nul 2>&1 && (
    echo Memeriksa update CuciFoto...
    git fetch -q origin main >nul 2>&1 && git reset -q --hard origin/main >nul 2>&1 && (
      echo [%time%] update GitHub OK >> peluncur.log
    ) || (
      echo [%time%] update GitHub dilewati ^(offline/gagal^) >> peluncur.log
    )
  )
)

set PY=
py -3.12 --version >nul 2>&1 && set PY=py -3.12
if not defined PY py -3 --version >nul 2>&1 && set PY=py -3
if not defined PY python --version >nul 2>&1 && set PY=python
if not defined PY (
  echo [%time%] GAGAL: Python tidak ditemukan >> peluncur.log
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
  copy /y requirements.txt .venv\requirements.terpasang >nul
  echo Memasang pemisah background AI ^(opsional^)...
  .venv\Scripts\python -m pip install "rembg[cpu]"
  .venv\Scripts\python -m pip install pillow-heif
)
rem library baru dari update: pasang kalau requirements.txt berubah
fc /b requirements.txt .venv\requirements.terpasang >nul 2>&1
if errorlevel 1 (
  echo Memasang library baru untuk versi terbaru...
  .venv\Scripts\python -m pip install -q -r requirements.txt && copy /y requirements.txt .venv\requirements.terpasang >nul
)
if not exist ".venv\Lib\site-packages\rembg" .venv\Scripts\python -m pip install -q "rembg[cpu]"
if not exist ".venv\Lib\site-packages\pillow_heif" .venv\Scripts\python -m pip install -q pillow-heif

rem shortcut di Start Menu dibuat otomatis kalau belum ada
if not exist "%APPDATA%\Microsoft\Windows\Start Menu\Programs\CuciFoto.lnk" (
  powershell -NoProfile -ExecutionPolicy Bypass -File "buat_shortcut.ps1" -Where "Start" >nul 2>&1
)

rem Jalankan tanpa jendela cmd. Untuk melihat pesan error, jalankan dengan:  "Jalankan CuciFoto (Windows).bat" debug
if /i "%~3"=="debug" (
  .venv\Scripts\python app.py
  pause
  exit /b
)
if not exist ".venv\Scripts\pythonw.exe" (
  echo [%time%] GAGAL: .venv belum lengkap >> peluncur.log
  exit /b 1
)
echo [%time%] menjalankan aplikasi >> peluncur.log
start "" ".venv\Scripts\pythonw.exe" app.py
exit /b
