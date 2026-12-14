<#
Prepares Internet Explorer 11 for the AI UI Analyst (browser.engine = "ie11"), for example on Windows Server 2012 R2.
Compatible with Windows PowerShell 4.0. Compatibility View settings are NOT changed: the analyst sees pages as the users do.

  # once per machine, as administrator: IEDriver registry key, IE Enhanced Security Configuration off
  .\ie11-setup.ps1 -Machine
  # as the Windows account that runs the analyst (no administrator rights needed):
  .\ie11-setup.ps1                                   # Protected Mode off in all zones, Enhanced Protected Mode off, zoom 100%
  .\ie11-setup.ps1 -ProtectedMode On                 # or Protected Mode on in all zones
  .\ie11-setup.ps1 -IntranetSite app-uat.corp.local  # also put the application host in the Local intranet zone
  .\ie11-setup.ps1 -WhatIf                           # show what would change

Group Policy settings for the same items take precedence; ui-analyst check reports the effective values.
#>
[CmdletBinding(SupportsShouldProcess = $true)]
param(
    [switch]$Machine,
    [ValidateSet('Off', 'On')][string]$ProtectedMode = 'Off',
    [string[]]$IntranetSite = @()
)
$ErrorActionPreference = 'Stop'

function Set-Dword([string]$Path, [string]$Name, [int]$Value) {
    if ($PSCmdlet.ShouldProcess("$Path\$Name", "set DWORD $Value")) {
        if (-not (Test-Path $Path)) { New-Item -Path $Path -Force | Out-Null }
        New-ItemProperty -Path $Path -Name $Name -Value $Value -PropertyType DWord -Force | Out-Null
        "set $Path\$Name = $Value"
    }
}

if ($Machine) {
    $principal = New-Object Security.Principal.WindowsPrincipal([Security.Principal.WindowsIdentity]::GetCurrent())
    if (-not $principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) { throw '-Machine needs an elevated (administrator) PowerShell' }
    # IEDriverServer keeps its connection to IE 11 only with this key (32-bit driver: Wow6432Node; 64-bit driver: native key)
    Set-Dword 'HKLM:\SOFTWARE\Wow6432Node\Microsoft\Internet Explorer\Main\FeatureControl\FEATURE_BFCACHE' 'iexplore.exe' 0
    Set-Dword 'HKLM:\SOFTWARE\Microsoft\Internet Explorer\Main\FeatureControl\FEATURE_BFCACHE' 'iexplore.exe' 0
    # IE Enhanced Security Configuration off for administrators and users (Server Manager > Local Server shows the same switch)
    Set-Dword 'HKLM:\SOFTWARE\Microsoft\Active Setup\Installed Components\{A509B1A7-37EF-4b3f-8CFC-4F3A74704073}' 'IsInstalled' 0
    Set-Dword 'HKLM:\SOFTWARE\Microsoft\Active Setup\Installed Components\{A509B1A8-37EF-4b3f-8CFC-4F3A74704073}' 'IsInstalled' 0
    # no "Set up Internet Explorer 11" first-run dialog for accounts that never opened IE (it blocks the automated browser)
    Set-Dword 'HKLM:\SOFTWARE\Policies\Microsoft\Internet Explorer\Main' 'DisableFirstRunCustomize' 1
    'Machine settings done. Users signed in now must sign out and in again for the IE ESC change.'
    return
}

$zones = 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Internet Settings\Zones'
$pm = if ($ProtectedMode -eq 'On') { 0 } else { 3 }
foreach ($zone in 1, 2, 3, 4) { Set-Dword "$zones\$zone" '2500' $pm }   # 1 intranet, 2 trusted, 3 internet, 4 restricted
if ($PSCmdlet.ShouldProcess('Enhanced Protected Mode', 'turn off')) {
    $main = 'HKCU:\Software\Microsoft\Internet Explorer\Main'
    if (-not (Test-Path $main)) { New-Item -Path $main -Force | Out-Null }
    Remove-ItemProperty -Path $main -Name 'Isolation' -ErrorAction SilentlyContinue
    'Enhanced Protected Mode off'
}
Set-Dword 'HKCU:\Software\Microsoft\Internet Explorer\Zoom' 'ZoomFactor' 100000
foreach ($site in $IntranetSite) {
    $key = "HKCU:\Software\Microsoft\Windows\CurrentVersion\Internet Settings\ZoneMap\Domains\$site"
    Set-Dword $key 'http' 1
    Set-Dword $key 'https' 1
}
'User settings done. Close all Internet Explorer windows, then run: ui-analyst.exe check --config <config>.json'
