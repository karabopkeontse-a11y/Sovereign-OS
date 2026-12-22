; SovereignOS customer-facing graphical Windows setup package.
; Runtime preparation runs invisibly inside the wizard; customers do not operate scripts.
; Build with ISCC /DSourceRoot=<staged-source> /DOutputDir=<artifact-output>.

#ifndef SourceRoot
  #error SourceRoot must point to the staged SovereignOS source tree.
#endif
#ifndef OutputDir
  #error OutputDir must point to the build artifact directory.
#endif

#define SovereignVersion "0.1.0"

[Setup]
AppId={{B9F01D67-7E9A-4C12-9B34-9B87E9C4A1D2}
AppName=SovereignOS
AppVersion={#SovereignVersion}
AppPublisher=SovereignOS
DefaultDirName={localappdata}\Programs\SovereignOS
DefaultGroupName=SovereignOS
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog
OutputDir={#OutputDir}
OutputBaseFilename=SovereignOS-Windows-Setup
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
DisableWelcomePage=no
DisableDirPage=no
DisableReadyPage=no
DisableFinishedPage=no
ShowLanguageDialog=no
Uninstallable=yes
ArchitecturesInstallIn64BitMode=x64
ArchitecturesAllowed=x64
SetupLogging=yes
UninstallDisplayName=SovereignOS

[Files]
Source: "{#SourceRoot}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs; Excludes: ".git\*,.venv\*,node_modules\*,sovereign_workspace\*,.env"

[Run]
Filename: "{sys}\WindowsPowerShell\v1.0\powershell.exe"; Parameters: "-NoLogo -NoProfile -WindowStyle Hidden -ExecutionPolicy Bypass -File ""{app}\scripts\Install-SovereignOS-OneClick.ps1"""; WorkingDir: "{app}"; StatusMsg: "Preparing SovereignOS and verifying required components..."; Flags: runhidden waituntilterminated; Check: ShouldRunRuntimeSetup

[Code]
function ShouldRunRuntimeSetup(): Boolean;
begin
  { CI uses this switch to test file-level upgrade/repair without reinstalling dependencies. }
  Result := GetEnv('SOVEREIGNOS_INSTALLER_TEST') <> '1';
end;
