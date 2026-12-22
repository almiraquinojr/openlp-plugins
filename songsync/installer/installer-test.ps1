<#
.SYNOPSIS
    Builds a test copy of the SongSync installer and checks install, backup, upgrade and uninstall in a sandbox.

.DESCRIPTION
    Everything happens in a temporary folder: the plugin folder (/DIR), OpenLP's data folder (/DATADIR), the
    backups (/BACKUPDIR) and the registry key the data path is read from (/OPENLPREGKEY, under
    HKCU\Software\SongSyncInstallerTest). The test build has its own AppId, so it never touches a real install of
    SongSync, OpenLP's data or OpenLP's settings. OpenLP must not be running.

.EXAMPLE
    pwsh installer\installer-test.ps1
#>
[CmdletBinding()]
param(
    [string]$Iscc
)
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

$sandbox = Join-Path ([IO.Path]::GetTempPath()) "songsync-installer-test-$([guid]::NewGuid().ToString('N').Substring(0, 8))"
$pluginDir = Join-Path $sandbox 'plugins\songsync'
$dataDir = Join-Path $sandbox 'data'
$movedDataDir = Join-Path $sandbox 'Música da igreja\OpenLP'   # non-ASCII and a space: escaped in OpenLP's JSON
$backupDir = Join-Path $sandbox 'backups'
$regKey = 'Software\SongSyncInstallerTest\advanced'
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

function Invoke-Setup([string[]]$Arguments) {
    $log = Join-Path $sandbox "setup-$([guid]::NewGuid().ToString('N').Substring(0, 6)).log"
    $all = @('/VERYSILENT', '/SUPPRESSMSGBOXES', '/NORESTART', "/LOG=`"$log`"", "/DIR=`"$pluginDir`"",
             "/BACKUPDIR=`"$backupDir`"", "/OPENLPREGKEY=`"$regKey`"") + $Arguments
    $process = Start-Process -FilePath $setup -ArgumentList $all -Wait -PassThru
    if ($process.ExitCode -ne 0) {
        Get-Content $log -ErrorAction SilentlyContinue | Select-Object -Last 30 | Write-Host
        throw "Setup exited with code $($process.ExitCode)"
    }
}

function Get-Backups { @(Get-ChildItem $backupDir -Directory -ErrorAction SilentlyContinue | Sort-Object Name) }

try {
    if (Get-Process OpenLP -ErrorAction SilentlyContinue) { throw 'Close OpenLP before running the installer test.' }
    New-Item -ItemType Directory -Force $sandbox | Out-Null

    Write-Host "Building a test installer in $sandbox"
    & $Iscc /Q "/O$sandbox" '/FSongSync-Setup-test' '/DAppId={{0F6C3E8A-2B5D-4C71-9E0A-7D4B1A2C3E5F}' `
        (Join-Path $repo 'installer\songsync.iss')
    if ($LASTEXITCODE -ne 0) { throw "ISCC failed with exit code $LASTEXITCODE" }
    $setup = Join-Path $sandbox 'SongSync-Setup-test.exe'

    Write-Host 'First install, no OpenLP data yet'
    Invoke-Setup @("/DATADIR=`"$dataDir`"")
    Check (Test-Path "$pluginDir\songsyncplugin.py") 'songsyncplugin.py installed'
    Check (Test-Path "$pluginDir\lib\sync.py") 'lib\sync.py installed'
    Check (-not (Get-ChildItem $pluginDir -Recurse -Filter '__pycache__')) 'no __pycache__ copied'
    Check ((Get-Backups).Count -eq 0) 'nothing to back up, no backup made'

    Write-Host 'Upgrade with databases in the data folder'
    New-FakeData $dataDir 'v1'
    Set-Content "$pluginDir\lib\dropped_module.py" '# removed in a later version'
    New-Item -ItemType Directory -Force "$pluginDir\__pycache__" | Out-Null
    Invoke-Setup @("/DATADIR=`"$dataDir`"")
    $backups = Get-Backups
    Check ($backups.Count -eq 1) 'one backup made'
    if ($backups.Count -ge 1) {
        $b = $backups[-1].FullName
        Check ((Get-Content "$b\songsync\songsync.sqlite" -Raw) -eq 'songsync db v1') 'songsync.sqlite backed up'
        Check ((Get-Content "$b\songs\songs.sqlite" -Raw) -eq 'songs db v1') 'songs.sqlite backed up'
        Check (-not (Test-Path "$b\songs\not-a-database.txt")) 'other files in songs\ not copied'
        Check (Test-Path "$b\README.txt") 'backup README.txt written'
    }
    Check (-not (Test-Path "$pluginDir\lib\dropped_module.py")) 'stale plugin file removed'
    Check (-not (Test-Path "$pluginDir\__pycache__")) 'stale __pycache__ removed'
    Check ((Get-Content "$dataDir\songsync\songsync.sqlite" -Raw) -eq 'songsync db v1') 'data folder untouched'

    Write-Host 'Upgrade with the data folder moved (read from the registry, as OpenLP saves it)'
    New-FakeData $movedDataDir 'moved'
    $parts = @(([IO.Path]::GetPathRoot($movedDataDir))) +
             ($movedDataDir.Substring([IO.Path]::GetPathRoot($movedDataDir).Length) -split '\\')
    $json = ConvertTo-Json -Compress -InputObject ([ordered]@{
        parts = $parts; json_meta = [ordered]@{ class = 'Path'; version = 1 } }) -EscapeHandling EscapeNonAscii
    New-Item -Force "HKCU:\$regKey" | Out-Null
    Set-ItemProperty "HKCU:\$regKey" -Name 'data path' -Value $json
    Start-Sleep -Seconds 1   # backup folders are named to the second
    Invoke-Setup @()
    $latest = (Get-Backups)[-1].FullName
    Check ((Get-Content "$latest\songsync\songsync.sqlite" -Raw) -eq 'songsync db moved') `
        "backup taken from the moved data folder ($json)"

    Write-Host 'Old backups pruned to the newest 5'
    foreach ($i in 1..6) { New-Item -ItemType Directory -Force "$backupDir\2000-01-0$i-000000" | Out-Null }
    Start-Sleep -Seconds 1
    Invoke-Setup @("/DATADIR=`"$dataDir`"")
    $names = (Get-Backups).Name
    Check ($names.Count -eq 5) "5 backups kept (found $($names.Count))"
    # 3 real backups by now (the first install had nothing to back up), plus the newest 2 of the 6 old ones.
    Check ((($names -like '2000-*') -join ',') -eq '2000-01-05-000000,2000-01-06-000000') 'the oldest backups were the ones removed'

    Write-Host 'Uninstall'
    New-Item -ItemType Directory -Force "$pluginDir\__pycache__", "$pluginDir\lib\__pycache__" | Out-Null
    Set-Content "$pluginDir\__pycache__\x.pyc" 'bytecode'
    $uninstaller = Get-ChildItem $pluginDir -Filter 'unins*.exe' | Select-Object -First 1
    Check ($null -ne $uninstaller) 'uninstaller in the plugin folder'
    if ($uninstaller) {
        $process = Start-Process $uninstaller.FullName -ArgumentList '/VERYSILENT', '/SUPPRESSMSGBOXES', '/NORESTART' `
            -Wait -PassThru
        # The uninstaller hands over to a copy of itself in %TEMP%; wait for that to finish too.
        foreach ($i in 1..30) { if (-not (Test-Path $pluginDir)) { break }; Start-Sleep -Milliseconds 500 }
        Check ($process.ExitCode -eq 0) 'uninstaller succeeded'
    }
    Check (-not (Test-Path $pluginDir)) 'plugin folder removed'
    Check (Test-Path "$dataDir\songsync\songsync.sqlite") 'songsync.sqlite kept'
    Check (Test-Path "$dataDir\songs\songs.sqlite") 'songs.sqlite kept'
    Check ((Get-Backups).Count -eq 5) 'backups kept'
}
finally {
    Remove-Item -Recurse -Force 'HKCU:\Software\SongSyncInstallerTest' -ErrorAction SilentlyContinue
    if ($failures -eq 0) { Remove-Item -Recurse -Force $sandbox -ErrorAction SilentlyContinue }
    else { Write-Host "Sandbox kept for inspection: $sandbox" }
}

if ($failures) { Write-Host "$failures check(s) failed" -ForegroundColor Red; exit 1 }
Write-Host 'All installer checks passed' -ForegroundColor Green
