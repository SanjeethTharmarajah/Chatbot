
Option Explicit

Dim fso, shell
Dim folder, python, appfile
Dim command, logFile

Set fso = CreateObject("Scripting.FileSystemObject")
Set shell = CreateObject("WScript.Shell")

folder = fso.GetParentFolderName(WScript.ScriptFullName)

python = folder & "\.venv\Scripts\python.exe"
appfile = folder & "\voice_assistant.py"
logFile = folder & "\sanjaybot.log"

If Not fso.FileExists(python) Then
    MsgBox "Python not found: " & python, 16, "SANJAYBOT"
    WScript.Quit
End If

If Not fso.FileExists(appfile) Then
    MsgBox "Application not found: " & appfile, 16, "SANJAYBOT"
    WScript.Quit
End If

' Set project working directory
shell.CurrentDirectory = folder

' Launch Python and save diagnostic output
command = "cmd.exe /d /c " & _
          """" & """" & python & """" & _
          " " & """" & appfile & """" & _
          " >> " & """" & logFile & """" & _
          " 2>&1" & """"

' 0 = completely hidden, False = do not wait
shell.Run command, 0, False

Set shell = Nothing
Set fso = Nothing
