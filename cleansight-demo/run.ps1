# Chay may chu trinh dien CleanSight tren laptop (chi nghe 127.0.0.1) va mo trinh duyet.
# powershell -ExecutionPolicy Bypass -File run.ps1      (Ctrl+C de dung)
Set-Location -LiteralPath $PSScriptRoot
$vpy = Join-Path $PSScriptRoot ".venv\Scripts\python.exe"
if (-not (Test-Path $vpy)) { Write-Host "LOI: chua cai dat. Chay setup.ps1 truoc." -ForegroundColor Red; exit 1 }
if (-not (Test-Path "cau_hinh.env")) { Write-Host "LOI: thieu cau_hinh.env. Chay setup.ps1 truoc." -ForegroundColor Red; exit 1 }

# Nap cau_hinh.env vao bien moi truong (khong in gia tri ra man hinh)
foreach ($dong in (Get-Content -LiteralPath "cau_hinh.env" -Encoding UTF8)) {
    if ($dong -match '^\s*#') { continue }
    if ($dong -match '^\s*([A-Za-z_][A-Za-z0-9_]*)\s*=(.*)$') { Set-Item -Path ("Env:" + $Matches[1]) -Value $Matches[2].Trim().Trim('"') }
}
$port = if ($env:CLEANSIGHT_PORT) { $env:CLEANSIGHT_PORT } else { "8150" }
$env:PYTHONUTF8 = "1"
$env:YOLO_AUTOINSTALL = "False"
$url = "http://127.0.0.1:$port/"
Write-Host "May chu CleanSight: $url  (model AI nap trong khoang 10-30 giay dau)" -ForegroundColor Cyan
Start-Job -ScriptBlock { param($u) Start-Sleep -Seconds 4; Start-Process $u } -ArgumentList $url | Out-Null
Set-Location -LiteralPath (Join-Path $PSScriptRoot "server")
& $vpy -B -m uvicorn app:app --host 127.0.0.1 --port $port --no-access-log
