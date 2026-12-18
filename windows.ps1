[CmdletBinding()]
param(
    [ValidateSet('Build','Run','Test')][string]$Action='Build',
    [switch]$Sign,
    [string]$CertificateThumbprint,
    [string]$TimestampUrl='http://time.certum.pl'
)
$ErrorActionPreference='Stop'
Set-Location $PSScriptRoot
if (-not $Sign -and ($PSBoundParameters.ContainsKey('CertificateThumbprint') -or $PSBoundParameters.ContainsKey('TimestampUrl'))) {
    throw 'Certificate options require -Sign.'
}
if ($Sign) {
    if ($Action -ne 'Build') { throw '-Sign requires -Action Build.' }
    $thumb = ($CertificateThumbprint -replace '[\s\u200E\u200F]', '').ToUpperInvariant()
    if ($thumb -notmatch '^[0-9A-F]{40}$') { throw 'Specify a 40-digit certificate thumbprint.' }
    if ($TimestampUrl -notmatch '^https?://[^\s"]+$') { throw 'Specify a timestamp URL.' }
    $cert = Get-Item -LiteralPath "Cert:\CurrentUser\My\$thumb" -ErrorAction Stop
    if (-not $cert.HasPrivateKey -or $cert.NotBefore -gt (Get-Date) -or $cert.NotAfter -lt (Get-Date)) {
        throw 'Check the signing certificate validity and connect the signing token.'
    }
    $sdk = Join-Path ${env:ProgramFiles(x86)} 'Windows Kits\10\bin'
    $tool = Get-ChildItem -Path "$sdk\*\x64\signtool.exe" -File -ErrorAction SilentlyContinue |
        Sort-Object -Property { $_.LastWriteTimeUtc } -Descending | Select-Object -First 1 -ExpandProperty FullName
    if (-not $tool) {
        $tool = Get-Command signtool.exe -CommandType Application -ErrorAction SilentlyContinue |
            Select-Object -First 1 -ExpandProperty Source
    }
    if (-not $tool) { throw 'Install Windows SDK Signing Tools or add signtool.exe to PATH.' }
    Write-Host "Requested signing certificate: $($cert.Subject)"
}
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
if ($Sign) {
    Write-Host 'Signing the tested EXE before packaging...'
    Checked $tool @('sign','/v','/s','My','/sha1',$thumb,'/fd','SHA256','/tr',$TimestampUrl,'/td','SHA256',$NeeExe)
    Checked $tool @('verify','/pa','/v','/tw',$NeeExe)
    $signature = Get-AuthenticodeSignature -LiteralPath $NeeExe
    if ($signature.Status -ne 'Valid' -or $signature.SignerCertificate.Thumbprint -ne $thumb -or -not $signature.TimeStamperCertificate) {
        throw 'Signature, certificate or timestamp verification failed. Packaging stopped.'
    }
    Write-Host "Verified signature and timestamp: $thumb"
}
$env:PYTHONPATH=(Join-Path $PSScriptRoot 'src')+';'+(Join-Path $PSScriptRoot 'vendor')
$NeeVersion=Checked $NeePython @('scripts\check_environment.py','version')
$NeeUpdateZip=Join-Path $PSScriptRoot "dist\NeeLightChainClient_${NeeVersion}_UPDATE.zip"
$NeeUpdateArgs=@('-m','nee_client.updater',$NeeExe,$NeeUpdateZip)
if (Test-Path -PathType Container 'patch') { $NeeUpdateArgs += (Join-Path $PSScriptRoot 'patch') }
Checked $NeePython $NeeUpdateArgs
Write-Host "Built: $NeeExe"
Write-Host "Update ZIP: $NeeUpdateZip"
Write-Host 'Keys/settings stay under your user profile; public history uses dat beside the exe. Core 1.0.0 (API 0.8.0); see README_JA.md.'
