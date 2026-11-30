
Set fso = CreateObject("Scripting.FileSystemObject")
Set shell = CreateObject("WScript.Shell")

folder = fso.GetParentFolderName(WScript.ScriptFullName)

pythonw = folder & "\.venv\Scripts\pythonw.exe"
appfile = folder & "\voice_assistant.py"

If Not fso.FileExists(pythonw) Then
    MsgBox "Python virtual environment not found!", 16, "SANJAYBOT"
    WScript.Quit
End If

If Not fso.FileExists(appfile) Then
    MsgBox "app.py not found!", 16, "SANJAYBOT"
    WScript.Quit
End If

shell.CurrentDirectory = folder
shell.Run """" & pythonw & """ """ & appfile & """", 0, False
