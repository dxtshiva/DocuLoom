param([Parameter(Mandatory = $true)][string]$Version)
$ErrorActionPreference = "Stop"
$ProgressPreference = "SilentlyContinue"
Set-Location $PSScriptRoot

$repo = "dxtshiva/DocuLoom"
$base = "https://github.com/$repo/releases/download/v$Version"
$target = Join-Path $PSScriptRoot "releases\v$Version\github"
New-Item -ItemType Directory -Force $target | Out-Null

$exe = Join-Path $target "DocuLoom.exe"
$sum = Join-Path $target "DocuLoom.exe.sha256"
Invoke-WebRequest "$base/DocuLoom.exe" -OutFile $exe
Invoke-WebRequest "$base/DocuLoom.exe.sha256" -OutFile $sum

$expected = ((Get-Content $sum -Raw) -split '\s+')[0]
$actual = (Get-FileHash $exe -Algorithm SHA256).Hash.ToLower()
if ($expected -ne $actual) {
    Remove-Item $target -Recurse -Force
    throw "Checksum mismatch for v$Version, the download was discarded"
}
Write-Host "Saved the GitHub build of v$Version in releases\v$Version\github."
