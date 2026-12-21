<#
.SYNOPSIS
    Builds a test copy of the installer and checks install, upgrade and uninstall in a temporary folder.

.DESCRIPTION
    The test build has its own AppId and installs into a temporary folder (/DIR), so it never touches a real install
    of the plugin or OpenLP's data. OpenLP must not be running.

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

$sandbox = Join-Path ([IO.Path]::GetTempPath()) "interactiveeditor-installer-test-$([guid]::NewGuid().ToString('N').Substring(0, 8))"
$pluginDir = Join-Path $sandbox 'plugins\interactiveeditor'
$failures = 0

function Check([bool]$Condition, [string]$What) {
    if ($Condition) { Write-Host "  ok    $What" -ForegroundColor Green }
    else { Write-Host "  FAIL  $What" -ForegroundColor Red; $script:failures++ }
}

function Invoke-Setup {
    $process = Start-Process -FilePath $setup -Wait -PassThru -ArgumentList '/VERYSILENT', '/SUPPRESSMSGBOXES',
        '/NORESTART', "/LOG=`"$sandbox\setup.log`"", "/DIR=`"$pluginDir`""
    if ($process.ExitCode -ne 0) {
        Get-Content "$sandbox\setup.log" -ErrorAction SilentlyContinue | Select-Object -Last 30 | Write-Host
        throw "Setup exited with code $($process.ExitCode)"
    }
}

function Test-SameFiles {
    $source = Join-Path $repo 'interactiveeditor'
    $expected = Get-ChildItem $source -Recurse -Filter '*.py' | ForEach-Object { $_.FullName.Substring($source.Length) }
    $actual = Get-ChildItem $pluginDir -Recurse -File | Where-Object Name -NotLike 'unins*' |
        ForEach-Object { $_.FullName.Substring($pluginDir.Length) }
    -not (Compare-Object $expected $actual)
}

try {
    if (Get-Process OpenLP -ErrorAction SilentlyContinue) { throw 'Close OpenLP before running the installer test.' }
    New-Item -ItemType Directory -Force $sandbox | Out-Null
    & $Iscc /Q "/O$sandbox" '/FSetup-test' '/DAppId={{7C1B9E52-3D64-4F0A-B7A8-51E2C6D9F083}' `
        (Join-Path $repo 'installer\interactiveeditor.iss')
    if ($LASTEXITCODE -ne 0) { throw "ISCC failed with exit code $LASTEXITCODE" }
    $setup = Join-Path $sandbox 'Setup-test.exe'

    Write-Host 'First install'
    Invoke-Setup
    Check (Test-SameFiles) 'the plugin files, and nothing else, are installed'

    Write-Host 'Upgrade'
    Set-Content "$pluginDir\lib\dropped_module.py" '# removed in a later version'
    New-Item -ItemType Directory -Force "$pluginDir\__pycache__" | Out-Null
    Set-Content "$pluginDir\__pycache__\x.pyc" 'bytecode'
    Invoke-Setup
    Check (Test-SameFiles) 'stale files are removed'

    Write-Host 'Uninstall'
    New-Item -ItemType Directory -Force "$pluginDir\lib\__pycache__" | Out-Null
    Set-Content "$pluginDir\lib\__pycache__\x.pyc" 'bytecode'
    $uninstaller = Get-ChildItem $pluginDir -Filter 'unins*.exe' | Select-Object -First 1
    Start-Process $uninstaller.FullName -ArgumentList '/VERYSILENT', '/SUPPRESSMSGBOXES', '/NORESTART' -Wait
    # The uninstaller hands over to a copy of itself in %TEMP%; wait for that to finish too.
    foreach ($i in 1..30) { if (-not (Test-Path $pluginDir)) { break }; Start-Sleep -Milliseconds 500 }
    Check (-not (Test-Path $pluginDir)) 'the plugin folder is removed'
}
finally {
    if ($failures -eq 0) { Remove-Item -Recurse -Force $sandbox -ErrorAction SilentlyContinue }
    else { Write-Host "Sandbox kept for inspection: $sandbox" }
}
if ($failures) { Write-Host "$failures check(s) failed" -ForegroundColor Red; exit 1 }
Write-Host 'All installer checks passed' -ForegroundColor Green
