# Chay cau noi camera IMOU -> may chu (cua so PowerShell thu hai, sau khi run.ps1 da chay).
# powershell -ExecutionPolicy Bypass -File run_camera.ps1            gui anh moi 30 giay (Ctrl+C de dung)
# powershell -ExecutionPolicy Bypass -File run_camera.ps1 --once     gui 1 anh roi thoat (thu ket noi)
Set-Location -LiteralPath $PSScriptRoot
$vpy = Join-Path $PSScriptRoot ".venv\Scripts\python.exe"
if (-not (Test-Path $vpy)) { Write-Host "LOI: chua cai dat. Chay setup.ps1 truoc." -ForegroundColor Red; exit 1 }
$env:PYTHONUTF8 = "1"
& $vpy -B (Join-Path $PSScriptRoot "camera_bridge\gui_anh_camera.py") @args
