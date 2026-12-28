Option Explicit

Dim shell, fileSystem, root, powerShell, launcher, command

Set shell = CreateObject("WScript.Shell")
Set fileSystem = CreateObject("Scripting.FileSystemObject")

root = fileSystem.GetParentFolderName(WScript.ScriptFullName)
powerShell = shell.ExpandEnvironmentStrings("%SystemRoot%") & "\System32\WindowsPowerShell\v1.0\powershell.exe"
launcher = fileSystem.BuildPath(root, "scripts\Start-SOVEREIGNOS.ps1")

If Not fileSystem.FileExists(powerShell) Then
    MsgBox "Windows PowerShell could not be found. SovereignOS has not been started.", vbCritical, "SovereignOS"
    WScript.Quit 1
End If

If Not fileSystem.FileExists(launcher) Then
    MsgBox "The SovereignOS launcher is missing. Open SovereignOS Setup and choose Repair.", vbCritical, "SovereignOS"
    WScript.Quit 1
End If

command = """" & powerShell & """ -NoLogo -NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File """ & launcher & """"
shell.CurrentDirectory = root
shell.Run command, 0, False

Set fileSystem = Nothing
Set shell = Nothing
