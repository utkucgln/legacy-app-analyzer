param([string]$Python, [string]$IndexUrl, [string]$Wheelhouse, [switch]$Build)
$ErrorActionPreference = 'Stop'
Set-Location $PSScriptRoot
$envDir = if ($Build) { '.venv-build' } else { '.venv' }
if (-not (Test-Path "$envDir\Scripts\python.exe")) {
    if ($Python) { & $Python -m venv $envDir } else { & py -3.12 -m venv $envDir }
    if ($LASTEXITCODE) { throw 'Could not create the Python 3.12 x64 environment.' }
}
$source = if ($Wheelhouse) { @('--no-index','--find-links',$Wheelhouse) } elseif ($IndexUrl) { @('--index-url',$IndexUrl) } else { @() }
$package = if ($Build) { '.[build]' } else { '.' }
& "$envDir\Scripts\python.exe" -m pip install @source '..\db-analysis-agent' $package
if ($LASTEXITCODE) { throw 'Log Analyst installation failed.' }
