param([string]$Python)
$ErrorActionPreference = 'Stop'
Set-Location $PSScriptRoot
& .\install.ps1 -Python $Python -Build
$work = Join-Path $env:TEMP ("build-log-analyst-" + [guid]::NewGuid())
New-Item -ItemType Directory $work | Out-Null
try {
    & .\.venv-build\Scripts\python.exe -m PyInstaller --noconfirm --clean --onedir --console --name log-analyst `
        --distpath dist --workpath "$work\build" --specpath "$work" "$PSScriptRoot\exe_entry.py"
    if ($LASTEXITCODE) { throw 'Log Analyst build failed.' }
    & .\dist\log-analyst\log-analyst.exe run --help
    if ($LASTEXITCODE) { throw 'Log Analyst smoke test failed.' }
} finally {
    Remove-Item -LiteralPath $work -Recurse -Force
}
