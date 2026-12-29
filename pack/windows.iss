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
