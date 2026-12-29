#ifndef AppVersion
  #error Supply /DAppVersion from pyproject.toml
#endif

[Setup]
AppId=io.github.sooont.coder
AppName=Coder
AppVersion={#AppVersion}
AppPublisher=Coder contributors
AppPublisherURL=https://github.com/sooont/coder
AppSupportURL=https://github.com/sooont/coder/issues
DefaultDirName={localappdata}\Programs\Coder
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
OutputDir=..\release
OutputBaseFilename=Coder-Windows-x64-Setup
SetupIconFile=..\src\coder\resources\coder.ico
UninstallDisplayIcon={app}\Coder.exe
Compression=lzma2/fast
SolidCompression=yes
WizardStyle=modern

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"

[Files]
Source: "..\dist\Coder\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{autoprograms}\Coder"; Filename: "{app}\Coder.exe"; WorkingDir: "{app}"
Name: "{autodesktop}\Coder"; Filename: "{app}\Coder.exe"; WorkingDir: "{app}"; Tasks: desktopicon

[Run]
Filename: "{app}\Coder.exe"; Description: "{cm:LaunchProgram,Coder}"; Flags: nowait postinstall skipifsilent
Filename: "{app}\Coder.exe"; Check: RestartAfterUpgrade; Flags: nowait

[Code]
function OpenProcess(Access: LongWord; Inherit: Boolean; PID: LongWord): THandle;
  external 'OpenProcess@kernel32.dll stdcall';
function WaitForSingleObject(Handle: THandle; Timeout: LongWord): LongWord;
  external 'WaitForSingleObject@kernel32.dll stdcall';
function CloseHandle(Handle: THandle): Boolean;
  external 'CloseHandle@kernel32.dll stdcall';

function RestartAfterUpgrade: Boolean;
begin
  Result := WizardSilent and (ExpandConstant('{param:CODERREOPEN|0}') = '1');
end;

function InitializeSetup: Boolean;
var
  PID: Integer;
  Process: THandle;
begin
  Result := True;
  PID := StrToIntDef(ExpandConstant('{param:CODERPID|0}'), 0);
  if PID <= 0 then Exit;
  Process := OpenProcess($00100000, False, PID);
  if Process = 0 then Exit;
  Result := WaitForSingleObject(Process, 30000) = 0;
  CloseHandle(Process);
  if not Result then
    MsgBox('Coder is still running. Close it and retry the update.', mbError, MB_OK);
end;
