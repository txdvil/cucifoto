' Menjalankan CuciFoto tanpa jendela cmd (dipakai shortcut Desktop & Start), termasuk update otomatis.
' Catatan: file .bat dijalankan langsung (tidak lewat "cmd /c") karena namanya mengandung tanda kurung,
' yang membuat cmd /c membuang tanda kutip dan gagal menemukan file.
Set fso = CreateObject("Scripting.FileSystemObject")
Set sh = CreateObject("WScript.Shell")
folder = fso.GetParentFolderName(WScript.ScriptFullName)
sh.CurrentDirectory = folder
bat = folder & "\Jalankan CuciFoto (Windows).bat"
If Not fso.FileExists(bat) Then
  MsgBox "File peluncur tidak ditemukan:" & vbCrLf & bat, vbExclamation, "CuciFoto"
  WScript.Quit 1
End If
sh.Run Chr(34) & bat & Chr(34), 0, False
