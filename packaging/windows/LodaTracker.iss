; Inno Setup script: turns the PyInstaller folder into "Loda Tracker Setup.exe".
; Installs for the current user only (no admin prompt).
#define AppName "Loda Tracker"
#define VersionFile FileOpen(SourcePath + "..\..\app\version.txt")
#define AppVersion Trim(FileRead(VersionFile))
#expr FileClose(VersionFile)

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

[Code]
{ 1.0.x has no mutex, and one left running would write old-style data over the new. Close it here,
  but never in the middle of a check. }
function RunningCount(Extra: String): Integer;
var
  Locator, Service, Found: Variant;
begin
  try
    Locator := CreateOleObject('WbemScripting.SWbemLocator');
    Service := Locator.ConnectServer('.', 'root\CIMV2');
    Found := Service.ExecQuery('SELECT ProcessId FROM Win32_Process WHERE Name = "Loda Tracker.exe"' + Extra);
    Result := Found.Count;
  except
    Result := -1;
  end;
end;

function PrepareToInstall(var NeedsRestart: Boolean): String;
var
  Code, Tries: Integer;
begin
  Result := '';
  while RunningCount(' AND CommandLine LIKE "%--run-check%"') > 0 do
    if SuppressibleMsgBox('Loda Tracker is checking your packages right now.' + #13#10#13#10 +
        'Wait until the check has finished, then click Retry.', mbError, MB_RETRYCANCEL, IDCANCEL) = IDCANCEL then
    begin
      Result := 'A check is still running. Run this installer again when it has finished.';
      Exit;
    end;
  if RunningCount('') <> 0 then
    Exec(ExpandConstant('{sys}\taskkill.exe'), '/F /IM "Loda Tracker.exe"', '', SW_HIDE, ewWaitUntilTerminated, Code);
  Tries := 0;
  while (RunningCount('') > 0) and (Tries < 20) do
  begin
    Sleep(250);
    Tries := Tries + 1;
  end;
  if RunningCount('') > 0 then
    Result := 'Loda Tracker is still open. Quit it from the icon near the clock, then run this installer again.';
end;
