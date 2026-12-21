# Builds the offline release for the application server: six folder-build executables (no Python on the target), one shared
# GitHub Copilot runtime, IEDriverServer, the decompiler jars, configuration templates and SHA-256 checksums.
#   .\build-release.ps1                      # -> .\release
#   .\build-release.ps1 -Out C:\build\modernisation [-Python C:\Python312\python.exe]
# Needs, on the build machine only: Python 3.12 x64 and HTTPS to PyPI, Maven Central and GitHub.
param([string]$Python, [string]$Out = (Join-Path $PSScriptRoot 'release'))
$ErrorActionPreference = 'Stop'
$common = if ($Python) { @{ Python = $Python } } else { @{} }

& (Join-Path $PSScriptRoot 'code-decompiler\build_exe.ps1') @common
& (Join-Path $PSScriptRoot 'source-code-analysis-agent\build_exe.ps1') @common
& (Join-Path $PSScriptRoot 'ui-analysis-agent\build_exe.ps1') @common -WithEdgeEngine -WithCopilot
& (Join-Path $PSScriptRoot 'db-analysis-agent\build_exe.ps1') @common
& (Join-Path $PSScriptRoot 'log-analysis-agent\build_exe.ps1') @common
& (Join-Path $PSScriptRoot 'support-docs-analysis-agent\build_exe.ps1') @common

if (Test-Path $Out) { Remove-Item $Out -Recurse -Force }
New-Item -ItemType Directory -Force $Out, "$Out\config", "$Out\input", "$Out\work" | Out-Null
$dists = @{
    'legacy-decompiler' = 'code-decompiler'
    'code-analyst' = 'source-code-analysis-agent'
    'ui-analyst' = 'ui-analysis-agent'
    'db-analyst' = 'db-analysis-agent'
    'log-analyst' = 'log-analysis-agent'
    'docs-analyst' = 'support-docs-analysis-agent'
}
foreach ($name in $dists.Keys) {
    $src = Join-Path $PSScriptRoot "$($dists[$name])\dist\$name"
    robocopy $src "$Out\$name" /E /NFL /NDL /NJH /NJS /NP /XD copilot-runtime | Out-Null
    if ($LASTEXITCODE -ge 8) { throw "copy of $src failed" }
}
# One shared runtime for the Code and UI Analysts (each exe also looks one folder up).
$rt = Get-ChildItem (Join-Path $PSScriptRoot 'source-code-analysis-agent\dist\code-analyst\copilot-runtime') -Directory | Select-Object -First 1
robocopy $rt.FullName "$Out\copilot-runtime\$($rt.Name)" /E /NFL /NDL /NJH /NJS /NP | Out-Null
if ($LASTEXITCODE -ge 8) { throw 'copy of the Copilot runtime failed' }
Copy-Item (Join-Path $PSScriptRoot 'release-template\*') $Out -Recurse -Force
Copy-Item (Join-Path $PSScriptRoot 'DISCLAIMER.md') $Out -Force

# Relative names from -Name: substring arithmetic breaks when $Out is relative or uses 8.3 short names (C:\Users\ABCDEF~1\...).
$hashes = Get-ChildItem $Out -Recurse -File -Name | Where-Object { $_ -ne 'SHA256SUMS.txt' } | ForEach-Object {
    "{0}  {1}" -f (Get-FileHash (Join-Path $Out $_) -Algorithm SHA256).Hash.ToLower(), $_
}
$hashes | Set-Content "$Out\SHA256SUMS.txt" -Encoding ascii
$size = (Get-ChildItem $Out -Recurse -File | Measure-Object Length -Sum).Sum / 1MB
"release ready: $Out ($([math]::Round($size)) MB, $($hashes.Count) files). Copy the whole folder to the application server."
