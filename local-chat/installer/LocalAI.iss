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
PrivilegesRequiredOverridesAllowed=commandline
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

[Icons]
Name: "{autoprograms}\{#AppName}"; Filename: "{app}\{#AppExe}"; WorkingDir: "{app}"
Name: "{autodesktop}\{#AppName}"; Filename: "{app}\{#AppExe}"; WorkingDir: "{app}"; Tasks: desktopicon

[Run]
Filename: "{app}\{#AppExe}"; Description: "Launch {#AppName}"; Flags: nowait postinstall skipifsilent
