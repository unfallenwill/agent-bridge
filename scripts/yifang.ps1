# Universal Yifang launcher for Windows.

$ErrorActionPreference = "Stop"

$ScriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$Version = if ($env:YIFANG_VERSION) { $env:YIFANG_VERSION } else { "v0.1.0" }
if ($Version -notlike "v*") { $Version = "v$Version" }

$CacheRoot = if ($env:YIFANG_CACHE_DIR) {
    $env:YIFANG_CACHE_DIR
} else {
    Join-Path $env:LOCALAPPDATA "Yifang"
}
$Bin = Join-Path $CacheRoot "bin\yifang.exe"
$Marker = Join-Path $CacheRoot ".version"

if (-not (Test-Path $Bin) -or -not (Test-Path $Marker) -or (Get-Content $Marker -Raw).Trim() -ne $Version) {
    New-Item -ItemType Directory -Force -Path $CacheRoot | Out-Null
    Push-Location $CacheRoot
    try {
        & (Join-Path $ScriptDir "install.ps1") $Version
    } finally {
        Pop-Location
    }
    Set-Content -Path $Marker -Value $Version
}

& $Bin @args
exit $LASTEXITCODE
