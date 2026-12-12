$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot

$python = if (Test-Path ".venv\Scripts\python.exe") { ".venv\Scripts\python.exe" } else { "python" }

& $python -m PyInstaller --noconfirm --clean --onefile --windowed --name DocuLoom `
    --icon assets\icon.ico --paths src --add-data "assets\icon.ico;assets" src\doculoom\__main__.py
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

$hash = (Get-FileHash dist\DocuLoom.exe -Algorithm SHA256).Hash.ToLower()
"$hash  DocuLoom.exe" | Set-Content dist\DocuLoom.exe.sha256 -Encoding ascii
