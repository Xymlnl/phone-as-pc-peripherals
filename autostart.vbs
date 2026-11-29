Set sh = CreateObject("WScript.Shell")
Set fso = CreateObject("Scripting.FileSystemObject")
base = fso.GetParentFolderName(WScript.ScriptFullName)
sh.CurrentDirectory = base
exe = base & "\runtime\python\pythonw.exe"
If Not fso.FileExists(exe) Then exe = base & "\.venv\Scripts\pythonw.exe"
script = base & "\agent.py"
If Not fso.FileExists(exe) Then exe = "pythonw.exe"
sh.Run """" & exe & """ """ & script & """", 0, False
