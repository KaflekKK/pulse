; Instalator Pulse dla Windowsa (Inno Setup 6)
; Instaluje dla bieżącego użytkownika, bez admina – tak jak Spotify.
#define AppVer "1.0.1"

[Setup]
AppId={{6E1C2B57-4A0B-4F7C-9E55-5A1C0D7E2B11}
AppName=Pulse
AppVersion={#AppVer}
AppPublisher=Kaflek
AppPublisherURL=https://kaflek.pl
DefaultDirName={localappdata}\Programs\Pulse
DefaultGroupName=Pulse
DisableProgramGroupPage=yes
DisableDirPage=yes
PrivilegesRequired=lowest
OutputDir=..\..\dist
OutputBaseFilename=PulseSetup-{#AppVer}
SetupIconFile=..\..\assets\pulse.ico
UninstallDisplayIcon={app}\Pulse.exe
Compression=lzma2/ultra
SolidCompression=yes
WizardStyle=modern
CloseApplications=yes

[Languages]
Name: "polish"; MessagesFile: "compiler:Languages\Polish.isl"
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"

[Files]
Source: "..\..\dist\Pulse\*"; DestDir: "{app}"; Flags: recursesubdirs createallsubdirs ignoreversion

[Icons]
Name: "{group}\Pulse"; Filename: "{app}\Pulse.exe"
Name: "{group}\Odinstaluj Pulse"; Filename: "{uninstallexe}"
Name: "{userdesktop}\Pulse"; Filename: "{app}\Pulse.exe"; Tasks: desktopicon

[Run]
Filename: "{app}\Pulse.exe"; Description: "Uruchom Pulse"; Flags: nowait postinstall skipifsilent
