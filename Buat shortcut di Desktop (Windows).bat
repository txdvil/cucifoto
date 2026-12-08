@echo off
cd /d "%~dp0"
if not exist .venv\Scripts\pythonw.exe (
  echo Jalankan dulu "Jalankan CuciFoto (Windows).bat" sekali supaya CuciFoto terpasang.
  pause
  exit /b 1
)
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0buat_shortcut.ps1" -Where "Desktop,Start"
echo.
echo Shortcut CuciFoto sudah dibuat di Desktop dan di Start Menu.
echo Cari "CuciFoto" lewat tombol Start. Untuk menyematkan ke taskbar:
echo klik kanan CuciFoto di Start, lalu pilih "Pin to taskbar".
pause
