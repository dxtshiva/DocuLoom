param([Parameter(Mandatory = $true)][string]$Version)
$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot

if ($Version -notmatch '^\d+\.\d+\.\d+$') { throw "Version must look like 1.2.3" }
if (git status --porcelain) { throw "Commit or stash your changes first" }
if (git tag --list "v$Version") { throw "Tag v$Version already exists" }

$python = if (Test-Path ".venv\Scripts\python.exe") { ".venv\Scripts\python.exe" } else { "python" }
& $python -m pytest -q
if ($LASTEXITCODE -ne 0) { throw "Tests failed" }

$utf8 = New-Object System.Text.UTF8Encoding $false

$initFile = Join-Path $PSScriptRoot "src\doculoom\__init__.py"
$init = [IO.File]::ReadAllText($initFile) -replace '__version__ = ".*"', "__version__ = `"$Version`""
[IO.File]::WriteAllText($initFile, $init, $utf8)

$last = git tag --list "v*" --sort=-v:refname | Select-Object -First 1
$range = if ($last) { "$last..HEAD" } else { "HEAD" }
$notes = (git log $range --pretty=format:"- %s") -join "`n"
$section = "## $Version - $(Get-Date -Format yyyy-MM-dd)`n`n$notes`n`n"
$changelogFile = Join-Path $PSScriptRoot "CHANGELOG.md"
$body = [IO.File]::ReadAllText($changelogFile) -replace '^# Changelog\s*', ''
[IO.File]::WriteAllText($changelogFile, "# Changelog`n`n$section$body", $utf8)

git add -A
git commit -m "Release v$Version"
git tag -a "v$Version" -m "v$Version"

.\build.ps1
if ($LASTEXITCODE -ne 0) { throw "Build failed" }

$archive = Join-Path $PSScriptRoot "releases\v$Version"
New-Item -ItemType Directory -Force (Join-Path $archive "local") | Out-Null
Copy-Item dist\DocuLoom.exe, dist\DocuLoom.exe.sha256 (Join-Path $archive "local")
[IO.File]::WriteAllText((Join-Path $archive "notes.md"), $section, $utf8)

Write-Host "Created v$Version and saved the local build in releases\v$Version\local."
Write-Host "Publish it with: git push origin HEAD v$Version"
Write-Host "After the GitHub build finishes, run: .\fetch-release.ps1 $Version"
