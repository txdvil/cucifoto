@echo off
cd /d "%~dp0"
if not exist .venv\Scripts\pythonw.exe (
  echo Jalankan dulu "Jalankan CuciFoto (Windows).bat" sekali supaya CuciFoto terpasang.
  pause
  exit /b 1
)
powershell -NoProfile -ExecutionPolicy Bypass -Command "$d=[Environment]::GetFolderPath('Desktop'); $o=Join-Path $d 'PilahFoto.lnk'; if(Test-Path $o){Remove-Item $o}; $s=(New-Object -ComObject WScript.Shell).CreateShortcut((Join-Path $d 'CuciFoto.lnk')); $s.TargetPath=(Join-Path $env:WINDIR 'System32\wscript.exe'); $s.Arguments='\"%~dp0start_cucifoto.vbs\"'; $s.WorkingDirectory='%~dp0'; $s.IconLocation='%~dp0static\icon.ico,0'; $s.Description='CuciFoto'; $s.Save()"
echo Shortcut CuciFoto (dengan ikon) sudah dibuat di Desktop.
echo Shortcut ini membuka CuciFoto tanpa jendela cmd dan ikut update otomatis.
pause
