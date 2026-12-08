' Menjalankan CuciFoto tanpa jendela cmd (dipakai shortcut Desktop), termasuk update otomatis.
Set sh = CreateObject("WScript.Shell")
sh.CurrentDirectory = CreateObject("Scripting.FileSystemObject").GetParentFolderName(WScript.ScriptFullName)
sh.Run "cmd /c ""Jalankan CuciFoto (Windows).bat""", 0, False
