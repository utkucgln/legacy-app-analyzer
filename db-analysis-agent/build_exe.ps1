param([string]$Python)
$ErrorActionPreference = 'Stop'
Set-Location $PSScriptRoot
if (-not (Test-Path .venv-build)) {
    if ($Python) { & $Python -m venv .venv-build } else { & py -3.12 -m venv .venv-build }
    if ($LASTEXITCODE) { throw 'Cannot create build environment (Python 3.12 x64 required).' }
}
$py = Join-Path $PSScriptRoot '.venv-build\Scripts\python.exe'
$src = Join-Path $env:TEMP ("build-db-analyst-" + [guid]::NewGuid())
New-Item -ItemType Directory $src | Out-Null
try {
    Copy-Item pyproject.toml,exe_entry.py,db_analyst $src -Recurse
    & $py -m pip install -q --upgrade "$src[build]"
    if ($LASTEXITCODE) { throw 'pip install failed' }
    & $py -m PyInstaller --noconfirm --clean --onedir --console --name db-analyst `
        --distpath dist --workpath "$src\build" --specpath "$src\build" "$src\exe_entry.py"
    if ($LASTEXITCODE) { throw 'PyInstaller failed' }
    & .\dist\db-analyst\db-analyst.exe --help
    if ($LASTEXITCODE) { throw 'DB Analyst smoke test failed' }
} finally {
    Remove-Item -LiteralPath $src -Recurse -Force
}
