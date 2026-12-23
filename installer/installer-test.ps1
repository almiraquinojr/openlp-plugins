<#
.SYNOPSIS
    Builds a test copy of the installer and checks choosing, updating, removing, backing up and uninstalling plugins.

.DESCRIPTION
    Everything happens in a temporary folder: OpenLP's plugins (/DIR), its data folder (/DATADIR), the backups
    (/BACKUPDIR) and the registry key the data path is read from (/OPENLPREGKEY, under
    HKCU\Software\OpenLPToolboxInstallerTest). The test build has its own IDs, also for the old separate installers it
    takes over from, so it never touches a real install, OpenLP's data or OpenLP's settings. OpenLP must not be running.

.EXAMPLE
    pwsh installer\installer-test.ps1
#>
[CmdletBinding()]
param([string]$Iscc)
$ErrorActionPreference = 'Stop'

$repo = Split-Path -Parent $PSScriptRoot
if (-not $Iscc) {
    $Iscc = @(
        (Get-Command ISCC.exe -ErrorAction SilentlyContinue).Source
        "$env:LOCALAPPDATA\Programs\Inno Setup 6\ISCC.exe"
        "${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe"
        "$env:ProgramFiles\Inno Setup 6\ISCC.exe"
    ) | Where-Object { $_ -and (Test-Path $_) } | Select-Object -First 1
    if (-not $Iscc) { throw 'ISCC.exe (Inno Setup 6) not found. Install it, or pass -Iscc <path>.' }
}

$sandbox = Join-Path ([IO.Path]::GetTempPath()) "openlp-toolbox-installer-test-$([guid]::NewGuid().ToString('N').Substring(0, 8))"
$contrib = Join-Path $sandbox 'contrib'
$dataDir = Join-Path $sandbox 'data'
$movedDataDir = Join-Path $sandbox 'Música da igreja\OpenLP'   # non-ASCII and a space: escaped in OpenLP's JSON
$backupDir = Join-Path $sandbox 'backups'
$regKey = 'Software\OpenLPToolboxInstallerTest\advanced'
$uninstallKey = 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall'
$appId = '{3E9A5D17-0C42-4B86-A1F3-7D2E8C6B9054}'
$oldIds = @{ songsync = '{91B7D3E0-5A6C-4F28-8D14-C0E2A7F6B385}'; interactiveeditor = '{C84F2A6D-7B19-4E53-90AE-15D8B3E7F062}' }
$sources = [ordered]@{
    songselect        = "$repo\songselect\songselect"
    interactiveeditor = "$repo\interactive-editor\interactiveeditor"
    songsync          = "$repo\songsync\songsync"
    wpsoffice         = "$repo\wps-office\wpsoffice"
    serviceautomation = "$repo\service-automation\serviceautomation"
    tweaks            = "$repo\tweaks\tweaks"
    toolboxupdates    = "$repo\toolbox-updates\toolboxupdates"
}
$failures = 0

function Check([bool]$Condition, [string]$What) {
    if ($Condition) { Write-Host "  ok    $What" -ForegroundColor Green }
    else { Write-Host "  FAIL  $What" -ForegroundColor Red; $script:failures++ }
}

function New-FakeData([string]$Folder, [string]$Tag) {
    New-Item -ItemType Directory -Force "$Folder\songsync", "$Folder\songs" | Out-Null
    Set-Content "$Folder\songsync\songsync.sqlite" "songsync db $Tag" -NoNewline
    Set-Content "$Folder\songs\songs.sqlite" "songs db $Tag" -NoNewline
    Set-Content "$Folder\songs\not-a-database.txt" 'leave me' -NoNewline
}

function Add-Leftovers([string]$Plugin) {
    New-Item -ItemType Directory -Force "$contrib\plugins\$Plugin\__pycache__", "$contrib\plugins\$Plugin\lib\__pycache__" | Out-Null
    Set-Content "$contrib\plugins\$Plugin\lib\dropped_module.py" '# removed in a later version'
    Set-Content "$contrib\plugins\$Plugin\__pycache__\x.pyc" 'bytecode'
    Set-Content "$contrib\plugins\$Plugin\lib\__pycache__\x.pyc" 'bytecode'
}

function Add-OldInstall([string]$Plugin, [string]$Location) {
    <# What a separate installer leaves: the plugin, its uninstaller and an entry in Installed apps #>
    New-Item -ItemType Directory -Force "$contrib\plugins\$Plugin" | Out-Null
    Copy-Item -Recurse -Force "$($sources[$Plugin])\*" "$contrib\plugins\$Plugin" -Exclude '__pycache__'
    Add-Leftovers $Plugin
    Set-Content "$contrib\plugins\$Plugin\unins000.exe" 'old uninstaller'
    Set-Content "$contrib\plugins\$Plugin\unins000.dat" 'old uninstaller'
    New-Item -Force "$uninstallKey\$($oldIds[$Plugin])_is1" | Out-Null
    Set-ItemProperty "$uninstallKey\$($oldIds[$Plugin])_is1" -Name InstallLocation -Value $Location
}

function Add-OldUpdater {
    <# Toolbox Updates under its old name, as an earlier release installed it #>
    Copy-Item -Recurse "$($sources.toolboxupdates)" "$contrib\plugins\pluginupdates"
    Rename-Item "$contrib\plugins\pluginupdates\toolboxupdatesplugin.py" 'pluginupdatesplugin.py'
    Add-Leftovers 'pluginupdates'
}

function Set-PluginVersion([string]$Version) {
    <# Of the installed SongSync #>
    $file = "$contrib\plugins\songsync\songsyncplugin.py"
    $code = (Get-Content $file -Raw) -replace "(?m)^__version__ = '.*'", "__version__ = '$Version'"
    Set-Content $file $code -NoNewline
}

function Test-OldEntry([string]$Plugin) { Test-Path -LiteralPath "$uninstallKey\$($oldIds[$Plugin])_is1" }

function Invoke-Setup([string[]]$Arguments) {
    $log = Join-Path $sandbox "setup-$([guid]::NewGuid().ToString('N').Substring(0, 6)).log"
    $all = @('/VERYSILENT', '/SUPPRESSMSGBOXES', '/NORESTART', "/LOG=`"$log`"", "/DIR=`"$contrib`"",
             "/BACKUPDIR=`"$backupDir`"", "/OPENLPREGKEY=`"$regKey`"") + $Arguments
    $process = Start-Process -FilePath $setup -ArgumentList $all -Wait -PassThru
    if ($process.ExitCode -ne 0) {
        Get-Content $log -ErrorAction SilentlyContinue | Select-Object -Last 30 | Write-Host
        throw "Setup exited with code $($process.ExitCode)"
    }
}

function Test-Installed([string[]]$Plugins) {
    <# Exactly these plugins and Toolbox Updates are there, each with exactly the files of the repository #>
    $Plugins += 'toolboxupdates'
    $folders = @(Get-ChildItem "$contrib\plugins" -Directory -ErrorAction SilentlyContinue | ForEach-Object Name)
    if (Compare-Object @($Plugins | Sort-Object) @($folders | Sort-Object)) {
        Write-Host "        found: $($folders -join ', ')"
        return $false
    }
    foreach ($plugin in $Plugins) {
        $source = (Resolve-Path $sources[$plugin]).Path
        $target = "$contrib\plugins\$plugin"
        $expected = Get-ChildItem $source -Recurse -Filter '*.py' | ForEach-Object { $_.FullName.Substring($source.Length) }
        $actual = Get-ChildItem $target -Recurse -File | ForEach-Object { $_.FullName.Substring($target.Length) }
        $difference = Compare-Object @($expected) @($actual)
        if ($difference) { $difference | Out-String | Write-Host; return $false }
    }
    $true
}

function Get-Backups { @(Get-ChildItem $backupDir -Directory -ErrorAction SilentlyContinue | Sort-Object Name) }

try {
    if (Get-Process OpenLP -ErrorAction SilentlyContinue) { throw 'Close OpenLP before running the installer test.' }
    New-Item -ItemType Directory -Force $sandbox | Out-Null
    Write-Host "Building a test installer in $sandbox"
    & $Iscc /Q "/O$sandbox" '/FSetup-test' "/DAppId={$appId" "/DOldSongSyncId=$($oldIds.songsync)" `
        "/DOldEditorId=$($oldIds.interactiveeditor)" "$repo\installer\openlp-toolbox.iss"
    if ($LASTEXITCODE -ne 0) { throw "ISCC failed with exit code $LASTEXITCODE" }
    $setup = Join-Path $sandbox 'Setup-test.exe'
    $data = "/DATADIR=`"$dataDir`""

    Write-Host 'First install, no OpenLP data yet'
    Invoke-Setup @($data)
    Check (Test-Installed @('songselect', 'interactiveeditor', 'songsync', 'wpsoffice', 'serviceautomation', 'tweaks')) 'all plugins are installed'
    Check ((Get-Backups).Count -eq 0) 'nothing to back up, no backup made'
    Check (Test-Path "$contrib\uninstall\unins000.exe") 'the uninstaller is outside the plugins folder'

    Write-Host 'Newer and older plugins'
    $pluginFile = "$contrib\plugins\songsync\songsyncplugin.py"
    $bundled = [regex]::Match((Get-Content $pluginFile -Raw), "(?m)^__version__ = '(.*)'").Groups[1].Value
    foreach ($version in '99.0.0', ($bundled -replace '\d+$', '100')) {
        Set-PluginVersion $version
        Set-Content "$contrib\plugins\songsync\lib\new_module.py" '# only in the newer version'
        Invoke-Setup @($data)
        Check ((Get-Content $pluginFile -Raw).Contains("__version__ = '$version'")) "$version is newer and kept"
        Check (Test-Path "$contrib\plugins\songsync\lib\new_module.py") 'with all its files'
    }
    foreach ($version in '0.0.99', $bundled, 'nonsense') {
        Set-PluginVersion $version
        Invoke-Setup @($data)
        Check (Test-Installed @('songselect', 'interactiveeditor', 'songsync', 'wpsoffice', 'serviceautomation', 'tweaks')) "$version is replaced"
    }
    Set-PluginVersion '99.0.0'
    Invoke-Setup @($data, '/COMPONENTS="songselect,interactiveeditor,wpsoffice,serviceautomation,tweaks"')
    Check (Test-Installed @('songselect', 'interactiveeditor', 'wpsoffice', 'serviceautomation', 'tweaks')) 'a newer one can still be removed'
    Invoke-Setup @($data, '/COMPONENTS="songselect,interactiveeditor,songsync,wpsoffice,serviceautomation,tweaks"')

    Write-Host 'Choosing plugins'
    Add-Leftovers 'songsync'
    Add-Leftovers 'interactiveeditor'
    New-FakeData $dataDir 'v1'
    Invoke-Setup @($data, '/COMPONENTS="songselect,songsync,wpsoffice,serviceautomation,tweaks"')
    Check (Test-Installed @('songselect', 'songsync', 'wpsoffice', 'serviceautomation', 'tweaks')) 'the plugin left out is removed, stale files are gone'
    Check ((Get-Content "$dataDir\songsync\songsync.sqlite" -Raw) -eq 'songsync db v1') 'the data folder is untouched'
    $backups = Get-Backups
    Check ($backups.Count -eq 1) 'one backup made'
    if ($backups) {
        $b = $backups[-1].FullName
        Check ((Get-Content "$b\songsync\songsync.sqlite" -Raw) -eq 'songsync db v1') 'songsync.sqlite backed up'
        Check ((Get-Content "$b\songs\songs.sqlite" -Raw) -eq 'songs db v1') 'songs.sqlite backed up'
        Check (-not (Test-Path "$b\songs\not-a-database.txt")) 'other files in songs\ not copied'
        Check (Test-Path "$b\README.txt") 'backup README.txt written'
    }

    Write-Host 'Update without a choice, with the data folder moved (read from the registry, as OpenLP saves it)'
    New-FakeData $movedDataDir 'moved'
    $driveRoot = [IO.Path]::GetPathRoot($movedDataDir)
    $json = ConvertTo-Json -Compress -InputObject ([ordered]@{
        parts = @($driveRoot) + ($movedDataDir.Substring($driveRoot.Length) -split '\\')
        json_meta = [ordered]@{ class = 'Path'; version = 1 } }) -EscapeHandling EscapeNonAscii
    New-Item -Force "HKCU:\$regKey" | Out-Null
    Set-ItemProperty "HKCU:\$regKey" -Name 'data path' -Value $json
    Start-Sleep -Seconds 1   # backup folders are named to the second
    Add-OldUpdater
    Invoke-Setup @()
    Check (-not (Test-Path "$contrib\plugins\pluginupdates")) 'Toolbox Updates is removed under its old name'
    Check (Test-Installed @('songselect', 'songsync', 'wpsoffice', 'serviceautomation', 'tweaks')) 'the same plugins are installed'
    Check ((Get-Content "$((Get-Backups)[-1].FullName)\songsync\songsync.sqlite" -Raw) -eq 'songsync db moved') `
        'backup taken from the moved data folder'

    Write-Host 'Uninstall'
    foreach ($plugin in 'songselect', 'songsync', 'wpsoffice', 'serviceautomation', 'tweaks') {
        New-Item -ItemType Directory -Force "$contrib\plugins\$plugin\lib\__pycache__" | Out-Null
        Set-Content "$contrib\plugins\$plugin\lib\__pycache__\x.pyc" 'bytecode'
        Set-Content "$contrib\plugins\$plugin\lib\new_module.py" '# of a version that came another way'
    }
    New-Item -ItemType Directory -Force "$contrib\plugins\someone-elses", "$contrib\updates\previous\songsync" | Out-Null
    Set-Content "$contrib\updates\previous\songsync\songsyncplugin.py" '# replaced by an update'
    Set-Content "$contrib\plugins\someone-elses\plugin.py" '# not ours'
    $process = Start-Process "$contrib\uninstall\unins000.exe" -ArgumentList '/VERYSILENT', '/SUPPRESSMSGBOXES', '/NORESTART' -Wait -PassThru
    # The uninstaller hands over to a copy of itself in %TEMP%; wait for that to finish too.
    foreach ($i in 1..30) { if (-not (Test-Path "$contrib\uninstall")) { break }; Start-Sleep -Milliseconds 500 }
    Check ($process.ExitCode -eq 0) 'uninstaller succeeded'
    Check ((Get-ChildItem $contrib -Recurse -File).Name -join ',' -eq 'plugin.py') "only another plugin's files are left"
    Check (-not (Test-Path -LiteralPath "$uninstallKey\${appId}_is1")) 'the entry in Installed apps is gone'
    Check ((Test-Path "$dataDir\songsync\songsync.sqlite") -and (Test-Path "$dataDir\songs\songs.sqlite")) 'the databases are kept'
    Check ((Get-Backups).Count -eq 2) 'the backups are kept'
    Remove-Item -Recurse -Force $contrib

    Write-Host 'Taking over from the separate installers; old backups are pruned'
    Add-OldInstall 'songsync' "$contrib\plugins\songsync\"
    Add-OldInstall 'interactiveeditor' "$contrib\plugins\interactiveeditor\"
    foreach ($i in 1..6) { New-Item -ItemType Directory -Force "$backupDir\2000-01-0$i-000000" | Out-Null }
    Start-Sleep -Seconds 1
    Invoke-Setup @($data)
    Check (Test-Installed @('interactiveeditor', 'songsync')) 'the installed plugins are updated, and no other is added'
    Check (-not (Test-OldEntry 'songsync') -and -not (Test-OldEntry 'interactiveeditor')) 'the old entries in Installed apps are gone'
    # 3 real backups by now, plus the newest 2 of the 6 old ones.
    Check ((((Get-Backups).Name -like '2000-*') -join ',') -eq '2000-01-05-000000,2000-01-06-000000' -and
           (Get-Backups).Count -eq 5) 'the newest 5 backups are kept'

    Write-Host 'Taking over a plugin that is not wanted any more, and leaving an entry for another folder alone'
    Add-OldInstall 'interactiveeditor' "$contrib\plugins\interactiveeditor\"
    Add-OldInstall 'songsync' 'C:\Somewhere\else\'
    Remove-Item "$contrib\plugins\songsync\unins000.*"
    Invoke-Setup @($data, '/COMPONENTS="songsync"')
    Check (Test-Installed @('songsync')) 'only the chosen plugin is left'
    Check (-not (Test-OldEntry 'interactiveeditor')) 'its old entry is gone'
    Check (Test-OldEntry 'songsync') 'the entry for another folder is kept'
    Start-Process "$contrib\uninstall\unins000.exe" -ArgumentList '/VERYSILENT', '/SUPPRESSMSGBOXES', '/NORESTART' -Wait
    foreach ($i in 1..30) { if (-not (Test-Path "$contrib\uninstall")) { break }; Start-Sleep -Milliseconds 500 }
    Check (-not (Get-ChildItem $contrib -Recurse -File)) 'uninstalling leaves no files behind'
}
finally {
    Remove-Item -Recurse -Force 'HKCU:\Software\OpenLPToolboxInstallerTest' -ErrorAction SilentlyContinue
    foreach ($id in @($appId) + $oldIds.Values) {
        Remove-Item -Recurse -Force -LiteralPath "$uninstallKey\${id}_is1" -ErrorAction SilentlyContinue
    }
    if ($failures -eq 0) { Remove-Item -Recurse -Force $sandbox -ErrorAction SilentlyContinue }
    else { Write-Host "Sandbox kept for inspection: $sandbox" }
}
if ($failures) { Write-Host "$failures check(s) failed" -ForegroundColor Red; exit 1 }
Write-Host 'All installer checks passed' -ForegroundColor Green
