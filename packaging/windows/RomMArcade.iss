; Inno Setup script for the RomMArcade Windows installer.
; Build from the repository root:
;   ISCC.exe /DMyAppVersion=0.1.0 packaging\windows\RomMArcade.iss

#ifndef MyAppVersion
#define MyAppVersion "0.0.0"
#endif

#define MyAppName "RomMArcade"
#define MyAppPublisher "jkoehler11"
#define MyAppURL "https://github.com/jkoehler11/RomMArcade"
#define MyAppExeName "RomMArcade.exe"

[Setup]
AppId={{7D3C2E56-6E49-4A2E-9B8B-7D4A9C1F0A11}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppVerName={#MyAppName} {#MyAppVersion}
AppPublisher={#MyAppPublisher}
AppPublisherURL={#MyAppURL}
AppSupportURL={#MyAppURL}
AppUpdatesURL={#MyAppURL}/releases
DefaultDirName={localappdata}\Programs\{#MyAppName}
DefaultGroupName={#MyAppName}
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
; The user PATH edit happens in [Code] below; this is the flag that makes the
; installer tell running programs (and the shell that starts a new terminal)
; that the environment changed.  Without it the entry is written and nothing
; reloads, so a terminal opened right after an install still cannot find us.
ChangesEnvironment=yes
OutputDir=..\..\dist
OutputBaseFilename=RomMArcade-{#MyAppVersion}-windows-x64-setup
SetupIconFile=..\rommarcade.ico
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
ArchitecturesInstallIn64BitMode=x64
UninstallDisplayIcon={app}\{#MyAppExeName}

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "Create a desktop shortcut"; GroupDescription: "Additional icons:"; Flags: unchecked

[Registry]
; `Win+R`, the Run dialog and ShellExecute resolve this by name whether or not a
; shell has refreshed its environment yet.  It does NOT satisfy a `cmd.exe`
; lookup: that is the user PATH entry in [Code].
Root: HKCU; Subkey: "Software\Microsoft\Windows\CurrentVersion\App Paths\{#MyAppExeName}"; ValueType: string; ValueName: ""; ValueData: "{app}\{#MyAppExeName}"; Flags: uninsdeletekey
; The app registers rommarcade:// links when it starts; the uninstaller takes it back.
Root: HKCU; Subkey: "Software\Classes\rommarcade"; Flags: uninsdeletekey dontcreatekey

[InstallDelete]
; The Python runtime of 0.21 and older, which this setup installs over.
Type: filesandordirs; Name: "{app}\_internal"

[Files]
Source: "..\..\dist\RomMArcade\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"
Name: "{group}\Uninstall {#MyAppName}"; Filename: "{uninstallexe}"
Name: "{autodesktop}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; Tasks: desktopicon

[Run]
Filename: "{app}\{#MyAppExeName}"; Description: "Launch {#MyAppName}"; Flags: nowait postinstall skipifsilent

[Code]
const
  EnvironmentKey = 'Environment';

{ Split a PATH value on ';' by hand: TStringList.DelimitedText quotes any entry
  that contains a space, and every path here contains one.  Empty pieces are
  dropped, so a repeated install or an uninstall cannot leave ";;" or a
  trailing ';' behind. }
function RemoveEntry(const Paths, Entry: string): string;
var
  Rest, Piece: string;
  Cut: Integer;
begin
  Result := '';
  Rest := Paths;
  while Rest <> '' do
  begin
    Cut := Pos(';', Rest);
    if Cut = 0 then
    begin
      Piece := Rest;
      Rest := '';
    end
    else
    begin
      Piece := Copy(Rest, 1, Cut - 1);
      Rest := Copy(Rest, Cut + 1, Length(Rest) - Cut);
    end;
    if (Piece <> '') and (CompareText(Piece, Entry) <> 0) then
    begin
      if Result <> '' then
        Result := Result + ';';
      Result := Result + Piece;
    end;
  end;
end;

function UserPath: string;
begin
  { Inno has no unexpanded read, so a value holding %USERPROFILE% comes back
    expanded.  It is written back expanded, which resolves to the same place. }
  if not RegQueryStringValue(HKCU, EnvironmentKey, 'Path', Result) then
    Result := '';
end;

procedure WriteUserPath(const Value: string);
begin
  { An uninstall that empties the value deletes it rather than leaving a blank
    Path behind. }
  if Value = '' then
    RegDeleteValue(HKCU, EnvironmentKey, 'Path')
  else
    RegWriteExpandStringValue(HKCU, EnvironmentKey, 'Path', Value);
end;

procedure AddToUserPath;
var
  Entry, Remaining: string;
begin
  Entry := ExpandConstant('{app}');
  { Remove before appending: a reinstall must not end up with two copies, and
    the entry belongs last so a user's own duplicate keeps priority. }
  Remaining := RemoveEntry(UserPath, Entry);
  if Remaining = '' then
    WriteUserPath(Entry)
  else
    WriteUserPath(Remaining + ';' + Entry);
end;

procedure RemoveFromUserPath;
begin
  WriteUserPath(RemoveEntry(UserPath, ExpandConstant('{app}')));
end;

procedure CurStepChanged(CurStep: TSetupStep);
begin
  { After the files are in place, so the entry never names an empty directory. }
  if CurStep = ssPostInstall then
    AddToUserPath;
end;

procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
begin
  { Before the install directory is deleted, not after: the entry names it. }
  if CurUninstallStep = usUninstall then
    RemoveFromUserPath;
end;
