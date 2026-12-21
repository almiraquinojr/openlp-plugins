; Interactive Song Editor for OpenLP - Windows installer (Inno Setup 6).
;
; Build from the repository root:   ISCC installer\interactiveeditor.iss
; The version is read from interactiveeditor\interactiveeditorplugin.py; pass /DAppVersion=x.y.z to override it.
;
; It installs for the current user only (no administrator rights), into the folder OpenLP 3.1.x loads community
; plugins from: %APPDATA%\openlp\data\contrib\plugins\interactiveeditor. It waits for OpenLP to be closed and replaces
; the plugin folder's code as a whole. The plugin has no data of its own and the installer touches no other folder.

#define AppName "Interactive Song Editor for OpenLP"
; installer-test.ps1 builds with its own AppId, so its test installs never replace a real install's entry in
; Installed apps.
#ifndef AppId
  #define AppId "{{A3D0B6B5-6E0C-4B0E-8C55-0F5E7B9D2C41}"
#endif
#define PluginSource AddBackslash(SourcePath) + "..\interactiveeditor"

#ifndef AppVersion
  #define VersionFile FileOpen(PluginSource + "\interactiveeditorplugin.py")
  #if !VersionFile
    #error Cannot open interactiveeditor\interactiveeditorplugin.py to read the version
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
    #error No __version__ line found in interactiveeditor\interactiveeditorplugin.py
  #endif
#endif

[Setup]
AppId={#AppId}
AppName={#AppName}
AppVersion={#AppVersion}
AppVerName={#AppName} {#AppVersion}
AppPublisher=River of Life Church
DefaultDirName={userappdata}\openlp\data\contrib\plugins\interactiveeditor
DisableDirPage=yes
DisableProgramGroupPage=yes
DisableReadyPage=no
PrivilegesRequired=lowest
UsePreviousAppDir=no
Uninstallable=yes
UninstallDisplayName={#AppName}
OutputDir=..\dist
OutputBaseFilename=InteractiveEditor-Setup-{#AppVersion}
LicenseFile=..\LICENSE
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
SetupLogging=yes
VersionInfoVersion={#AppVersion}

[Messages]
FinishedLabel=The Interactive Song Editor has been installed.%n%nStart OpenLP, edit a song, and press the button above the lyrics to switch to interactive editing.

[InstallDelete]
; The code is replaced as a whole, so files dropped by a newer version do not linger. The uninstaller
; (unins*.exe/.dat) in this folder is kept.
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

function PrepareToInstall(var NeedsRestart: Boolean): String;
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
end;
