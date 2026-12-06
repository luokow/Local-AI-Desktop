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
DefaultDirName={code:DefaultInstallDir}
UsePreviousAppDir=ReusePreviousInstallDir
DisableDirPage=no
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
#include "wizard-style.iss"
DisableWelcomePage=no
CloseApplications=yes
RestartApplications=no
UsedUserAreasWarning=no

[Languages]
Name: "chinesesimplified"; MessagesFile: "ChineseSimplified.isl"

[Messages]
WelcomeLabel1=欢迎安装 Local AI
WelcomeLabel2=此向导将为当前用户安装 [name/ver]。%n%n你可以选择程序的安装位置。
SelectDirDesc=选择 Local AI 的程序安装目录。
SelectDirLabel3=程序文件将安装到以下位置。更新会沿用现有会话和设置。
FinishedHeadingLabel=Local AI 已安装

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"; Flags: unchecked

[Files]
Source: "{#SourceDir}\*"; Excludes: "\release-manifest.json"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "{#SourceDir}\release-manifest.json"; DestDir: "{app}"; Flags: ignoreversion; AfterInstall: RetireMovedInstall

Source: "migrate-legacy-local-ai.ps1"; Flags: dontcopy
Source: "relocate-shortcut.ps1"; Flags: dontcopy

[Icons]
Name: "{autoprograms}\{#AppName}"; Filename: "{app}\{#AppExe}"; WorkingDir: "{app}"
Name: "{autodesktop}\{#AppName}"; Filename: "{app}\{#AppExe}"; WorkingDir: "{app}"; Check: ShouldCreateDesktopShortcut

[Run]
Filename: "{app}\{#AppExe}"; Description: "启动 {#AppName}"; Flags: nowait postinstall skipifsilent

[Code]
#include "install-location.iss"
var
  MigrationExitCode: Integer;

function ShouldCreateDesktopShortcut: Boolean;
begin
  { Preserve existing shortcuts so migration can inspect their target and custom icon. }
  Result := (Moving and FileExists(SavedLink('desktop'))) or
    (WizardIsTaskSelected('desktopicon') and not FileExists(ExpandConstant('{userdesktop}\{#AppName}.lnk')));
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
    SuppressibleMsgBox('Local AI 已安装。旧版入口迁移未能启动，已保留原入口。请先保存工作并关闭旧版窗口，再运行安装程序。', mbError, MB_OK, IDOK);
    exit;
  end;
  if ExitCode <> 0 then begin
    MigrationExitCode := 1;
    if LoadStringFromFile(ResultFile, Failure) then
      Log('Legacy migration result: ' + Failure)
    else
      Log('Legacy migration returned no result file.');
    SuppressibleMsgBox('Local AI 已安装。旧开发版入口仍在使用或未能迁移，请关闭旧版窗口后重新运行安装程序。详细信息见安装日志。', mbError, MB_OK, IDOK);
  end;
end;

function PrepareToInstall(var NeedsRestart: Boolean): String;
begin
  Result := PrepareLocalAiInstall(NeedsRestart);
end;

procedure CurStepChanged(CurStep: TSetupStep);
begin
  if CurStep = ssPostInstall then begin
    RestoreRelocatedShortcuts;
    MigrateLegacyDevelopmentPackage;
  end;
end;

function GetCustomSetupExitCode: Integer;
begin
  Result := MigrationExitCode;
end;
