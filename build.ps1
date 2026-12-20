$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot

$python = if (Test-Path ".venv\Scripts\python.exe") { ".venv\Scripts\python.exe" } else { "python" }

if (-not (Test-Path "vendor\ghostscript\gswin64c.exe")) { .\fetch-ghostscript.ps1 }
.\fetch-ocr-models.ps1

$expected = @{
    "gswin64c.exe" = "88daecc0b6477cf9695c80d2247854a18d8852032ac78b4c9038b45968c76d5f"
    "gsdll64.dll"  = "5e9c29df83628ed199a8fd9d69baeb89eed8cc793c6d0eababb89b8b2dfd1e52"
}
foreach ($name in $expected.Keys) {
    $actual = (Get-FileHash "vendor\ghostscript\$name" -Algorithm SHA256).Hash.ToLower()
    if ($actual -ne $expected[$name]) { throw "vendor\ghostscript\$name is not the Ghostscript 10.08.1 file this build expects" }
}

& $python -m PyInstaller --noconfirm --clean DocuLoom.spec
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

$hash = (Get-FileHash dist\DocuLoom.exe -Algorithm SHA256).Hash.ToLower()
"$hash  DocuLoom.exe" | Set-Content dist\DocuLoom.exe.sha256 -Encoding ascii
