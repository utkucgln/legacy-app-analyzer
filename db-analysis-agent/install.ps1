param([string]$Python, [string]$IndexUrl, [string]$Wheelhouse)
$ErrorActionPreference = 'Stop'
Set-Location $PSScriptRoot
if ($Python) { & $Python -m venv .venv } else { & py -3.12 -m venv .venv }
if ($LASTEXITCODE) { throw 'Could not create virtual environment (Python 3.12 x64 required).' }
$source = if ($Wheelhouse) { @('--no-index','--find-links',$Wheelhouse) } elseif ($IndexUrl) { @('--index-url',$IndexUrl) } else { @() }
& .\.venv\Scripts\python.exe -m pip install @source .
if ($LASTEXITCODE) { throw 'pip install failed' }
'Installed. Next: .\.venv\Scripts\db-analyst.exe check --config ..\release-template\config\db-analysis.json'
