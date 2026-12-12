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

$last = git describe --tags --abbrev=0 2>$null
$range = if ($last) { "$last..HEAD" } else { "HEAD" }
$notes = (git log $range --pretty=format:"- %s") -join "`n"
$changelogFile = Join-Path $PSScriptRoot "CHANGELOG.md"
$body = [IO.File]::ReadAllText($changelogFile) -replace '^# Changelog\s*', ''
$entry = "# Changelog`n`n## $Version - $(Get-Date -Format yyyy-MM-dd)`n`n$notes`n`n"
[IO.File]::WriteAllText($changelogFile, $entry + $body, $utf8)

git add -A
git commit -m "Release v$Version"
git tag -a "v$Version" -m "v$Version"
Write-Host "Created v$Version. Publish it with: git push origin HEAD v$Version"
