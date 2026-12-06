// Location is separate from the user's model and conversation workspace.
const
  UninstallKey = 'Software\Microsoft\Windows\CurrentVersion\Uninstall\{D7E1A7C6-424E-498B-A53E-0137CE1C5920}_is1';
  ProgramName = '{#AppExe}';
  DriveOrder = 'DEFGHIJKLMNOPQRSTUVWXYZAB';
  DriveFixed = 3;
  FileShareRead = 1;
  FileShareWrite = 2;
  FileShareDelete = 4;
  OpenExisting = 3;
  FileFlagBackupSemantics = $02000000;
  InvalidHandleValue = -1;

var
  PreviousDir, OldUninstaller, PreferredRoot: String;
  Moving: Boolean;
  KeepUserPrograms: Boolean;

function DriveType(const Root: String): Cardinal;
  external 'GetDriveTypeW@kernel32.dll stdcall';

function LogicalDrives: Cardinal;
  external 'GetLogicalDrives@kernel32.dll stdcall';

function CreateFileForDirectory(const FileName: String; DesiredAccess, ShareMode: Cardinal;
  SecurityAttributes: Integer; CreationDisposition, FlagsAndAttributes: Cardinal;
  TemplateFile: THandle): THandle;
  external 'CreateFileW@kernel32.dll stdcall';

function GetFinalPathNameByHandle(Handle: THandle; FilePath: String;
  FilePathLength, Flags: Cardinal): Cardinal;
  external 'GetFinalPathNameByHandleW@kernel32.dll stdcall';

function CloseHandle(Handle: THandle): Boolean;
  external 'CloseHandle@kernel32.dll stdcall';

function NormalDir(const Path: String): String;
begin
  Result := RemoveBackslashUnlessRoot(ExpandFileName(Path));
end;

function FinalExistingDirectory(const ExistingDirectory: String): String;
var
  Handle: THandle;
  Buffer: String;
  Size: Cardinal;
begin
  Result := '';
  Handle := CreateFileForDirectory(ExistingDirectory, 0,
    FileShareRead or FileShareWrite or FileShareDelete, 0, OpenExisting,
    FileFlagBackupSemantics, 0);
  if Handle = InvalidHandleValue then
    exit;
  try
    SetLength(Buffer, 32768);
    Size := GetFinalPathNameByHandle(Handle, Buffer, Length(Buffer), 0);
  finally
    CloseHandle(Handle);
  end;
  if (Size = 0) or (Size >= Length(Buffer)) then
    exit;
  SetLength(Buffer, Size);
  if Copy(Buffer, 1, 8) = '\\?\UNC\' then
    Buffer := '\\' + Copy(Buffer, 9, Length(Buffer))
  else if Copy(Buffer, 1, 4) = '\\?\' then
    Buffer := Copy(Buffer, 5, Length(Buffer));
  Result := RemoveBackslashUnlessRoot(Buffer);
end;

function PhysicalDirectory(const Path: String): String;
var
  Candidate, Tail, Segment: String;
begin
  Result := '';
  Candidate := NormalDir(Path);
  Tail := '';
  while not DirExists(Candidate) do begin
    Segment := ExtractFileName(Candidate);
    Candidate := ExtractFileDir(Candidate);
    if (Segment = '') or (Candidate = '') then
      exit;
    Tail := Segment + '\' + Tail;
  end;
  Result := FinalExistingDirectory(Candidate);
  if Result = '' then
    exit;
  if Tail <> '' then
    Result := NormalDir(AddBackslash(Result) + Tail);
end;

function UserProgramsDir: String;
begin
  Result := ExpandConstant('{localappdata}\Programs\Local AI');
end;

function FindPreferredRoot: String;
var
  Mounted: Cardinal;
  I: Integer;
  Root: String;
begin
  Result := '';
  Mounted := LogicalDrives;
  for I := 1 to Length(DriveOrder) do begin
    if (Mounted and (1 shl (Ord(DriveOrder[I]) - Ord('A')))) <> 0 then begin
      Root := Copy(DriveOrder, I, 1) + ':\';
      if (DriveType(Root) = DriveFixed) and DirExists(Root) then begin
        Result := Root;
        exit;
      end;
    end;
  end;
end;

function DefaultInstallDir(Param: String): String;
begin
  if PreferredRoot <> '' then Result := PreferredRoot + 'Local AI'
  else Result := UserProgramsDir;
end;

function ReusePreviousInstallDir: Boolean;
var
  PreviousDrive: String;
begin
  { Unattended updates stay in place. An interactive update can offer a
    data drive to an old default installation, or replace a missing drive. }
  Result := True;
  if WizardSilent or (PreviousDir = '') then exit;
  if (PreferredRoot <> '') and (CompareText(PreviousDir, UserProgramsDir) = 0) then
    Result := KeepUserPrograms
  else begin
    PreviousDrive := ExtractFileDrive(PreviousDir);
    if Length(PreviousDrive) = 2 then
      Result := DriveType(PreviousDrive + '\') <> 1; { DRIVE_NO_ROOT_DIR }
  end;
end;

procedure RegisterPreviousData(PreviousDataKey: Integer);
begin
  if CompareText(NormalDir(WizardDirValue), UserProgramsDir) <> 0 then exit;
  if KeepUserPrograms or (ExpandConstant('{param:DIR|}') <> '') or
     ((PreferredRoot <> '') and (not WizardSilent or (CompareText(PreviousDir, UserProgramsDir) <> 0))) then
    SetPreviousData(PreviousDataKey, 'KeepUserPrograms', 'yes');
end;

function InitializeSetup: Boolean;
begin
  PreferredRoot := FindPreferredRoot;
  KeepUserPrograms := GetPreviousData('KeepUserPrograms', '') = 'yes';
  if RegQueryStringValue(HKCU, UninstallKey, 'InstallLocation', PreviousDir) and
     (PreviousDir <> '') then PreviousDir := NormalDir(PreviousDir);
  Result := True;
end;

function InsideOrEqual(const Path, Parent: String): Boolean;
begin
  Result := Pos(Lowercase(AddBackslash(Parent)), Lowercase(AddBackslash(Path))) = 1;
end;

function LocationError(const Target: String): String;
var
  PhysicalPrevious, PhysicalTarget: String;
begin
  Result := '';
  if (ExtractFileDir(Target) = Target) or InsideOrEqual(Target, NormalDir(ExpandConstant('{win}'))) then
    Result := '请选择普通安装文件夹，不能选择磁盘根目录或 Windows 系统目录。'
  else if (PreviousDir <> '') and (CompareText(PreviousDir, Target) <> 0) then begin
    PhysicalPrevious := PhysicalDirectory(PreviousDir);
    PhysicalTarget := PhysicalDirectory(Target);
    if (PhysicalPrevious = '') or (PhysicalTarget = '') then
      Result := '无法验证新旧安装目录是否独立。请使用原安装目录升级，或选择本机其他普通文件夹。'
    else if InsideOrEqual(PhysicalTarget, PhysicalPrevious) or
        InsideOrEqual(PhysicalPrevious, PhysicalTarget) then
      Result := '新旧安装目录不能互相包含或指向同一位置。请选择独立文件夹。';
  end;
end;

function NextButtonClick(CurPageID: Integer): Boolean;
var
  Reason: String;
begin
  Result := True;
  if CurPageID <> wpSelectDir then exit;
  Reason := LocationError(NormalDir(WizardDirValue));
  if Reason <> '' then begin
    SuppressibleMsgBox(Reason, mbError, MB_OK, IDOK);
    Result := False;
  end;
end;

function FindOldUninstaller: Boolean;
var
  Command, Name: String;
begin
  Result := False;
  if not RegQueryStringValue(HKCU, UninstallKey, 'UninstallString', Command) then exit;
  OldUninstaller := RemoveQuotes(Trim(Command));
  Name := Lowercase(ExtractFileName(OldUninstaller));
  if (CompareText(NormalDir(ExtractFileDir(OldUninstaller)), PreviousDir) <> 0) or
     (Length(Name) <> 12) or (Copy(Name, 1, 5) <> 'unins') or
     (StrToIntDef(Copy(Name, 6, 3), -1) < 0) or (Copy(Name, 9, 4) <> '.exe') then exit;
  Result := FileExists(PreviousDir + '\' + ProgramName) and FileExists(OldUninstaller) and
            FileExists(ChangeFileExt(OldUninstaller, '.dat'));
end;

function OldProgramStopped: Boolean;
var
  QuotedPath, Command: String;
  Code: Integer;
begin
  QuotedPath := PreviousDir;
  StringChangeEx(QuotedPath, #39, #39 + #39, True);
  Command := '$old = ' + #39 + QuotedPath + '\' + #39 + '; ' +
    '$busy = Get-Process -Name QwenLocalChat.WinUI,llama-server -ErrorAction SilentlyContinue | ' +
    'Where-Object { $_.Path -and $_.Path.StartsWith($old,[StringComparison]::OrdinalIgnoreCase) }; ' +
    'if ($busy) { exit 1 }; exit 0';
  Result := Exec(ExpandConstant('{sysnative}\WindowsPowerShell\v1.0\powershell.exe'),
    '-NoProfile -NonInteractive -Command ' + AddQuotes(Command), '', SW_HIDE, ewWaitUntilTerminated, Code) and (Code = 0);
end;

function PrepareLocalAiInstall(var NeedsRestart: Boolean): String;
var
  Target: String;
begin
  Target := NormalDir(WizardDirValue);
  Result := LocationError(Target);
  if Result <> '' then exit;
  Moving := (PreviousDir <> '') and (CompareText(PreviousDir, Target) <> 0);
  if not Moving then exit;
  if not FindOldUninstaller then
    Result := '无法核实旧版的卸载记录。请在原目录升级，或通过 Windows 设置卸载旧版后重试。'
  else if not OldProgramStopped then
    Result := '请先保存工作，关闭旧版 Local AI，并停止正在使用旧安装目录的模型后重试。';
end;

function SavedLink(const Kind: String): String;
begin
  Result := ExpandConstant('{tmp}\') + Kind + '.lnk';
end;

procedure SaveLinkForMove(const Path, Kind: String);
var
  Code: Integer;
  Parameters: String;
begin
  if not FileExists(Path) then exit;
  if not CopyFile(Path, SavedLink(Kind), False) then RaiseException('未能备份现有快捷方式。');
  if not FileExists(ExpandConstant('{tmp}\relocate-shortcut.ps1')) then
    ExtractTemporaryFile('relocate-shortcut.ps1');
  Parameters := '-NoProfile -NonInteractive -ExecutionPolicy Bypass -File ' +
    AddQuotes(ExpandConstant('{tmp}\relocate-shortcut.ps1')) + ' ' +
    AddQuotes(SavedLink(Kind)) + ' ' + AddQuotes(PreviousDir) + ' ' +
    AddQuotes(ExpandConstant('{app}')) + ' ' + AddQuotes(ProgramName);
  if not Exec(ExpandConstant('{sysnative}\WindowsPowerShell\v1.0\powershell.exe'), Parameters,
      '', SW_HIDE, ewWaitUntilTerminated, Code) then
    RaiseException('未能更新备份的快捷方式。');
  if Code = 10 then begin
    DeleteFile(SavedLink(Kind));
    exit;
  end;
  if Code <> 0 then
    RaiseException('未能更新备份的快捷方式。');
end;

// Called after the new payload has been written and before [Icons] and the
// uninstall registry key are updated. The original uninstall log owns cleanup.
procedure RetireMovedInstall;
var
  Code: Integer;
begin
  if not Moving then exit;
  if not FindOldUninstaller or not OldProgramStopped then
    RaiseException('旧版程序仍在使用或卸载记录已更改。请关闭旧版后重试。');
  SaveLinkForMove(ExpandConstant('{userdesktop}\Local AI.lnk'), 'desktop');
  SaveLinkForMove(ExpandConstant('{userprograms}\Local AI.lnk'), 'start');
  if not Exec(OldUninstaller, '/VERYSILENT /SUPPRESSMSGBOXES /NORESTART', '', SW_HIDE,
       ewWaitUntilTerminated, Code) or (Code <> 0) or FileExists(PreviousDir + '\' + ProgramName) then
    RaiseException('旧版程序文件未能卸载。请关闭占用该目录的程序后重试。');
end;

procedure RestoreRelocatedShortcuts;
begin
  if not Moving then exit;
  if FileExists(SavedLink('start')) and not CopyFile(SavedLink('start'), ExpandConstant('{userprograms}\Local AI.lnk'), False) then
    RaiseException('未能恢复开始菜单快捷方式。');
  if FileExists(SavedLink('desktop')) and not CopyFile(SavedLink('desktop'), ExpandConstant('{userdesktop}\Local AI.lnk'), False) then
    RaiseException('未能恢复桌面快捷方式。');
end;
