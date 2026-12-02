# Install the Yifang executable for this skill from GitHub Releases.
# Usage: powershell -ExecutionPolicy Bypass -File scripts\install.ps1 [version]

$ErrorActionPreference = "Stop"

$DefaultVersion = "v0.1.0"
$Repo = "unfallenwill/yifang"
$Version = if ($args.Count -gt 0) { $args[0] } else { $DefaultVersion }
if ($Version -notlike "v*") { $Version = "v$Version" }
$ReleaseBaseUrl = if ($env:YIFANG_RELEASE_BASE_URL) { $env:YIFANG_RELEASE_BASE_URL } else { "https://github.com/$Repo/releases/download" }

$Os = "windows"
if ($env:PROCESSOR_ARCHITECTURE -eq "ARM64") {
    $Arch = "arm64"
} else {
    $Arch = "amd64"
}

$Asset = "yifang_${Os}_${Arch}.zip"
$Url = "$ReleaseBaseUrl/$Version/$Asset"
$ChecksumsUrl = "$ReleaseBaseUrl/$Version/checksums.txt"

$WorkDir = New-Item -ItemType Directory -Path ([System.IO.Path]::Combine([System.IO.Path]::GetTempPath(), [System.Guid]::NewGuid().ToString()))
try {
    Write-Host "Downloading $Url"
    Invoke-WebRequest -Uri $Url -OutFile "$($WorkDir.FullName)\$Asset"
    Invoke-WebRequest -Uri $ChecksumsUrl -OutFile "$($WorkDir.FullName)\checksums.txt"

    $Expected = (Get-Content "$($WorkDir.FullName)\checksums.txt" | Where-Object { $_ -match [regex]::Escape($Asset) }) -split "\s+" | Select-Object -First 1
    if (-not $Expected) {
        throw "checksum for $Asset not found in checksums.txt"
    }

    $Actual = (Get-FileHash -Algorithm SHA256 "$($WorkDir.FullName)\$Asset").Hash.ToLower()
    if ($Expected.ToLower() -ne $Actual) {
        throw "checksum mismatch for $Asset (expected $Expected, got $Actual)"
    }

    New-Item -ItemType Directory -Force -Path "bin" | Out-Null
    Expand-Archive -Path "$($WorkDir.FullName)\$Asset" -DestinationPath $WorkDir.FullName -Force
    Copy-Item "$($WorkDir.FullName)\yifang.exe" "bin\yifang.exe" -Force

    Write-Host "Yifang is ready at $((Get-Location).Path)\bin\yifang.exe"
} finally {
    Remove-Item -Recurse -Force $WorkDir.FullName -ErrorAction SilentlyContinue
}
