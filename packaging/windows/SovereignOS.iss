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
WizardStyle=modern dynamic
SetupIconFile={#SourceRoot}\branding\sovereignos.ico
WizardImageFile={#SourceRoot}\branding\installer-panel.png
WizardSmallImageFile={#SourceRoot}\branding\sovereignos-icon.png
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

[Messages]
WelcomeLabel1=Welcome to SovereignOS Setup
WelcomeLabel2=Install or update SovereignOS. Your workspaces and personal configuration are kept during supported upgrades.
SelectDirLabel3=Setup will install SovereignOS in the following folder. Existing installations are updated in place.
ReadyLabel1=You are ready to install SovereignOS.
ReadyLabel2=Click Install to apply the update and prepare the application. Setup runs required checks in the background.
FinishedHeadingLabel=Completing SovereignOS Setup
FinishedLabel=Your SovereignOS installation is ready. Select Finish to close setup.

[Files]
Source: "{#SourceRoot}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs; Excludes: ".git\*,.venv\*,node_modules\*,sovereign_workspace\*,.env,INSTALL-SOVEREIGNOS-*.bat,scripts\Install-SovereignOS-OneClick.ps1"
; Run the bootstrap as the final copied file, before Inno Setup finalizes the uninstall log.
Source: "{#SourceRoot}\scripts\Install-SovereignOS-OneClick.ps1"; DestDir: "{app}\scripts"; Flags: ignoreversion; AfterInstall: RunRuntimeSetup

[InstallDelete]
; Remove legacy script-based customer entry points left by earlier packages.
Type: files; Name: "{app}\INSTALL-SOVEREIGNOS-ONE-CLICK.bat"
Type: files; Name: "{app}\INSTALL-SOVEREIGNOS-DESKTOP.bat"

[Registry]
; Persistent per-user installation identity. The workspace pointer survives app updates and uninstall.
Root: HKCU; Subkey: "Software\SovereignOS\Installations\Current"; ValueType: string; ValueName: "InstallPath"; ValueData: "{app}"
Root: HKCU; Subkey: "Software\SovereignOS\Installations\Current"; ValueType: string; ValueName: "WorkspaceDir"; ValueData: "{code:GetWorkspaceDir}"
Root: HKCU; Subkey: "Software\SovereignOS\Installations\Current"; ValueType: string; ValueName: "ConfigDir"; ValueData: "{code:GetConfigDir}"

[Code]
var
  RuntimeSetupExitCode: Integer;

function HasWorkspaceData(const Dir: string): Boolean;
var
  FindRec: TFindRec;
begin
  Result := False;
  if not DirExists(Dir) then
    Exit;
  if FindFirst(Dir + '\*', FindRec) then
  begin
    try
      repeat
        if (FindRec.Name <> '.') and (FindRec.Name <> '..') then
        begin
          Result := True;
          Exit;
        end;
      until not FindNext(FindRec);
    finally
      FindClose(FindRec);
    end;
  end;
end;

function GetWorkspaceDir(Param: string): string;
var
  Existing: string;
  Candidate: string;
begin
  { A previously registered data path is authoritative; never guess over it. }
  if RegQueryStringValue(HKCU, 'Software\SovereignOS\Installations\Current',
       'WorkspaceDir', Existing) then
  begin
    if not DirExists(Existing) then
      RaiseException('The registered SovereignOS workspace cannot be found: ' + Existing +
        '. Setup stopped to protect your data. Restore the original workspace or contact support before repairing.');
    Result := Existing;
    Exit;
  end;

  { One-time compatibility discovery for known legacy workspace roots. }
  Candidate := ExpandConstant('{sd}\SovereignOS\sovereign_workspace');
  if HasWorkspaceData(Candidate) then
  begin
    Result := Candidate;
    Exit;
  end;
  Candidate := ExpandConstant('{userprofile}\SovereignOS\sovereign_workspace');
  if HasWorkspaceData(Candidate) then
  begin
    Result := Candidate;
    Exit;
  end;
  Candidate := ExpandConstant('{app}\sovereign_workspace');
  if HasWorkspaceData(Candidate) then
  begin
    Result := Candidate;
    Exit;
  end;

  Result := ExpandConstant('{localappdata}\SovereignOS\Data\sovereign_workspace');
  if not ForceDirectories(Result) then
    RaiseException('SovereignOS could not create its initial workspace at: ' + Result);
end;

function GetConfigDir(Param: string): string;
begin
  Result := ExtractFileDir(GetWorkspaceDir(''));
end;

function ShouldRunRuntimeSetup(): Boolean;
begin
  { CI uses this switch to test file-level upgrade/repair without reinstalling dependencies. }
  Result := GetEnv('SOVEREIGNOS_INSTALLER_TEST') <> '1';
end;

procedure RunRuntimeSetup();
var
  ResultCode: Integer;
  PowerShellPath: string;
  ScriptPath: string;
  Parameters: string;
begin
  Log('SovereignOS runtime callback entered; installer test mode=' + GetEnv('SOVEREIGNOS_INSTALLER_TEST'));
  RuntimeSetupExitCode := 0;
  if ShouldRunRuntimeSetup() then
  begin
    WizardForm.StatusLabel.Caption := 'Preparing SovereignOS and verifying required components...';
    PowerShellPath := ExpandConstant('{sys}\\WindowsPowerShell\\v1.0\\powershell.exe');
    ScriptPath := ExpandConstant('{app}\\scripts\\Install-SovereignOS-OneClick.ps1');
    Parameters := '-NoLogo -NoProfile -NonInteractive -WindowStyle Hidden -ExecutionPolicy Bypass -File "' + ScriptPath +
      '" -WorkspaceDir "' + GetWorkspaceDir('') + '" -ConfigDir "' + GetConfigDir('') + '"';
    if not Exec(PowerShellPath, Parameters, ExpandConstant('{app}'), SW_HIDE, ewWaitUntilTerminated, ResultCode) then
    begin
      Log('SovereignOS runtime preparation could not start: ' + SysErrorMessage(ResultCode));
      RuntimeSetupExitCode := 1;
      Exit;
    end;
    Log('SovereignOS runtime preparation process exit code=' + IntToStr(ResultCode));
    if ResultCode <> 0 then
      RuntimeSetupExitCode := ResultCode;
  end;
end;

function GetCustomSetupExitCode(): Integer;
begin
  Result := RuntimeSetupExitCode;
  Log('SovereignOS custom setup exit code=' + IntToStr(Result));
end;