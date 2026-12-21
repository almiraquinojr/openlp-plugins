; SongSync for OpenLP - Windows installer (Inno Setup 6).
;
; Build from the repository root:   ISCC installer\songsync.iss
; The version is read from songsync\songsyncplugin.py; pass /DAppVersion=x.y.z to override it.
;
; The installer:
;   * installs for the current user only (no administrator rights), into the folder OpenLP 3.1.x loads
;     community plugins from: %APPDATA%\openlp\data\contrib\plugins\songsync;
;   * waits for OpenLP to be closed;
;   * before copying anything, backs up the plugin's database (<data folder>\songsync\) and OpenLP's song
;     library (<data folder>\songs\songs.sqlite) to %APPDATA%\openlp\songsync-backups\<date-time>\, keeping
;     the newest few backups;
;   * replaces the plugin folder as a whole, so files dropped by a newer version do not linger.
; The uninstaller removes the plugin folder only. It never touches the databases or the backups.
;
; Command-line parameters (besides Inno Setup's own, such as /SILENT, /VERYSILENT and /DIR=):
;   /DATADIR="<folder>"      OpenLP's data folder, when it cannot be found on its own (portable mode).
;   /BACKUPDIR="<folder>"    Where to put the backups instead of %APPDATA%\openlp\songsync-backups.
;   /OPENLPREGKEY="<key>"    The HKEY_CURRENT_USER key to read the data path from, instead of
;                            Software\OpenLP\OpenLP\advanced. For installer-test.ps1.

#define AppName "SongSync for OpenLP"
; installer-test.ps1 builds with its own AppId, so its test installs never replace a real install's entry in
; Installed apps.
#ifndef AppId
  #define AppId "{{5B1E7C2A-8F3D-4E6B-9A41-2C7D0E9F6B13}"
#endif
#define PluginSource AddBackslash(SourcePath) + "..\songsync"

#ifndef AppVersion
  #define VersionFile FileOpen(PluginSource + "\songsyncplugin.py")
  #if !VersionFile
    #error Cannot open songsync\songsyncplugin.py to read the version
  #endif
  #define AppVersion ""
  #sub ReadVersionLine
    #define Line FileRead(VersionFile)
    #if Pos("__version__ = '", Line) == 1
      #define public AppVersion Copy(Line, 16, RPos("'", Line) - 16)
    #endif
  #endsub
  #for {0; AppVersion == "" && !FileEof(VersionFile); 0} ReadVersionLine
  #expr FileClose(VersionFile)
  #if AppVersion == ""
    #error No __version__ line found in songsync\songsyncplugin.py
  #endif
#endif

[Setup]
AppId={#AppId}
AppName={#AppName}
AppVersion={#AppVersion}
AppVerName={#AppName} {#AppVersion}
AppPublisher=River of Life Church
AppPublisherURL=https://github.com/river-of-life-church/openlp-syncsongs
DefaultDirName={userappdata}\openlp\data\contrib\plugins\songsync
DisableDirPage=yes
DisableProgramGroupPage=yes
DisableReadyPage=no
PrivilegesRequired=lowest
UsePreviousAppDir=no
Uninstallable=yes
UninstallDisplayName={#AppName}
OutputDir=..\dist
OutputBaseFilename=SongSync-Setup-{#AppVersion}
LicenseFile=..\LICENSE
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
SetupLogging=yes
VersionInfoVersion={#AppVersion}

[Messages]
FinishedLabel=SongSync has been installed.%n%nIf this is the first install: start OpenLP, open Settings > Manage Plugins and set SongSync to Active, then enter this computer's name, the server URL and the API token in Settings > Configure OpenLP > SongSync.

[InstallDelete]
; The plugin's code is replaced as a whole, so files dropped by a newer version do not linger. Its data lives in
; <data folder>\songsync and is not touched; the uninstaller (unins*.exe/.dat) in this folder is kept.
Type: files; Name: "{app}\*.py"
Type: filesandordirs; Name: "{app}\lib"
Type: filesandordirs; Name: "{app}\__pycache__"

[Files]
Source: "{#PluginSource}\*"; DestDir: "{app}"; Excludes: "__pycache__,*.pyc"; Flags: recursesubdirs ignoreversion

[UninstallDelete]
; Byte code OpenLP's Python wrote while the plugin was in use.
Type: filesandordirs; Name: "{app}\__pycache__"
Type: filesandordirs; Name: "{app}\lib\__pycache__"
Type: dirifempty; Name: "{app}"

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
    'Backup made by the SongSync installer before installing version {#AppVersion}.' + #13#10 +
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
  Upgrading := FileExists(ExpandConstant('{app}\songsyncplugin.py'));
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

procedure CurPageChanged(CurPageID: Integer);
begin
  if (CurPageID = wpFinished) and (BackupFolder <> '') then
    WizardForm.FinishedLabel.Caption := WizardForm.FinishedLabel.Caption + #13#10 + #13#10 +
      'The song databases were backed up to:' + #13#10 + BackupFolder;
end;
