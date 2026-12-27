; Inno Setup 6 script for the SF Forge Windows installer. Run it through installers/build.py.
#ifndef AppVersion
  #error Pass /DAppVersion=x.y.z
#endif

[Setup]
AppId={{6E0B4C0B-5C0F-4A53-9F0E-2D7C1C5A8E41}
AppName=SF Forge
AppVersion={#AppVersion}
AppVerName=SF Forge {#AppVersion}
AppPublisher=SannyGrooves
AppPublisherURL=https://github.com/SannyGrooves/SF2-SFZ-editor-with-bulk-merge
DefaultDirName={autopf}\SF Forge
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog commandline
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0.17763
OutputBaseFilename=SF-Forge-{#AppVersion}-Windows-x64-Setup
SetupIconFile=..\assets\sfforge.ico
UninstallDisplayIcon={app}\SF Forge.exe
UninstallDisplayName=SF Forge
VersionInfoVersion={#AppVersion}
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
ChangesAssociations=yes
ChangesEnvironment=yes

[Tasks]
Name: desktopicon; Description: "Create a &desktop shortcut"; Flags: unchecked
Name: openwith; Description: "Add SF Forge to ""Open with"" for .sf2, .sf3 and .sfz files"
Name: addtopath; Description: "Add the ""sfforge"" command to PATH"; Flags: unchecked

[InstallDelete]
; An update must not leave files of the old version behind.
Type: filesandordirs; Name: "{app}\_internal"

[Files]
Source: "..\..\dist\SF-Forge\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{autoprograms}\SF Forge"; Filename: "{app}\SF Forge.exe"
Name: "{autodesktop}\SF Forge"; Filename: "{app}\SF Forge.exe"; Tasks: desktopicon

[Registry]
Root: HKA; Subkey: "Software\Classes\SFForge.Soundfont"; ValueType: string; ValueData: "SoundFont"; Flags: uninsdeletekey; Tasks: openwith
Root: HKA; Subkey: "Software\Classes\SFForge.Soundfont\DefaultIcon"; ValueType: string; ValueData: "{app}\SF Forge.exe,0"; Tasks: openwith
Root: HKA; Subkey: "Software\Classes\SFForge.Soundfont\shell\open"; ValueType: string; ValueName: "FriendlyAppName"; ValueData: "SF Forge"; Tasks: openwith
Root: HKA; Subkey: "Software\Classes\SFForge.Soundfont\shell\open\command"; ValueType: string; ValueData: """{app}\SF Forge.exe"" ""%1"""; Tasks: openwith
Root: HKA; Subkey: "Software\Classes\.sf2\OpenWithProgids"; ValueType: string; ValueName: "SFForge.Soundfont"; Flags: uninsdeletevalue; Tasks: openwith
Root: HKA; Subkey: "Software\Classes\.sf3\OpenWithProgids"; ValueType: string; ValueName: "SFForge.Soundfont"; Flags: uninsdeletevalue; Tasks: openwith
Root: HKA; Subkey: "Software\Classes\.sfz\OpenWithProgids"; ValueType: string; ValueName: "SFForge.Soundfont"; Flags: uninsdeletevalue; Tasks: openwith

[Run]
Filename: "{app}\SF Forge.exe"; Description: "Start SF Forge"; Flags: nowait postinstall skipifsilent

[Code]
function EnvRoot: Integer;
begin
  if IsAdminInstallMode then Result := HKEY_LOCAL_MACHINE else Result := HKEY_CURRENT_USER;
end;

function EnvKey: String;
begin
  if IsAdminInstallMode then
    Result := 'SYSTEM\CurrentControlSet\Control\Session Manager\Environment'
  else
    Result := 'Environment';
end;

procedure AddToPath(Dir: String);
var
  Path: String;
begin
  if not RegQueryStringValue(EnvRoot, EnvKey, 'Path', Path) then begin
    { Path exists but cannot be read: leave it alone instead of replacing it }
    if RegValueExists(EnvRoot, EnvKey, 'Path') then exit;
    Path := '';
  end;
  if Pos(';' + Lowercase(Dir) + ';', ';' + Lowercase(Path) + ';') > 0 then exit;
  if (Path <> '') and (Path[Length(Path)] <> ';') then Path := Path + ';';
  RegWriteExpandStringValue(EnvRoot, EnvKey, 'Path', Path + Dir);
end;

procedure RemoveFromPath(Dir: String);
var
  Path: String;
  P: Integer;
begin
  if not RegQueryStringValue(EnvRoot, EnvKey, 'Path', Path) then exit;
  P := Pos(';' + Lowercase(Dir) + ';', ';' + Lowercase(Path) + ';');
  if P = 0 then exit;
  { P is also the position of Dir in Path, because the search text starts with one extra ';' }
  Delete(Path, P, Length(Dir) + 1);
  if (P > 1) and (P > Length(Path)) and (Path[Length(Path)] = ';') then
    Delete(Path, Length(Path), 1);
  RegWriteExpandStringValue(EnvRoot, EnvKey, 'Path', Path);
end;

procedure CurStepChanged(CurStep: TSetupStep);
begin
  if (CurStep = ssPostInstall) and WizardIsTaskSelected('addtopath') then
    AddToPath(ExpandConstant('{app}'));
end;

procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
begin
  if CurUninstallStep = usPostUninstall then
    RemoveFromPath(ExpandConstant('{app}'));
end;
