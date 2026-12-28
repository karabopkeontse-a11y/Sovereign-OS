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
; Runtime preparation is invoked from CurStepChanged(ssPostInstall), not an AfterInstall expression.
Source: "{#SourceRoot}\scripts\Install-SovereignOS-OneClick.ps1"; DestDir: "{app}\scripts"; Flags: ignoreversion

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
  TransactionStarted: Boolean;
  TransactionCommitted: Boolean;
  RollbackRoot: string;
  RuntimeDirsManaged: Boolean;
  VenvWasPresent: Boolean;
  NodeModulesWasPresent: Boolean;
  VenvPath: string;
  VenvBackupPath: string;
  NodeModulesPath: string;
  NodeModulesBackupPath: string;
  HadInstallPath: Boolean;
  HadWorkspaceDir: Boolean;
  HadConfigDir: Boolean;
  PreviousInstallPath: string;
  PreviousWorkspaceDir: string;
  PreviousConfigDir: string;
  RuntimePreparationFailed: Boolean;
  RuntimePreparationSucceeded: Boolean;
  RuntimePreparationError: string;

function IsProtectedRelativePath(const RelativePath: string): Boolean;
var
  FirstPart: string;
  SeparatorAt: Integer;
begin
  SeparatorAt := Pos('\', RelativePath);
  if SeparatorAt > 0 then
    FirstPart := Copy(RelativePath, 1, SeparatorAt - 1)
  else
    FirstPart := RelativePath;
  Result := (CompareText(FirstPart, '.git') = 0) or
    (CompareText(FirstPart, '.venv') = 0) or
    (CompareText(FirstPart, 'node_modules') = 0) or
    (CompareText(FirstPart, 'sovereign_workspace') = 0) or
    (CompareText(FirstPart, '.env') = 0) or
    (CompareText(FirstPart, 'INSTALL-SOVEREIGNOS-ONE-CLICK.bat') = 0) or
    (CompareText(FirstPart, 'INSTALL-SOVEREIGNOS-DESKTOP.bat') = 0);
end;

procedure SnapshotInstallationIdentity();
begin
  HadInstallPath := RegQueryStringValue(HKCU, 'Software\SovereignOS\Installations\Current', 'InstallPath', PreviousInstallPath);
  HadWorkspaceDir := RegQueryStringValue(HKCU, 'Software\SovereignOS\Installations\Current', 'WorkspaceDir', PreviousWorkspaceDir);
  HadConfigDir := RegQueryStringValue(HKCU, 'Software\SovereignOS\Installations\Current', 'ConfigDir', PreviousConfigDir);
end;

procedure RestoreInstallationIdentity();
begin
  if HadInstallPath then
  begin
    if not RegWriteStringValue(HKCU, 'Software\SovereignOS\Installations\Current', 'InstallPath', PreviousInstallPath) then
      RaiseException('Could not restore the previous SovereignOS installation path in the registry.');
  end
  else
    RegDeleteValue(HKCU, 'Software\SovereignOS\Installations\Current', 'InstallPath');

  if HadWorkspaceDir then
  begin
    if not RegWriteStringValue(HKCU, 'Software\SovereignOS\Installations\Current', 'WorkspaceDir', PreviousWorkspaceDir) then
      RaiseException('Could not restore the previous SovereignOS workspace identity in the registry.');
  end
  else
    RegDeleteValue(HKCU, 'Software\SovereignOS\Installations\Current', 'WorkspaceDir');

  if HadConfigDir then
  begin
    if not RegWriteStringValue(HKCU, 'Software\SovereignOS\Installations\Current', 'ConfigDir', PreviousConfigDir) then
      RaiseException('Could not restore the previous SovereignOS configuration identity in the registry.');
  end
  else
    RegDeleteValue(HKCU, 'Software\SovereignOS\Installations\Current', 'ConfigDir');
end;

procedure BackupPackageTree(const SourceDir, DestDir, BackupDir, RelativeDir: string);
var
  FindRec: TFindRec;
  SourcePath: string;
  DestPath: string;
  BackupPath: string;
  RelativePath: string;
begin
  if FindFirst(SourceDir + '\*', FindRec) then
  begin
    try
      repeat
        if (FindRec.Name <> '.') and (FindRec.Name <> '..') then
        begin
          if RelativeDir = '' then
            RelativePath := FindRec.Name
          else
            RelativePath := RelativeDir + '\' + FindRec.Name;
          if not IsProtectedRelativePath(RelativePath) then
          begin
            SourcePath := SourceDir + '\' + FindRec.Name;
            DestPath := DestDir + '\' + RelativePath;
            BackupPath := BackupDir + '\' + RelativePath;
            if DirExists(SourcePath) then
              BackupPackageTree(SourcePath, DestDir, BackupDir, RelativePath)
            else if FileExists(DestPath) then
            begin
              if not ForceDirectories(ExtractFileDir(BackupPath)) then
                RaiseException('Could not create the installer rollback directory: ' + ExtractFileDir(BackupPath));
              if not FileCopy(DestPath, BackupPath, False) then
                RaiseException('Could not protect an existing SovereignOS file before upgrade: ' + DestPath);
            end;
          end;
        end;
      until not FindNext(FindRec);
    finally
      FindClose(FindRec);
    end;
  end;
end;

procedure RestorePackageTree(const SourceDir, DestDir, BackupDir, RelativeDir: string);
var
  FindRec: TFindRec;
  SourcePath: string;
  DestPath: string;
  BackupPath: string;
  RelativePath: string;
begin
  if FindFirst(SourceDir + '\*', FindRec) then
  begin
    try
      repeat
        if (FindRec.Name <> '.') and (FindRec.Name <> '..') then
        begin
          if RelativeDir = '' then
            RelativePath := FindRec.Name
          else
            RelativePath := RelativeDir + '\' + FindRec.Name;
          if not IsProtectedRelativePath(RelativePath) then
          begin
            SourcePath := SourceDir + '\' + FindRec.Name;
            DestPath := DestDir + '\' + RelativePath;
            BackupPath := BackupDir + '\' + RelativePath;
            if DirExists(SourcePath) then
              RestorePackageTree(SourcePath, DestDir, BackupDir, RelativePath)
            else if FileExists(BackupPath) then
            begin
              if not ForceDirectories(ExtractFileDir(DestPath)) or
                 not FileCopy(BackupPath, DestPath, False) then
                RaiseException('Could not restore the previous SovereignOS file: ' + DestPath);
            end
            else if FileExists(DestPath) then
            begin
              if not DeleteFile(DestPath) then
                RaiseException('Could not remove a new file from the failed SovereignOS update: ' + DestPath);
            end;
          end;
        end;
      until not FindNext(FindRec);
    finally
      FindClose(FindRec);
    end;
  end;
end;

procedure BackupLegacyEntryPoints();
var
  SourcePath: string;
  BackupPath: string;
begin
  SourcePath := ExpandConstant('{app}\INSTALL-SOVEREIGNOS-ONE-CLICK.bat');
  if FileExists(SourcePath) then
  begin
    BackupPath := RollbackRoot + '\INSTALL-SOVEREIGNOS-ONE-CLICK.bat';
    if not FileCopy(SourcePath, BackupPath, False) then
      RaiseException('Could not protect the previous SovereignOS launcher before upgrade.');
  end;
  SourcePath := ExpandConstant('{app}\INSTALL-SOVEREIGNOS-DESKTOP.bat');
  if FileExists(SourcePath) then
  begin
    BackupPath := RollbackRoot + '\INSTALL-SOVEREIGNOS-DESKTOP.bat';
    if not FileCopy(SourcePath, BackupPath, False) then
      RaiseException('Could not protect the previous SovereignOS desktop entry point before upgrade.');
  end;
end;

procedure RestoreLegacyEntryPoints();
var
  BackupPath: string;
  DestPath: string;
begin
  BackupPath := RollbackRoot + '\INSTALL-SOVEREIGNOS-ONE-CLICK.bat';
  DestPath := ExpandConstant('{app}\INSTALL-SOVEREIGNOS-ONE-CLICK.bat');
  if FileExists(BackupPath) then
    if not FileCopy(BackupPath, DestPath, False) then
      RaiseException('Could not restore the previous SovereignOS one-click entry point.');
  BackupPath := RollbackRoot + '\INSTALL-SOVEREIGNOS-DESKTOP.bat';
  DestPath := ExpandConstant('{app}\INSTALL-SOVEREIGNOS-DESKTOP.bat');
  if FileExists(BackupPath) then
    if not FileCopy(BackupPath, DestPath, False) then
      RaiseException('Could not restore the previous SovereignOS desktop entry point.');
end;

procedure CopyRuntimeDirectory(const SourcePath, BackupPath, FailureMessage: string);
var
  ResultCode: Integer;
  Parameters: string;
begin
  Parameters := '"' + SourcePath + '" "' + BackupPath +
    '" /E /COPY:DAT /DCOPY:DAT /R:1 /W:1 /XJ /NFL /NDL /NJH /NJS';
  if not Exec(ExpandConstant('{sys}\robocopy.exe'), Parameters, '',
       SW_HIDE, ewWaitUntilTerminated, ResultCode) then
    RaiseException(FailureMessage + ' Robocopy could not start.');
  { Robocopy exit codes 0 through 7 are successful copy outcomes. }
  if ResultCode >= 8 then
    RaiseException(FailureMessage + ' Robocopy exit code: ' + IntToStr(ResultCode));
end;

procedure MoveRuntimeDirectoriesToRecovery();
begin
  { Keep the live runtime directories at their original paths during upgrades.
    A copy-on-recovery snapshot protects rollback without taking the existing
    environments offline or silently replacing them on successful setup. }
  RuntimeDirsManaged := False;
  VenvWasPresent := False;
  NodeModulesWasPresent := False;
  VenvPath := ExpandConstant('{app}\\.venv');
  VenvBackupPath := RollbackRoot + '\\Runtime\\.venv';
  NodeModulesPath := ExpandConstant('{app}\\clients\\web\\node_modules');
  NodeModulesBackupPath := RollbackRoot + '\\Runtime\\node_modules';

  VenvWasPresent := DirExists(VenvPath);
  NodeModulesWasPresent := DirExists(NodeModulesPath);
  if VenvWasPresent then
    CopyRuntimeDirectory(VenvPath, VenvBackupPath,
      'Could not snapshot the existing Python environment before upgrade.');
  if NodeModulesWasPresent then
    CopyRuntimeDirectory(NodeModulesPath, NodeModulesBackupPath,
      'Could not snapshot the existing web dependencies before upgrade.');

  { Mark managed only after every required snapshot has completed. }
  RuntimeDirsManaged := True;
  Log('Existing .venv and node_modules remain in place; rollback copies are protected under ' + RollbackRoot + '\\Runtime');
end;

procedure RestoreRuntimeDirectories();
var
  ResultCode: Integer;
  Parameters: string;
begin
  if not RuntimeDirsManaged then
    Exit;

  if VenvWasPresent then
  begin
    if not DirExists(VenvBackupPath) then
      RaiseException('The protected Python environment snapshot is missing: ' + VenvBackupPath);
    if DirExists(VenvPath) and not DelTree(VenvPath, True, True, True) then
      RaiseException('Could not clear the updated Python environment before rollback.');
    CopyRuntimeDirectory(VenvBackupPath, VenvPath,
      'Could not restore the previous Python environment.');
  end
  else if DirExists(VenvPath) and not DelTree(VenvPath, True, True, True) then
    RaiseException('Could not remove the Python environment created by the failed update.');

  if NodeModulesWasPresent then
  begin
    if not DirExists(NodeModulesBackupPath) then
      RaiseException('The protected web dependency snapshot is missing: ' + NodeModulesBackupPath);
    if DirExists(NodeModulesPath) and not DelTree(NodeModulesPath, True, True, True) then
      RaiseException('Could not clear the updated web dependencies before rollback.');
    CopyRuntimeDirectory(NodeModulesBackupPath, NodeModulesPath,
      'Could not restore the previous web dependencies.');
  end
  else if DirExists(NodeModulesPath) and not DelTree(NodeModulesPath, True, True, True) then
    RaiseException('Could not remove the web dependencies created by the failed update.');
end;

procedure DiscardRuntimeDirectoryBackups();
begin
  { The installer transaction root contains the snapshots; its normal commit
    cleanup removes them only after runtime preparation has succeeded. }
  if RuntimeDirsManaged then
    Log('Committed runtime directories in place; discarding rollback copies with the transaction snapshot.');
end;

function PrepareToInstall(var NeedsRestart: Boolean): string;
begin
  Result := '';
  TransactionCommitted := False;
  TransactionStarted := False;
  RuntimeDirsManaged := False;
  RuntimePreparationFailed := False;
  RuntimePreparationSucceeded := False;
  RuntimePreparationError := '';
  VenvWasPresent := False;
  NodeModulesWasPresent := False;
  RollbackRoot := ExpandConstant('{localappdata}\SovereignOS\InstallerRollback\Pending');
  SnapshotInstallationIdentity();
  if DirExists(RollbackRoot) then
  begin
    Result := 'A previous SovereignOS recovery snapshot is still present at: ' + RollbackRoot +
      '. Setup stopped without changing your installation so that recovery data is not overwritten. Contact support before retrying.';
    Exit;
  end;
  if not ForceDirectories(RollbackRoot) then
  begin
    Result := 'SovereignOS could not create a safe upgrade recovery snapshot. Setup stopped before changing existing files.';
    Exit;
  end;
  try
    BackupPackageTree('{#SourceRoot}', ExpandConstant('{app}'), RollbackRoot, '');
    BackupLegacyEntryPoints();
    MoveRuntimeDirectoriesToRecovery();
    TransactionStarted := True;
    Log('SovereignOS upgrade transaction snapshot created at ' + RollbackRoot);
  except
    Result := 'SovereignOS could not protect the existing installation before upgrade: ' + GetExceptionMessage;
    try
      RestoreRuntimeDirectories();
    except
      Log('CRITICAL: could not restore runtime directories during pre-install preparation: ' + GetExceptionMessage);
    end;
    DelTree(RollbackRoot, True, True, True);
  end;
end;

procedure DeinitializeSetup();
begin
  if TransactionStarted then
  begin
    if TransactionCommitted then
    begin
      Log('Removing committed SovereignOS upgrade recovery snapshot.');
      DiscardRuntimeDirectoryBackups();
      DelTree(RollbackRoot, True, True, True);
    end
    else
    begin
      Log('SovereignOS setup did not commit; restoring the previous application files.');
      try
        RestorePackageTree('{#SourceRoot}', ExpandConstant('{app}'), RollbackRoot, '');
        RestoreLegacyEntryPoints();
        RestoreRuntimeDirectories();
        RestoreInstallationIdentity();
        Log('SovereignOS previous application files and runtime directories restored successfully.');
        Log('Setup has been rolled back.');
        DelTree(RollbackRoot, True, True, True);
      except
        Log('CRITICAL: SovereignOS automatic file restoration failed: ' + GetExceptionMessage);
        MsgBox('SovereignOS could not fully restore the previous application files. The recovery snapshot has been retained at:' + #13#10 + RollbackRoot + #13#10 + 'Please contact support before launching the application.', mbError, MB_OK);
      end;
    end;
  end;
end;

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
  if not ShouldRunRuntimeSetup() then
  begin
    RuntimePreparationSucceeded := True;
    Exit;
  end;

  WizardForm.StatusLabel.Caption := 'Preparing SovereignOS. Checking and installing required components...';
  WizardForm.ProgressGauge.Style := npbstMarquee;
  WizardForm.ProgressGauge.Visible := True;
  WizardForm.StatusLabel.Visible := True;
  WizardForm.Update;
  Log('Customer-facing progress state: preparing required components; setup remains open until completion.');
  PowerShellPath := ExpandConstant('{sys}\WindowsPowerShell\v1.0\powershell.exe');
  ScriptPath := ExpandConstant('{app}\scripts\Install-SovereignOS-OneClick.ps1');
  Parameters := '-NoLogo -NoProfile -NonInteractive -WindowStyle Hidden -ExecutionPolicy Bypass -File "' + ScriptPath +
    '" -WorkspaceDir "' + GetWorkspaceDir('') + '" -ConfigDir "' + GetConfigDir('') + '"';
  if not Exec(PowerShellPath, Parameters, ExpandConstant('{app}'), SW_HIDE, ewWaitUntilTerminated, ResultCode) then
  begin
    RuntimePreparationFailed := True;
    RuntimePreparationError := 'SovereignOS runtime preparation could not start: ' + SysErrorMessage(ResultCode);
    Log(RuntimePreparationError);
    Exit;
  end;

  Log('SovereignOS runtime preparation process exit code=' + IntToStr(ResultCode));
  if ResultCode <> 0 then
  begin
    RuntimePreparationFailed := True;
    RuntimePreparationError := 'SovereignOS runtime preparation failed with exit code ' + IntToStr(ResultCode);
    Log(RuntimePreparationError);
    Exit;
  end;
  RuntimePreparationSucceeded := True;
  WizardForm.ProgressGauge.Style := npbstNormal;
  WizardForm.ProgressGauge.Position := 100;
  WizardForm.StatusLabel.Caption := 'SovereignOS is prepared. Finalizing your installation...';
  WizardForm.Update;
end;

procedure CurStepChanged(CurStep: TSetupStep);
begin
  if CurStep = ssPostInstall then
  begin
    Log('SovereignOS runtime preparation starting in ssPostInstall.');
    RunRuntimeSetup();
  end
  else if CurStep = ssDone then
  begin
    if not RuntimePreparationSucceeded and not RuntimePreparationFailed then
    begin
      RuntimePreparationFailed := True;
      RuntimePreparationError := 'SovereignOS runtime preparation did not complete';
    end;
    if RuntimePreparationFailed then
      Log('SovereignOS setup did not commit because runtime preparation failed.')
    else
    begin
      TransactionCommitted := True;
      Log('SovereignOS upgrade transaction committed.');
    end;
  end;
end;

function GetCustomSetupExitCode: Integer;
begin
  if RuntimePreparationFailed then
    Result := 1
  else
    Result := 0;
end;

procedure CurPageChanged(CurPageID: Integer);
begin
  if (CurPageID = wpFinished) and RuntimePreparationFailed then
  begin
    WizardForm.FinishedHeadingLabel.Caption := 'SovereignOS setup could not complete';
    WizardForm.FinishedLabel.Caption := RuntimePreparationError +
      '. Setup is restoring the previous application state. Review the installer log before retrying.';
    WizardForm.AdjustLabelHeight(WizardForm.FinishedHeadingLabel);
    WizardForm.AdjustLabelHeight(WizardForm.FinishedLabel);
  end;
end;
