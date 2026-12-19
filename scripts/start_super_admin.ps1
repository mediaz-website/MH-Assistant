# Start MH Assistant Super Admin Control Plane + Next.js Web Panel locally (no cloud needed)
$ErrorActionPreference = "Stop"
$RepoRoot = Split-Path -Parent $PSScriptRoot
$Py = Join-Path $RepoRoot ".venv\Scripts\python.exe"
$DataDir = Join-Path $env:LOCALAPPDATA "MH-Assistant"
New-Item -ItemType Directory -Force -Path $DataDir | Out-Null

$env:MH_CONTROL_PLANE_DB = Join-Path $DataDir "control_plane.db"
if (-not $env:MH_CONTROL_PLANE_SECRET) {
    $SecretFile = Join-Path $DataDir "control_plane_secret.txt"
    if (Test-Path $SecretFile) {
        $env:MH_CONTROL_PLANE_SECRET = (Get-Content $SecretFile -Raw).Trim()
    } else {
        $bytes = New-Object byte[] 32
        [System.Security.Cryptography.RandomNumberGenerator]::Create().GetBytes($bytes)
        $gen = [Convert]::ToBase64String($bytes)
        Set-Content -Path $SecretFile -Value $gen -NoNewline
        $env:MH_CONTROL_PLANE_SECRET = $gen
    }
}

Write-Host "Starting Control Plane API on http://127.0.0.1:8800 (DB: $env:MH_CONTROL_PLANE_DB)..." -ForegroundColor Cyan
Start-Process -FilePath $Py -ArgumentList "-m uvicorn app:create_control_plane_app --factory --host 127.0.0.1 --port 8800" -WorkingDirectory (Join-Path $RepoRoot "services\control-plane")

$AdminDir = Join-Path $RepoRoot "apps\super-admin"
$EnvLocal = Join-Path $AdminDir ".env.local"
if (-not (Test-Path $EnvLocal)) {
    Set-Content -Path $EnvLocal -Value "NEXT_PUBLIC_CONTROL_PLANE_URL=http://127.0.0.1:8800"
}
if (-not (Test-Path (Join-Path $AdminDir "node_modules"))) {
    Write-Host "Installing apps/super-admin dependencies (first run)..." -ForegroundColor Yellow
    Push-Location $AdminDir
    npm install
    Pop-Location
}
Write-Host "Starting Super Admin Web Panel on http://localhost:3000 ..." -ForegroundColor Green
Start-Process -FilePath "powershell.exe" -ArgumentList "-NoExit", "-Command", "Set-Location '$AdminDir'; npm run dev"
