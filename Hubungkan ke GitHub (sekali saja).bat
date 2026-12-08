@echo off
cd /d "%~dp0"
echo ==========================================================
echo   Hubungkan CuciFoto ke GitHub - cukup SEKALI saja
echo   Setelah ini CuciFoto update otomatis setiap dibuka.
echo ==========================================================
echo.
where git >nul 2>&1
if errorlevel 1 (
  echo Git belum terpasang di komputer ini.
  echo Halaman unduhan Git akan dibuka. Pasang dengan pilihan default,
  echo lalu jalankan file ini lagi.
  start https://git-scm.com/download/win
  pause
  exit /b 1
)
if not exist .git (
  git init -q
  git remote add origin https://github.com/txdvil/cucifoto.git
)
echo Mengambil versi terbaru dari GitHub...
echo Kalau muncul jendela login GitHub, masuk dengan akun yang punya akses ke repo cucifoto.
git fetch origin main
if errorlevel 1 (
  echo.
  echo Gagal mengambil dari GitHub. Cek koneksi internet dan login akun GitHub.
  pause
  exit /b 1
)
git reset -q --hard origin/main
git branch -M main >nul 2>&1
git branch --set-upstream-to=origin/main main >nul 2>&1
echo.
echo Selesai! Folder ini sudah terhubung ke GitHub.
echo Mulai sekarang setiap CuciFoto dibuka, versi terbaru diambil otomatis.
echo Jalankan juga "Buat shortcut di Desktop (Windows).bat" supaya ikon Desktop ikut update otomatis.
echo.
pause
