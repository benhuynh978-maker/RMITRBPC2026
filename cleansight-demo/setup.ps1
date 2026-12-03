# Cai dat mot lan: tao .venv, cai thu vien, tao cau_hinh.env (khoa thiet bi ngau nhien).
# Chay trong PowerShell tai thu muc cleansight-demo:   powershell -ExecutionPolicy Bypass -File setup.ps1
$ErrorActionPreference = "Stop"
Set-Location -LiteralPath $PSScriptRoot

$py = $null
foreach ($c in @("py", "python")) { if (Get-Command $c -ErrorAction SilentlyContinue) { $py = $c; break } }
if (-not $py) { Write-Host "LOI: chua cai Python 3.10-3.13 (https://www.python.org/downloads/), nho tick 'Add to PATH'." -ForegroundColor Red; exit 1 }

if (-not (Test-Path ".venv\Scripts\python.exe")) {
    Write-Host "Tao moi truong .venv ..." -ForegroundColor Cyan
    if ($py -eq "py") { & py -3 -m venv .venv } else { & python -m venv .venv }
}
$vpy = Join-Path $PSScriptRoot ".venv\Scripts\python.exe"
Write-Host "Cai thu vien (lan dau mat vai phut, can Internet) ..." -ForegroundColor Cyan
& $vpy -m pip install --upgrade pip
& $vpy -m pip install -r requirements.txt
if ($LASTEXITCODE -ne 0) { Write-Host "LOI: cai thu vien khong thanh cong." -ForegroundColor Red; exit 1 }

if (-not (Test-Path "cau_hinh.env")) {
    $key = -join ((1..32) | ForEach-Object { "{0:x}" -f (Get-Random -Maximum 16) })
    (Get-Content "cau_hinh.env.example" -Encoding UTF8) -replace '^CLEANSIGHT_DEVICE_KEY=$', "CLEANSIGHT_DEVICE_KEY=$key" | Set-Content "cau_hinh.env" -Encoding UTF8
    Write-Host "Da tao cau_hinh.env (khoa thiet bi ngau nhien). Hay mo file nay va dien CAMERA_RTSP_URL cua camera." -ForegroundColor Yellow
} else {
    Write-Host "Da co cau_hinh.env, giu nguyen." -ForegroundColor DarkGray
}
Write-Host "Xong. Chay may chu: .\run.ps1   |   Chay cau noi camera (cua so khac): .\run_camera.ps1" -ForegroundColor Green
