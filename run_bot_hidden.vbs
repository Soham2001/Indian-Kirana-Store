' Windowless shim for run_bot.cmd.
'
' Task Scheduler runs tasks as the interactive user in a visible console, which
' would leave a black cmd window open on the desktop for as long as the bot
' runs. wscript.exe has no console of its own, so launching the batch file from
' here with window style 0 keeps it fully hidden.
'
' The third argument (True) makes this script wait for the bot to exit, so the
' task's restart-on-failure policy still sees the real exit code instead of
' this shim returning immediately.

Dim shell, fso, here
Set shell = CreateObject("WScript.Shell")
Set fso = CreateObject("Scripting.FileSystemObject")
here = fso.GetParentFolderName(WScript.ScriptFullName)

WScript.Quit shell.Run("""" & here & "\run_bot.cmd""", 0, True)
