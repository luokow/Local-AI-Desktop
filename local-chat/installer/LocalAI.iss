; Local AI's ordinary per-user installer. The release build script supplies
; SourceDir, OutputDir and AppVersion, so this file has no developer-machine paths.
#ifndef SourceDir
  #error SourceDir must name the staged Local AI release directory.
#endif
#ifndef OutputDir
  #error OutputDir must name the installer artifact directory.
#endif
#ifndef AppVersion
  #error AppVersion must be supplied by the build script.
#endif

#define AppName "Local AI"
#define AppPublisher "Local AI"
#define AppExe "QwenLocalChat.WinUI.exe"

[Setup]
AppId={{D7E1A7C6-424E-498B-A53E-0137CE1C5920}
AppName={#AppName}
AppVersion={#AppVersion}
AppPublisher={#AppPublisher}
DefaultDirName={localappdata}\Programs\Local AI
DefaultGroupName={#AppName}
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0.26100
OutputDir={#OutputDir}
OutputBaseFilename=LocalAI-Setup-{#AppVersion}
SetupIconFile={#SourceDir}\Assets\AppIcon.ico
UninstallDisplayIcon={app}\Assets\AppIcon.ico
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
DisableWelcomePage=no
CloseApplications=yes
RestartApplications=no
UsedUserAreasWarning=no

[Languages]
; Inno Setup's official user compiler ships no Simplified-Chinese language
; file. Keep the installer buildable from a standard official installation;
; the installed Local AI application itself is localized separately.
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "Create a desktop shortcut"; GroupDescription: "Additional shortcuts:"; Flags: unchecked

[Files]
Source: "{#SourceDir}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

Source: "migrate-legacy-local-ai.ps1"; Flags: dontcopy

[Icons]
Name: "{autoprograms}\{#AppName}"; Filename: "{app}\{#AppExe}"; WorkingDir: "{app}"
Name: "{autodesktop}\{#AppName}"; Filename: "{app}\{#AppExe}"; WorkingDir: "{app}"; Tasks: desktopicon; Check: DesktopShortcutMissing

[Run]
Filename: "{app}\{#AppExe}"; Description: "Launch {#AppName}"; Flags: nowait postinstall skipifsilent

[Code]
var
  MigrationExitCode: Integer;

function DesktopShortcutMissing: Boolean;
begin
  { Preserve existing shortcuts so migration can inspect their target and custom icon. }
  Result := not FileExists(ExpandConstant('{userdesktop}\{#AppName}.lnk'));
end;

procedure MigrateLegacyDevelopmentPackage;
var
  ScriptFile, ResultFile, Parameters, StartShortcut: String;
  Failure: AnsiString;
  ExitCode: Integer;
begin
  ExtractTemporaryFile('migrate-legacy-local-ai.ps1');
  ScriptFile := ExpandConstant('{tmp}\migrate-legacy-local-ai.ps1');
  ResultFile := ExpandConstant('{tmp}\local-ai-legacy-migration.json');
  StartShortcut := ExpandConstant('{userprograms}\{#AppName}.lnk');
  Parameters := '-NoProfile -ExecutionPolicy Bypass -File ' + AddQuotes(ScriptFile) +
    ' -ResultPath ' + AddQuotes(ResultFile) +
    ' -UserDataRoot ' + AddQuotes(ExpandConstant('{localappdata}\Local AI')) +
    ' -NewExecutablePath ' + AddQuotes(ExpandConstant('{app}\{#AppExe}')) +
    ' -StartShortcutPath ' + AddQuotes(StartShortcut) +
    ' -DesktopShortcutPath ' + AddQuotes(ExpandConstant('{userdesktop}\{#AppName}.lnk'));
  if not Exec(ExpandConstant('{sysnative}\WindowsPowerShell\v1.0\powershell.exe'), Parameters,
    '', SW_HIDE, ewWaitUntilTerminated, ExitCode) then begin
    MigrationExitCode := 1;
    SuppressibleMsgBox('Local AI installed, but could not start the old-version migration after installation. The old entry was kept. Close any old Local AI window and run this installer again.', mbError, MB_OK, IDOK);
    exit;
  end;
  if ExitCode <> 0 then begin
    MigrationExitCode := 1;
    if LoadStringFromFile(ResultFile, Failure) then
      Log('Legacy migration result: ' + Failure)
    else
      Log('Legacy migration returned no result file.');
    SuppressibleMsgBox('Local AI installed, but the old development entry was kept. Close any old Local AI window and run this installer again. Details are in the setup log.', mbError, MB_OK, IDOK);
  end;
end;

procedure CurStepChanged(CurStep: TSetupStep);
begin
  if CurStep = ssPostInstall then
    MigrateLegacyDevelopmentPackage;
end;

function GetCustomSetupExitCode: Integer;
begin
  Result := MigrationExitCode;
end;
