' 手机副屏守护进程（开机自动运行，隐藏窗口）
Set sh = CreateObject("WScript.Shell")
sh.CurrentDirectory = "F:\dsh综合\phone-monitor"
exe = "F:\dsh综合\phone-monitor\.venv\Scripts\pythonw.exe"
script = "F:\dsh综合\phone-monitor\agent.py"
sh.Run """" & exe & """ """ & script & """", 0, False
