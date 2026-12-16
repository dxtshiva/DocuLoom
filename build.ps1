$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot

$python = if (Test-Path ".venv\Scripts\python.exe") { ".venv\Scripts\python.exe" } else { "python" }

if (-not (Test-Path "vendor\ghostscript\gswin64c.exe")) { .\fetch-ghostscript.ps1 }

& $python -m PyInstaller --noconfirm --clean DocuLoom.spec
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

$hash = (Get-FileHash dist\DocuLoom.exe -Algorithm SHA256).Hash.ToLower()
"$hash  DocuLoom.exe" | Set-Content dist\DocuLoom.exe.sha256 -Encoding ascii
