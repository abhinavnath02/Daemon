# Builds dist\Daemon\Daemon.exe
# Usage: powershell -ExecutionPolicy Bypass -File build.ps1
$ErrorActionPreference = 'Stop'
Set-Location $PSScriptRoot
python -m pip install -r requirements.txt pyinstaller pillow
python tools\make_icon.py
python -m PyInstaller --noconfirm --clean --windowed --onedir `
  --name Daemon `
  --icon assets\icon.ico `
  --add-data "launcher\ui;launcher\ui" `
  --collect-all webview `
  Daemon.pyw
Write-Host "Built: dist\Daemon\Daemon.exe"
