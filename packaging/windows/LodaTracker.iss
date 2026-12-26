; Inno Setup script: turns the PyInstaller folder into "Loda Tracker Setup.exe".
; Installs for the current user only (no admin prompt).
#define AppName "Loda Tracker"
#define AppVersion "1.0.3"

[Setup]
AppId={{7B1E4D52-3C1A-4F7E-9B7D-4C0A2D5E1A10}
AppName={#AppName}
AppVersion={#AppVersion}
AppPublisher=Loda Tracker
DefaultDirName={localappdata}\Programs\{#AppName}
DefaultGroupName={#AppName}
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
OutputDir=..\..\dist-windows
OutputBaseFilename=Loda Tracker Setup
SetupIconFile=..\..\build\icon.ico
UninstallDisplayIcon={app}\Loda Tracker.exe
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible

[Tasks]
Name: "desktopicon"; Description: "Create a desktop shortcut"; GroupDescription: "Shortcuts:"

[Files]
Source: "..\..\build\dist\Loda Tracker\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\{#AppName}"; Filename: "{app}\Loda Tracker.exe"
Name: "{group}\Uninstall {#AppName}"; Filename: "{uninstallexe}"
Name: "{userdesktop}\{#AppName}"; Filename: "{app}\Loda Tracker.exe"; Tasks: desktopicon

[Run]
Filename: "{app}\Loda Tracker.exe"; Description: "Open Loda Tracker"; Flags: nowait postinstall skipifsilent

[Registry]
; remove the "Open at login" entry on uninstall
Root: HKCU; Subkey: "Software\Microsoft\Windows\CurrentVersion\Run"; ValueName: "LodaTracker"; Flags: uninsdeletevalue dontcreatekey
