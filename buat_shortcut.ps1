# Membuat shortcut CuciFoto (ikon + tanpa jendela cmd + ikut update otomatis)
# Pakai:  buat_shortcut.ps1 -Where "Desktop,Start"
param([string]$Where = 'Desktop,Start')
$dir = Split-Path -Parent $MyInvocation.MyCommand.Path
$wsh = New-Object -ComObject WScript.Shell
$places = @()
foreach ($w in ($Where -split ',')) {
  switch ($w.Trim().ToLower()) {
    'desktop' { $places += [Environment]::GetFolderPath('Desktop') }
    'start'   { $places += [Environment]::GetFolderPath('Programs') }
  }
}
foreach ($folder in $places) {
  $old = Join-Path $folder 'PilahFoto.lnk'
  if (Test-Path $old) { Remove-Item $old -Force }
  $path = Join-Path $folder 'CuciFoto.lnk'
  $lnk = $wsh.CreateShortcut($path)
  $lnk.TargetPath = Join-Path $env:WINDIR 'System32\wscript.exe'
  $lnk.Arguments = '"' + (Join-Path $dir 'start_cucifoto.vbs') + '"'
  $lnk.WorkingDirectory = $dir
  $lnk.IconLocation = (Join-Path $dir 'static\icon.ico') + ',0'
  $lnk.Description = 'CuciFoto - culling, edit & pas foto'
  $lnk.Save()
  Write-Output ('Shortcut dibuat: ' + $path)
}
