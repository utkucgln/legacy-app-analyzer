param([string]$Python)
$ErrorActionPreference = 'Stop'
Set-Location $PSScriptRoot
& .\install.ps1 -Python $Python -Build
$work = Join-Path $env:TEMP ("build-docs-analyst-" + [guid]::NewGuid())
New-Item -ItemType Directory $work | Out-Null
try {
    & .\.venv-build\Scripts\python.exe -m PyInstaller --noconfirm --clean --onedir --console --name docs-analyst `
        --collect-data docx --distpath dist --workpath "$work\build" --specpath "$work" "$PSScriptRoot\exe_entry.py"
    if ($LASTEXITCODE) { throw 'Docs Analyst build failed.' }
    & .\dist\docs-analyst\docs-analyst.exe --help
    if ($LASTEXITCODE) { throw 'Docs Analyst smoke test failed.' }
} finally {
    Remove-Item -LiteralPath $work -Recurse -Force
}
