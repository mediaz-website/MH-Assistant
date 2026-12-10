<#
.SYNOPSIS
  Upload latest MH Assistant Windows Setup + Android APK + latest.json to Cloudflare R2
  and deploy the Cloudflare Relay worker (services/cloudflare-relay).
#>
param(
    [string]$Version = "2.07",
    [string]$Notes = "Siya background wake fixes, Bell update notifications, natural voice"
)

$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
$apkPath = Join-Path $root "apps\android\build\app\outputs\flutter-apk\app-release.apk"
$setupPath = Join-Path $root "dist\v$Version\MH-Assistant-Setup.exe"
if (-not (Test-Path $setupPath)) {
    $setupPath = Join-Path $root "release\MH-Assistant-v2.0.0\MH-Assistant-Setup.exe"
}

if (-not (Test-Path $apkPath)) { throw "APK not found: $apkPath" }
if (-not (Test-Path $setupPath)) { throw "Setup EXE not found: $setupPath" }

$meta = @{
    version = $Version
    apk_size = (Get-Item $apkPath).Length
    exe_size = (Get-Item $setupPath).Length
    notes = $Notes
    published_at = (Get-Date).ToUniversalTime().ToString("o")
} | ConvertTo-Json

$metaPath = Join-Path $env:TEMP "mh_latest.json"
$meta | Set-Content -Path $metaPath -Encoding UTF8

Push-Location (Join-Path $root "services\cloudflare-relay")
try {
    Write-Host "Uploading APK, Setup EXE, and latest.json to Cloudflare R2 (mh-assistant-releases)..."
    & npx.cmd wrangler r2 object put "mh-assistant-releases/app-release.apk" --file $apkPath --remote
    & npx.cmd wrangler r2 object put "mh-assistant-releases/MH-Assistant-Setup.exe" --file $setupPath --remote
    & npx.cmd wrangler r2 object put "mh-assistant-releases/latest.json" --file $metaPath --content-type "application/json" --remote
    Write-Host "Deploying mh-relay worker..."
    & npx.cmd wrangler deploy
    Write-Host "Cloudflare release v$Version published!"
} finally {
    Pop-Location
}
