param([ValidateSet('Build','Run','Test')][string]$Action='Build')
$ErrorActionPreference='Stop'
Set-Location $PSScriptRoot
function Checked {
    param([string]$Program,[string[]]$Arguments)
    & $Program @Arguments
    if ($LASTEXITCODE -ne 0) { throw "Command failed: $Program" }
}
if (-not (Test-Path '.venv\Scripts\python.exe')) {
    if (Get-Command py -ErrorAction SilentlyContinue) { Checked 'py' @('-3.12','-m','venv','.venv') }
    else { Checked 'python' @('-m','venv','.venv') }
}
$NeePython=Join-Path $PSScriptRoot '.venv\Scripts\python.exe'
Checked $NeePython @('scripts\check_environment.py','python')
Checked $NeePython @('-m','pip','install','-r','requirements-build.txt')
Checked $NeePython @('scripts\check_game_boundary.py')
Write-Host 'Checking native Qt Widgets...'
Checked $NeePython @('scripts\check_environment.py','qt')
if ($Action -eq 'Run') { Checked $NeePython @('app.py');exit 0 }
Checked $NeePython @('scripts\run_tests.py')
if ($Action -eq 'Test') { exit 0 }
if (-not (Test-Path 'assets\client.ico')) { throw 'Missing multi-resolution client icon: assets\client.ico' }
Checked $NeePython @('-m','PyInstaller','--noconfirm','--clean','--onefile','--windowed','--name','nee_light_cc','--icon','assets\client.ico','--add-data','assets:assets','--paths','src','--paths','vendor','--collect-submodules','nee_client','--hidden-import','PySide6.QtMultimedia','--hidden-import','numpy','--hidden-import','numpy.fft','--hidden-import','wave','--hidden-import','ctypes','--hidden-import','array','--collect-submodules','eth_account','--collect-submodules','spl','--collect-submodules','solders','--collect-data','eth_account','--collect-data','mnemonic','--copy-metadata','segno','--exclude-module','nee_core.kuma_sim','--exclude-module','nee_core.action_replay','--exclude-module','PySide6.QtWebEngineCore','--exclude-module','PySide6.QtWebEngineWidgets','--exclude-module','PySide6.QtWebEngineQuick','--exclude-module','PySide6.QtWebChannel','app.py')
Checked $NeePython @('scripts\check_game_boundary.py','build\nee_light_cc\Analysis-00.toc')
$NeeExe=Join-Path $PSScriptRoot 'dist\nee_light_cc.exe'
if (-not (Test-Path $NeeExe)) { throw 'The executable was not generated.' }
$NeeCheckLog=Join-Path $PSScriptRoot 'dist\self-check.log'
$NeePreviousCheckLog=$env:NEE_CLIENT_SELF_CHECK_LOG
try {
    Set-Content -LiteralPath $NeeCheckLog -Value 'Starting Client self-check.' -Encoding UTF8
    $env:NEE_CLIENT_SELF_CHECK_LOG=$NeeCheckLog
    $NeeCheck=Start-Process -FilePath $NeeExe -ArgumentList '--self-check' -Wait -PassThru
} finally {
    $env:NEE_CLIENT_SELF_CHECK_LOG=$NeePreviousCheckLog
}
if ($NeeCheck.ExitCode -ne 0) {
    Get-Content -LiteralPath $NeeCheckLog -Encoding UTF8 | Write-Host
    throw "Client executable self-check failed (exit $($NeeCheck.ExitCode)). Log: $NeeCheckLog"
}
Checked $NeePython @('tests\check_frozen_restart.py',$NeeExe)
$env:PYTHONPATH=(Join-Path $PSScriptRoot 'src')+';'+(Join-Path $PSScriptRoot 'vendor')
$NeeVersion=Checked $NeePython @('scripts\check_environment.py','version')
$NeeUpdateZip=Join-Path $PSScriptRoot "dist\NeeLightChainClient_${NeeVersion}_UPDATE.zip"
$NeeUpdateArgs=@('-m','nee_client.updater',$NeeExe,$NeeUpdateZip)
if (Test-Path -PathType Container 'patch') { $NeeUpdateArgs += (Join-Path $PSScriptRoot 'patch') }
Checked $NeePython $NeeUpdateArgs
Write-Host "Built: $NeeExe"
Write-Host "Update ZIP: $NeeUpdateZip"
Write-Host 'Keys/settings stay under your user profile; public history uses dat beside the exe. Core 1.0.0 (API 0.8.0); see README_JA.md.'
