; OpenLP Toolbox - Windows installer (Inno Setup 6) for the plugins in this repository.
;
; Build from the repository root:   ISCC installer\openlp-toolbox.iss
; The installer has no version of its own, only the date it was built. The environment variable BUILD_DATE sets another
; one, such as 2026.12.23.1 for a second release on a day. The plugins' versions are read from their code.
;
; The installer:
;   * installs for the current user only (no administrator rights), into the folder OpenLP 3.1.x loads community
;     plugins from: %APPDATA%\openlp\data\contrib\plugins\<plugin>;
;   * lets the user choose the plugins. The ones already there are ticked, or all of them on a first install.
;     Unticking an installed plugin removes its code;
;   * adds Toolbox Updates to any choice, which offers updates of the plugins in OpenLP;
;   * waits for OpenLP to be closed;
;   * before copying anything, backs up SongSync's database (<data folder>\songsync\) and OpenLP's song library
;     (<data folder>\songs\songs.sqlite) to %APPDATA%\openlp\songsync-backups\<date-time>\, keeping the newest few;
;   * replaces each plugin's code as a whole, so files dropped by a newer version do not linger. A plugin that is
;     already newer than the one in the installer is kept as it is;
;   * removes Plugin Updates, which is what Toolbox Updates was called before;
;   * takes over from the separate SongSync and Interactive Song Editor installers: their entries in Installed apps
;     are removed, as uninstalling through them would remove a plugin this installer manages.
; The uninstaller removes the plugins only. It never touches the databases, the settings or the backups.
;
; Command-line parameters (besides Inno Setup's own, such as /SILENT, /VERYSILENT and /DIR=):
;   /COMPONENTS="songsync,songselect"   The plugins to have installed: songselect, interactiveeditor, songsync,
;                            wpsoffice, serviceautomation, tweaks.
;                            Others are removed. Without it, a silent install updates the plugins already there.
;   /DATADIR="<folder>"      OpenLP's data folder, when it cannot be found on its own (portable mode).
;   /BACKUPDIR="<folder>"    Where to put the backups instead of %APPDATA%\openlp\songsync-backups.
;   /OPENLPREGKEY="<key>"    The HKEY_CURRENT_USER key to read the data path from, instead of
;                            Software\OpenLP\OpenLP\advanced. For installer-test.ps1.

#define AppName "OpenLP Toolbox"
#define BuildDate GetEnv("BUILD_DATE")
#if BuildDate == ""
  #define BuildDate GetDateTimeString('yyyy/mm/dd', '.', ':')
#endif
; installer-test.ps1 builds with its own IDs, so its test installs never replace a real install's entry in
; Installed apps.
#ifndef AppId
  #define AppId "{{D46B1F0E-92C7-4A35-8E1D-6B70C5A9F324}"
#endif
; The separate installers this one replaces
#ifndef OldSongSyncId
  #define OldSongSyncId "{5B1E7C2A-8F3D-4E6B-9A41-2C7D0E9F6B13}"
#endif
#ifndef OldEditorId
  #define OldEditorId "{A3D0B6B5-6E0C-4B0E-8C55-0F5E7B9D2C41}"
#endif

#define Root AddBackslash(SourcePath) + "..\"
#define SongSelectSource Root + "songselect\songselect"
#define EditorSource Root + "interactive-editor\interactiveeditor"
#define SongSyncSource Root + "songsync\songsync"
#define WpsOfficeSource Root + "wps-office\wpsoffice"
#define ServiceAutomationSource Root + "service-automation\serviceautomation"
#define TweaksSource Root + "tweaks\tweaks"
#define UpdatesSource Root + "toolbox-updates\toolboxupdates"

; ReadPluginVersion: sets PluginVersion from the __version__ line in PluginFile
#define public PluginFile ""
#define public PluginVersion ""
#define public VersionHandle 0
#sub ReadVersionLine
  #define Line FileRead(VersionHandle)
  #if Pos("__version__ = '", Line) == 1
    #define public PluginVersion Copy(Line, 16, RPos("'", Line) - 16)
  #endif
#endsub
#sub ReadPluginVersion
  #define public PluginVersion ""
  #define public VersionHandle FileOpen(PluginFile)
  #if !VersionHandle
    #error Cannot open a plugin's code to read its version
  #endif
  #for {0; PluginVersion == "" && !FileEof(VersionHandle); 0} ReadVersionLine
  #expr FileClose(VersionHandle)
  #if PluginVersion == ""
    #error No __version__ line found in a plugin's code
  #endif
#endsub
#define public PluginFile SongSelectSource + "\songselectplugin.py"
#expr ReadPluginVersion
#define SongSelectVersion PluginVersion
#define public PluginFile EditorSource + "\interactiveeditorplugin.py"
#expr ReadPluginVersion
#define EditorVersion PluginVersion
#define public PluginFile SongSyncSource + "\songsyncplugin.py"
#expr ReadPluginVersion
#define SongSyncVersion PluginVersion
#define public PluginFile WpsOfficeSource + "\wpsofficeplugin.py"
#expr ReadPluginVersion
#define WpsOfficeVersion PluginVersion
#define public PluginFile ServiceAutomationSource + "\serviceautomationplugin.py"
#expr ReadPluginVersion
#define ServiceAutomationVersion PluginVersion
#define public PluginFile TweaksSource + "\tweaksplugin.py"
#expr ReadPluginVersion
#define TweaksVersion PluginVersion
#define public PluginFile UpdatesSource + "\toolboxupdatesplugin.py"
#expr ReadPluginVersion
#define UpdatesVersion PluginVersion

[Setup]
AppId={#AppId}
AppName={#AppName}
AppVersion={#BuildDate}
AppVerName={#AppName}
DefaultDirName={userappdata}\openlp\data\contrib
UninstallFilesDir={app}\uninstall
DisableDirPage=yes
DisableProgramGroupPage=yes
DisableReadyPage=no
AlwaysShowComponentsList=yes
PrivilegesRequired=lowest
UsePreviousAppDir=no
UsePreviousSetupType=no
Uninstallable=yes
UninstallDisplayName={#AppName}
OutputDir=..\dist
OutputBaseFilename=OpenLP-Toolbox-Setup
LicenseFile=..\LICENSE
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
SetupLogging=yes
VersionInfoVersion={#BuildDate}

[Messages]
WizardSelectComponents=Choose Plugins
SelectComponentsDesc=Which plugins do you want in OpenLP?
SelectComponentsLabel2=Tick the plugins you want. Unticking an installed plugin removes it; your songs and settings are kept. OpenLP will tell you when there are updates.
NoUninstallWarningTitle=Remove Plugins
NoUninstallWarning=These plugins are installed and will be removed:%n%n%1%n%nYour songs and settings are kept. Do you want to continue?

[Types]
Name: "custom"; Description: "Custom"; Flags: iscustom

[Components]
Name: "songselect"; Description: "SongSelect in Your Browser {#SongSelectVersion} - import songs from CCLI SongSelect"; Types: custom
Name: "interactiveeditor"; Description: "Interactive Editor {#EditorVersion} - edit songs and custom slides next to how they look"; Types: custom
Name: "songsync"; Description: "SongSync {#SongSyncVersion} - keep songs the same on several computers"; Types: custom
Name: "wpsoffice"; Description: "WPS Office {#WpsOfficeVersion} - show presentations with WPS Office"; Types: custom
Name: "serviceautomation"; Description: "Service Automation {#ServiceAutomationVersion} - start items at a time or after another one, and a countdown"; Types: custom
Name: "tweaks"; Description: "Tweaks {#TweaksVersion} - small corrections of OpenLP, to choose from"; Types: custom

[InstallDelete]
; The code is replaced as a whole when a plugin is updated, and removed when it was unticked. A newer one is kept.
Type: files; Name: "{app}\plugins\songselect\*.py"; Check: RemovesCode('songselect')
Type: filesandordirs; Name: "{app}\plugins\songselect\lib"; Check: RemovesCode('songselect')
Type: filesandordirs; Name: "{app}\plugins\songselect\__pycache__"; Check: RemovesCode('songselect')
Type: files; Name: "{app}\plugins\interactiveeditor\*.py"; Check: RemovesCode('interactiveeditor')
Type: filesandordirs; Name: "{app}\plugins\interactiveeditor\lib"; Check: RemovesCode('interactiveeditor')
Type: filesandordirs; Name: "{app}\plugins\interactiveeditor\__pycache__"; Check: RemovesCode('interactiveeditor')
Type: files; Name: "{app}\plugins\songsync\*.py"; Check: RemovesCode('songsync')
Type: filesandordirs; Name: "{app}\plugins\songsync\lib"; Check: RemovesCode('songsync')
Type: filesandordirs; Name: "{app}\plugins\songsync\__pycache__"; Check: RemovesCode('songsync')
Type: files; Name: "{app}\plugins\wpsoffice\*.py"; Check: RemovesCode('wpsoffice')
Type: filesandordirs; Name: "{app}\plugins\wpsoffice\lib"; Check: RemovesCode('wpsoffice')
Type: filesandordirs; Name: "{app}\plugins\wpsoffice\__pycache__"; Check: RemovesCode('wpsoffice')
Type: files; Name: "{app}\plugins\serviceautomation\*.py"; Check: RemovesCode('serviceautomation')
Type: files; Name: "{app}\plugins\tweaks\*.py"; Check: RemovesCode('tweaks')
Type: filesandordirs; Name: "{app}\plugins\serviceautomation\lib"; Check: RemovesCode('serviceautomation')
Type: filesandordirs; Name: "{app}\plugins\tweaks\lib"; Check: RemovesCode('tweaks')
Type: filesandordirs; Name: "{app}\plugins\serviceautomation\__pycache__"; Check: RemovesCode('serviceautomation')
Type: filesandordirs; Name: "{app}\plugins\tweaks\__pycache__"; Check: RemovesCode('tweaks')
Type: files; Name: "{app}\plugins\toolboxupdates\*.py"; Check: RemovesCode('toolboxupdates')
Type: filesandordirs; Name: "{app}\plugins\toolboxupdates\lib"; Check: RemovesCode('toolboxupdates')
Type: filesandordirs; Name: "{app}\plugins\toolboxupdates\__pycache__"; Check: RemovesCode('toolboxupdates')
; The old name of Toolbox Updates: with both, updates would be offered twice
Type: files; Name: "{app}\plugins\pluginupdates\*.py"
Type: filesandordirs; Name: "{app}\plugins\pluginupdates\lib"
Type: filesandordirs; Name: "{app}\plugins\pluginupdates\__pycache__"
Type: dirifempty; Name: "{app}\plugins\pluginupdates"

[Files]
Source: "{#SongSelectSource}\*"; DestDir: "{app}\plugins\songselect"; Components: songselect; Check: RemovesCode('songselect'); Excludes: "__pycache__,*.pyc"; Flags: recursesubdirs ignoreversion
Source: "{#EditorSource}\*"; DestDir: "{app}\plugins\interactiveeditor"; Components: interactiveeditor; Check: RemovesCode('interactiveeditor'); Excludes: "__pycache__,*.pyc"; Flags: recursesubdirs ignoreversion
Source: "{#SongSyncSource}\*"; DestDir: "{app}\plugins\songsync"; Components: songsync; Check: RemovesCode('songsync'); Excludes: "__pycache__,*.pyc"; Flags: recursesubdirs ignoreversion
Source: "{#WpsOfficeSource}\*"; DestDir: "{app}\plugins\wpsoffice"; Components: wpsoffice; Check: RemovesCode('wpsoffice'); Excludes: "__pycache__,*.pyc"; Flags: recursesubdirs ignoreversion
Source: "{#ServiceAutomationSource}\*"; DestDir: "{app}\plugins\serviceautomation"; Components: serviceautomation; Check: RemovesCode('serviceautomation'); Excludes: "__pycache__,*.pyc"; Flags: recursesubdirs ignoreversion
Source: "{#TweaksSource}\*"; DestDir: "{app}\plugins\tweaks"; Components: tweaks; Check: RemovesCode('tweaks'); Excludes: "__pycache__,*.pyc"; Flags: recursesubdirs ignoreversion
Source: "{#UpdatesSource}\*"; DestDir: "{app}\plugins\toolboxupdates"; Components: songselect or interactiveeditor or songsync or wpsoffice or serviceautomation or tweaks; Check: RemovesCode('toolboxupdates'); Excludes: "__pycache__,*.pyc"; Flags: recursesubdirs ignoreversion

[UninstallDelete]
; Everything a plugin has, not only what this installer put there: also byte code OpenLP's Python wrote, and the files
; of a newer version that came another way.
Type: files; Name: "{app}\plugins\songselect\*.py"
Type: filesandordirs; Name: "{app}\plugins\songselect\lib"
Type: filesandordirs; Name: "{app}\plugins\songselect\__pycache__"
Type: dirifempty; Name: "{app}\plugins\songselect"
Type: files; Name: "{app}\plugins\interactiveeditor\*.py"
Type: filesandordirs; Name: "{app}\plugins\interactiveeditor\lib"
Type: filesandordirs; Name: "{app}\plugins\interactiveeditor\__pycache__"
Type: dirifempty; Name: "{app}\plugins\interactiveeditor"
Type: files; Name: "{app}\plugins\songsync\*.py"
Type: filesandordirs; Name: "{app}\plugins\songsync\lib"
Type: filesandordirs; Name: "{app}\plugins\songsync\__pycache__"
Type: dirifempty; Name: "{app}\plugins\songsync"
Type: files; Name: "{app}\plugins\wpsoffice\*.py"
Type: filesandordirs; Name: "{app}\plugins\wpsoffice\lib"
Type: filesandordirs; Name: "{app}\plugins\wpsoffice\__pycache__"
Type: dirifempty; Name: "{app}\plugins\wpsoffice"
Type: files; Name: "{app}\plugins\serviceautomation\*.py"
Type: files; Name: "{app}\plugins\tweaks\*.py"
Type: filesandordirs; Name: "{app}\plugins\serviceautomation\lib"
Type: filesandordirs; Name: "{app}\plugins\tweaks\lib"
Type: filesandordirs; Name: "{app}\plugins\serviceautomation\__pycache__"
Type: filesandordirs; Name: "{app}\plugins\tweaks\__pycache__"
Type: dirifempty; Name: "{app}\plugins\serviceautomation"
Type: dirifempty; Name: "{app}\plugins\tweaks"
Type: files; Name: "{app}\plugins\toolboxupdates\*.py"
Type: filesandordirs; Name: "{app}\plugins\toolboxupdates\lib"
Type: filesandordirs; Name: "{app}\plugins\toolboxupdates\__pycache__"
Type: dirifempty; Name: "{app}\plugins\toolboxupdates"
; Downloaded updates, and what they replaced
Type: filesandordirs; Name: "{app}\updates"

[Code]
const
  MaxBackups = 5;
  DefaultOpenLPRegKey = 'Software\OpenLP\OpenLP\advanced';

{ ---- OpenLP running? ------------------------------------------------------------------------------- }

function IsOpenLPRunning(): Boolean;
var
  Locator, Service, Processes: Variant;
begin
  Result := False;
  try
    Locator := CreateOleObject('WbemScripting.SWbemLocator');
    Service := Locator.ConnectServer('.', 'root\CIMV2');
    Processes := Service.ExecQuery('SELECT ProcessId FROM Win32_Process WHERE Name = ''OpenLP.exe''');
    Result := Processes.Count > 0;
  except
    Log('Could not check whether OpenLP is running: ' + GetExceptionMessage);
  end;
end;

{ ---- OpenLP's data folder ------------------------------------------------------------------------- }

{ Decodes a JSON string literal whose opening quote is at S[I]; on return I is just past its closing quote. }
function ReadJsonString(const S: String; var I: Integer): String;
var
  C: Char;
begin
  Result := '';
  I := I + 1;
  while (I <= Length(S)) and (S[I] <> '"') do
  begin
    C := S[I];
    if (C = '\') and (I < Length(S)) then
    begin
      I := I + 1;
      C := S[I];
      case C of
        'n': C := #10;
        'r': C := #13;
        't': C := #9;
        'b': C := #8;
        'f': C := #12;
        'u':
          begin
            C := Chr(StrToInt('$' + Copy(S, I + 1, 4)));
            I := I + 4;
          end;
      end;
    end;
    Result := Result + C;
    I := I + 1;
  end;
  I := I + 1;
end;

// OpenLP 3 saves a moved data folder as JSON, such as
//   {"parts": ["D:\\", "Church Data", "OpenLP"], "json_meta": {"class": "Path", "version": 1}}
// Older versions saved a plain path. Returns '' if the value cannot be read.
function DataPathFromSetting(const Value: String): String;
var
  I: Integer;
  Part: String;
begin
  Result := '';
  if (Value = '') or (Value[1] <> '{') then
  begin
    Result := Value;
    Exit;
  end;
  I := Pos('"parts"', Value);
  if I = 0 then
    Exit;
  I := I + Length('"parts"');
  while (I <= Length(Value)) and (Value[I] <> '[') do
    I := I + 1;
  while (I <= Length(Value)) and (Value[I] <> ']') do
  begin
    if Value[I] = '"' then
    begin
      Part := ReadJsonString(Value, I);
      if Result = '' then
        Result := Part
      else
        Result := AddBackslash(Result) + Part;
    end
    else
      I := I + 1;
  end;
end;

function FindDataFolder(): String;
var
  RegKey, Value: String;
begin
  Result := ExpandConstant('{param:DATADIR}');
  if Result <> '' then
  begin
    Log('Data folder from /DATADIR: ' + Result);
    Exit;
  end;
  RegKey := ExpandConstant('{param:OPENLPREGKEY|' + DefaultOpenLPRegKey + '}');
  if RegQueryStringValue(HKEY_CURRENT_USER, RegKey, 'data path', Value) and (Value <> '') then
  begin
    Result := DataPathFromSetting(Value);
    if Result <> '' then
    begin
      Log('Data folder from OpenLP''s settings: ' + Result);
      Exit;
    end;
    Log('Could not read OpenLP''s data path setting: ' + Value);
  end;
  Result := ExpandConstant('{userappdata}\openlp\data');
  Log('Data folder (default): ' + Result);
end;

function HasDatabases(const DataFolder: String): Boolean;
begin
  Result := FileExists(AddBackslash(DataFolder) + 'songsync\songsync.sqlite') or
            FileExists(AddBackslash(DataFolder) + 'songs\songs.sqlite');
end;

{ ---- Backup -------------------------------------------------------------------------------------- }

function CopyMatching(const SourceDir, Pattern, DestDir: String): Integer;
var
  Found: TFindRec;
begin
  Result := 0;
  if FindFirst(AddBackslash(SourceDir) + Pattern, Found) then
  try
    repeat
      if (Found.Attributes and FILE_ATTRIBUTE_DIRECTORY) = 0 then
      begin
        if not ForceDirectories(DestDir) then
          RaiseException('Cannot create ' + DestDir);
        if not FileCopy(AddBackslash(SourceDir) + Found.Name, AddBackslash(DestDir) + Found.Name, False) then
          RaiseException('Cannot copy ' + AddBackslash(SourceDir) + Found.Name);
        Result := Result + 1;
      end;
    until not FindNext(Found);
  finally
    FindClose(Found);
  end;
end;

procedure PruneBackups(const BackupRoot: String);
var
  Found: TFindRec;
  Names: TStringList;
  I: Integer;
begin
  Names := TStringList.Create;
  try
    if FindFirst(AddBackslash(BackupRoot) + '*', Found) then
    try
      repeat
        if ((Found.Attributes and FILE_ATTRIBUTE_DIRECTORY) <> 0) and (Found.Name <> '.') and (Found.Name <> '..') then
          Names.Add(Found.Name);
      until not FindNext(Found);
    finally
      FindClose(Found);
    end;
    { The names are yyyy-mm-dd-hhnnss, so sorting them sorts by age. }
    Names.Sort;
    for I := 0 to Names.Count - 1 - MaxBackups do
    begin
      Log('Removing old backup ' + Names[I]);
      DelTree(AddBackslash(BackupRoot) + Names[I], True, True, True);
    end;
  finally
    Names.Free;
  end;
end;

{ Copies the databases to a new backup folder. Returns the folder, or '' when there was nothing to back up. }
function BackUpDatabases(const DataFolder: String): String;
var
  BackupRoot, Target: String;
  Copied: Integer;
begin
  Result := '';
  if not HasDatabases(DataFolder) then
    Exit;
  BackupRoot := ExpandConstant('{param:BACKUPDIR|{userappdata}\openlp\songsync-backups}');
  Target := AddBackslash(BackupRoot) + GetDateTimeString('yyyy-mm-dd-hhnnss', '-', '-');
  { Same layout as the data folder, so restoring means copying these folders back over it. }
  Copied := CopyMatching(AddBackslash(DataFolder) + 'songsync', '*', AddBackslash(Target) + 'songsync');
  Copied := Copied + CopyMatching(AddBackslash(DataFolder) + 'songs', 'songs.sqlite*', AddBackslash(Target) + 'songs');
  SaveStringToFile(AddBackslash(Target) + 'README.txt',
    'Backup made by the OpenLP Toolbox installer of {#BuildDate}, before it changed the plugins.' + #13#10 +
    'Data folder: ' + DataFolder + #13#10 + #13#10 +
    'To restore: close OpenLP, then copy the songsync and songs folders here over the ones in the data folder.' + #13#10,
    False);
  Log(Format('Backed up %d file(s) to %s', [Copied, Target]));
  PruneBackups(BackupRoot);
  Result := Target;
end;

{ ---- Install steps ------------------------------------------------------------------------------- }

var
  BackupFolder: String;

function PrepareToInstall(var NeedsRestart: Boolean): String;
var
  DataFolder: String;
  Upgrading: Boolean;
begin
  Result := '';

  while IsOpenLPRunning() do
  begin
    if WizardSilent() then
    begin
      Result := 'OpenLP is running. Close OpenLP and run the installer again.';
      Exit;
    end;
    if MsgBox('OpenLP is running. Close OpenLP, then press Retry.', mbError, MB_RETRYCANCEL) = IDCANCEL then
    begin
      Result := 'OpenLP is still running. Close OpenLP and run the installer again.';
      Exit;
    end;
  end;

  DataFolder := FindDataFolder();
  Upgrading := FileExists(ExpandConstant('{app}\plugins\songsync\songsyncplugin.py'));
  if Upgrading and not HasDatabases(DataFolder) and not WizardSilent() then
  begin
    { The plugin was in use, so its database should exist: the data folder is probably elsewhere (portable mode). }
    if MsgBox('No OpenLP song database was found in' + #13#10 + DataFolder + #13#10 + #13#10 +
              'Choose OpenLP''s data folder so it can be backed up?', mbConfirmation, MB_YESNO) = IDYES then
    begin
      if BrowseForFolder('Choose OpenLP''s data folder (the one with the songs and songsync folders):',
                         DataFolder, False) then
        Log('Data folder chosen: ' + DataFolder);
    end;
  end;

  try
    BackupFolder := BackUpDatabases(DataFolder);
    if BackupFolder = '' then
      Log('Nothing to back up in ' + DataFolder);
  except
    Log('Backup failed: ' + GetExceptionMessage);
    if WizardSilent() then
      Result := 'Could not back up the song databases: ' + GetExceptionMessage
    else if MsgBox('Could not back up the song databases:' + #13#10 + GetExceptionMessage + #13#10 + #13#10 +
                   'Install without a backup?', mbError, MB_YESNO or MB_DEFBUTTON2) = IDNO then
      Result := 'Installation cancelled: the song databases could not be backed up.';
  end;
end;

{ ---- Choosing plugins ----------------------------------------------------------------------------- }

// Not {app}: that is not known yet when the wizard is set up
function IsPluginInstalled(const Name: String): Boolean;
begin
  Result := FileExists(AddBackslash(WizardDirValue) + 'plugins\' + Name + '\' + Name + 'plugin.py');
end;

{ Ticks what is installed already, or everything on a first install. }
procedure TickInstalledPlugins();
var
  Names: TArrayOfString;
  I: Integer;
  Any: Boolean;
begin
  Names := ['songselect', 'interactiveeditor', 'songsync', 'wpsoffice', 'serviceautomation', 'tweaks'];
  Any := False;
  for I := 0 to GetArrayLength(Names) - 1 do
    Any := Any or IsPluginInstalled(Names[I]);
  for I := 0 to GetArrayLength(Names) - 1 do
    if IsPluginInstalled(Names[I]) or not Any then
      WizardSelectComponents(Names[I])
    else
      WizardSelectComponents('!' + Names[I]);
end;

{ The version of the installed plugin, or '' }
function InstalledVersion(const Name: String): String;
var
  Lines: TArrayOfString;
  I: Integer;
begin
  Result := '';
  if not LoadStringsFromFile(AddBackslash(WizardDirValue) + 'plugins\' + Name + '\' + Name + 'plugin.py', Lines) then
    Exit;
  for I := 0 to GetArrayLength(Lines) - 1 do
    if Pos('__version__ = ''', Lines[I]) = 1 then
    begin
      Result := Copy(Lines[I], 16, Length(Lines[I]));
      Result := Copy(Result, 1, Pos('''', Result) - 1);
      Exit;
    end;
end;

function BundledVersion(const Name: String): String;
begin
  case Name of
    'songselect': Result := '{#SongSelectVersion}';
    'interactiveeditor': Result := '{#EditorVersion}';
    'songsync': Result := '{#SongSyncVersion}';
    'wpsoffice': Result := '{#WpsOfficeVersion}';
    'serviceautomation': Result := '{#ServiceAutomationVersion}';
    'tweaks': Result := '{#TweaksVersion}';
    'toolboxupdates': Result := '{#UpdatesVersion}';
  end;
end;

{ Whether the installed plugin is newer than the one in this installer. A version that cannot be read is not. }
function IsNewerInstalled(const Name: String): Boolean;
var
  Installed, Bundled: Int64;
begin
  Result := StrToVersion(InstalledVersion(Name), Installed) and StrToVersion(BundledVersion(Name), Bundled) and
            (ComparePackedVersion(Installed, Bundled) > 0);
end;

{ Whether to remove the installed code: to replace it, or because the plugin was unticked }
function RemovesCode(Name: String): Boolean;
begin
  { Toolbox Updates is no choice of its own: it comes with any other }
  if Name = 'toolboxupdates' then
    Result := not (WizardIsComponentSelected('songselect or interactiveeditor or songsync or wpsoffice or serviceautomation or tweaks') and IsNewerInstalled(Name))
  else
    Result := not (WizardIsComponentSelected(Name) and IsNewerInstalled(Name));
end;

{ Makes a text name the version a plugin will have, which is the installed one if that is newer }
procedure NameNewerVersion(const Name, Title: String; var Text: String);
begin
  if IsNewerInstalled(Name) then
    StringChangeEx(Text, Title + ' ' + BundledVersion(Name) + ' ', Title + ' ' + InstalledVersion(Name) + ' ', True);
end;

procedure NameNewerVersions(var Text: String);
begin
  NameNewerVersion('songselect', 'SongSelect in Your Browser', Text);
  NameNewerVersion('interactiveeditor', 'Interactive Editor', Text);
  NameNewerVersion('songsync', 'SongSync', Text);
  NameNewerVersion('wpsoffice', 'WPS Office', Text);
  NameNewerVersion('serviceautomation', 'Service Automation', Text);
  NameNewerVersion('tweaks', 'Tweaks', Text);
end;

procedure InitializeWizard();
var
  I: Integer;
  Caption: String;
begin
  for I := 0 to WizardForm.ComponentsList.Items.Count - 1 do
  begin
    Caption := WizardForm.ComponentsList.ItemCaption[I];
    NameNewerVersions(Caption);
    WizardForm.ComponentsList.ItemCaption[I] := Caption;
  end;
  { /COMPONENTS= is an explicit choice }
  if ExpandConstant('{param:COMPONENTS|-}') = '-' then
    TickInstalledPlugins();
end;

function RemovedPlugin(const Name, Title: String): String;
begin
  Result := '';
  if IsPluginInstalled(Name) and not WizardIsComponentSelected(Name) then
    Result := '      ' + Title + #13#10;
end;

function KeptPlugin(const Name, Title: String): String;
begin
  Result := '';
  if WizardIsComponentSelected(Name) and IsNewerInstalled(Name) then
    Result := '      ' + Title + ' ' + InstalledVersion(Name) + #13#10;
end;

function UpdateReadyMemo(Space, NewLine, MemoUserInfoInfo, MemoDirInfo, MemoTypeInfo, MemoComponentsInfo,
  MemoGroupInfo, MemoTasksInfo: String): String;
var
  Removed, Kept: String;
begin
  Result := MemoComponentsInfo;
  NameNewerVersions(Result);
  Removed := RemovedPlugin('songselect', 'SongSelect in Your Browser') +
             RemovedPlugin('interactiveeditor', 'Interactive Editor') +
             RemovedPlugin('songsync', 'SongSync') +
             RemovedPlugin('wpsoffice', 'WPS Office') +
             RemovedPlugin('serviceautomation', 'Service Automation') +
             RemovedPlugin('tweaks', 'Tweaks');
  if Removed <> '' then
    Result := Result + NewLine + NewLine + 'Will be removed:' + NewLine + Removed;
  Kept := KeptPlugin('songselect', 'SongSelect in Your Browser') +
          KeptPlugin('interactiveeditor', 'Interactive Editor') +
          KeptPlugin('songsync', 'SongSync') +
          KeptPlugin('wpsoffice', 'WPS Office') +
          KeptPlugin('serviceautomation', 'Service Automation') +
          KeptPlugin('tweaks', 'Tweaks');
  if Kept <> '' then
    Result := Result + NewLine + NewLine + 'Already newer than in this installer, and kept:' + NewLine + Kept;
end;

{ ---- The separate installers ---------------------------------------------------------------------- }

{ Removes a plugin's own uninstaller and its entry in Installed apps, if that entry is for this very folder. }
procedure RetireOldInstaller(const Name, OldAppId: String);
var
  Folder, Key, Location: String;
begin
  Folder := ExpandConstant('{app}\plugins\') + Name;
  Key := 'Software\Microsoft\Windows\CurrentVersion\Uninstall\' + OldAppId + '_is1';
  if RegQueryStringValue(HKEY_CURRENT_USER, Key, 'InstallLocation', Location) and
     (CompareText(RemoveBackslashUnlessRoot(Location), Folder) = 0) then
  begin
    Log('Taking over from the separate installer of ' + Name);
    RegDeleteKeyIncludingSubkeys(HKEY_CURRENT_USER, Key);
    DelTree(Folder + '\unins*', False, True, False);
  end;
  { Only goes when empty: after the plugin was unticked }
  RemoveDir(Folder);
end;

procedure CurStepChanged(CurStep: TSetupStep);
begin
  if CurStep = ssPostInstall then
  begin
    RetireOldInstaller('songsync', '{#OldSongSyncId}');
    RetireOldInstaller('interactiveeditor', '{#OldEditorId}');
    RemoveDir(ExpandConstant('{app}\plugins\songselect'));
    RemoveDir(ExpandConstant('{app}\plugins\wpsoffice'));
    RemoveDir(ExpandConstant('{app}\plugins\serviceautomation'));
    RemoveDir(ExpandConstant('{app}\plugins\tweaks'));
    RemoveDir(ExpandConstant('{app}\plugins\toolboxupdates'));
  end;
end;

procedure CurPageChanged(CurPageID: Integer);
var
  Text: String;
begin
  if CurPageID <> wpFinished then
    Exit;
  Text := 'Your choice of plugins has been installed. Start OpenLP to use them.';
  if WizardIsComponentSelected('songselect') then
    Text := Text + #13#10 + #13#10 + 'SongSelect: choose File > Import > CCLI SongSelect.';
  if WizardIsComponentSelected('interactiveeditor') then
    Text := Text + #13#10 + #13#10 + 'Interactive Editor: edit a song or custom slides, and choose Interactive at the top right.';
  if WizardIsComponentSelected('songsync') then
    Text := Text + #13#10 + #13#10 + 'SongSync, the first time: enter the server in Settings > Configure OpenLP > SongSync.';
  if WizardIsComponentSelected('wpsoffice') then
    Text := Text + #13#10 + #13#10 + 'WPS Office: set Presentations to Active in Settings > Manage Plugins.';
  if WizardIsComponentSelected('serviceautomation') then
    Text := Text + #13#10 + #13#10 + 'Service Automation: right-click an item in the service, and choose Start at Time of Day or When It Ends.';
  if WizardIsComponentSelected('tweaks') then
    Text := Text + #13#10 + #13#10 + 'Tweaks: choose them in Settings > Configure OpenLP > Tweaks.';
  if BackupFolder <> '' then
    Text := Text + #13#10 + #13#10 + 'The song databases were backed up to:' + #13#10 + BackupFolder;
  WizardForm.FinishedLabel.Caption := Text;
  WizardForm.FinishedLabel.Height := WizardForm.FinishedPage.ClientHeight - WizardForm.FinishedLabel.Top;
end;
