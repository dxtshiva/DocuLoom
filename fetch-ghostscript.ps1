$ErrorActionPreference = "Stop"
$ProgressPreference = "SilentlyContinue"
Set-Location $PSScriptRoot

$version = "10.08.1"
$installer = "gs10081w64.exe"
$sha512 = "495f06bd98760fc35eb37fc95c1e5934780bed8934cc0180cac58e66464aa09c92b020ff3d3e622a3ac5db792284444967a59b263c54d5fd364f221295e8852f"
$url = "https://github.com/ArtifexSoftware/ghostpdl-downloads/releases/download/gs10081/$installer"
$installed = "C:\Program Files\gs\gs$version"
$target = Join-Path $PSScriptRoot "vendor\ghostscript"
$download = ""

if (-not (Test-Path "$installed\bin\gswin64c.exe")) {
    $download = Join-Path ([IO.Path]::GetTempPath()) ([IO.Path]::GetRandomFileName())
    New-Item -ItemType Directory $download | Out-Null
    $file = Join-Path $download $installer
    Invoke-WebRequest $url -OutFile $file
    if ((Get-FileHash $file -Algorithm SHA512).Hash.ToLower() -ne $sha512) { throw "Checksum mismatch for $installer" }
    if (Get-Command 7z -ErrorAction SilentlyContinue) {
        $installed = Join-Path $download "files"
        7z x $file "-o$installed" -y | Out-Null
        if ($LASTEXITCODE -ne 0) { throw "Could not unpack $installer" }
    } else {
        Start-Process $file -ArgumentList "/S" -Verb RunAs -Wait
    }
}

New-Item -ItemType Directory -Force $target | Out-Null
Copy-Item "$installed\bin\gswin64c.exe", "$installed\bin\gsdll64.dll", "$installed\doc\COPYING" $target -Force
if ($download) { Remove-Item $download -Recurse -Force }
Write-Host "Ghostscript $version is ready in vendor\ghostscript."
