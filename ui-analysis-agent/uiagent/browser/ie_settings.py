"""Windows / Internet Explorer settings preflight for the 'ie11' (standalone IE 11) and 'ie' (Edge IE mode) engines.

Read-only: every setting is reported with the fix; nothing is changed. Compatibility View is reported, not altered, so the
analyst sees pages in the same document mode as the users of the application.
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

ZONES = {1: "Local intranet", 2: "Trusted sites", 3: "Internet", 4: "Restricted sites"}
DEFAULT_PROTECTED = {1: 3, 2: 3, 3: 0, 4: 0}  # value 2500: 0 = Protected Mode on, 3 = off
INET = r"Software\Microsoft\Windows\CurrentVersion\Internet Settings\Zones"
INET_POLICY = r"Software\Policies\Microsoft\Windows\CurrentVersion\Internet Settings\Zones"
ESC_ADMINS = r"SOFTWARE\Microsoft\Active Setup\Installed Components\{A509B1A7-37EF-4b3f-8CFC-4F3A74704073}"
ESC_USERS = r"SOFTWARE\Microsoft\Active Setup\Installed Components\{A509B1A8-37EF-4b3f-8CFC-4F3A74704073}"
BFCACHE = r"SOFTWARE\{}Microsoft\Internet Explorer\Main\FeatureControl\FEATURE_BFCACHE"


def _reg(hive, path: str, name: str):
    import winreg

    for view in (winreg.KEY_WOW64_64KEY, 0):
        try:
            with winreg.OpenKey(hive, path, 0, winreg.KEY_READ | view) as key:
                return winreg.QueryValueEx(key, name)[0]
        except OSError:
            continue
    return None


def _first(*candidates):
    return next((c for c in candidates if c is not None), None)


def windows_major() -> int:
    return sys.getwindowsversion().major if os.name == "nt" else 0


def _is_admin() -> bool:
    try:
        import ctypes

        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:  # noqa: BLE001
        return False


def protected_mode() -> dict[int, bool]:
    import winreg

    out = {}
    for zone in ZONES:
        value = _first(_reg(winreg.HKEY_LOCAL_MACHINE, rf"{INET_POLICY}\{zone}", "2500"),
                       _reg(winreg.HKEY_CURRENT_USER, rf"{INET_POLICY}\{zone}", "2500"),
                       _reg(winreg.HKEY_CURRENT_USER, rf"{INET}\{zone}", "2500"),
                       _reg(winreg.HKEY_LOCAL_MACHINE, rf"{INET}\{zone}", "2500"),
                       DEFAULT_PROTECTED[zone])
        out[zone] = int(value) == 0
    return out


def preflight(browser_cfg: dict, engine: str) -> list[tuple[str, str]]:
    """Returns (status, text) lines; status is 'ok', 'WARN' or 'FAIL'."""
    if os.name != "nt":
        return [("FAIL", f"engine '{engine}' needs Windows")]
    import winreg

    HKLM, HKCU = winreg.HKEY_LOCAL_MACHINE, winreg.HKEY_CURRENT_USER
    lines: list[tuple[str, str]] = []
    win = sys.getwindowsversion()
    ie_ver = _reg(HKLM, r"SOFTWARE\Microsoft\Internet Explorer", "svcVersion") or _reg(HKLM, r"SOFTWARE\Microsoft\Internet Explorer", "Version")
    ie_upd = _reg(HKLM, r"SOFTWARE\Microsoft\Internet Explorer", "svcUpdateVersion")
    if engine == "ie11":
        if not ie_ver:
            lines.append(("FAIL", "Internet Explorer is not installed (engine 'ie11' drives the IE 11 desktop browser)"))
        elif win.major >= 10 and getattr(win, "product_type", 1) == 1:
            # Retired on Windows 10/11 client editions only; Windows Server 2016-2022 still ship the IE 11 desktop app.
            lines.append(("WARN", f"Windows {win.major}.{win.minor} build {win.build}: the IE 11 desktop app is retired on Windows 10/11 "
                                  "and opens Edge instead; use engine 'ie' (Edge in IE mode) on this machine"))
        else:
            lines.append(("ok", f"Internet Explorer {ie_ver}" + (f" (update version {ie_upd})" if ie_upd else "")
                                + f" on Windows {win.major}.{win.minor} build {win.build}"))
    else:
        edge = Path(browser_cfg.get("edge_path") or "")
        lines.append(("ok", f"Microsoft Edge at {edge}") if edge.is_file() else
                     ("FAIL", f"Microsoft Edge not found at browser.edge_path ({edge})"))
        level = _reg(HKLM, r"SOFTWARE\Policies\Microsoft\Edge", "InternetExplorerIntegrationLevel")
        lines.append(("ok", "Edge policy InternetExplorerIntegrationLevel = 1 (IE mode allowed)") if level == 1 else
                     ("FAIL", "Edge IE mode is not enabled: set the policy HKLM\\SOFTWARE\\Policies\\Microsoft\\Edge "
                              "InternetExplorerIntegrationLevel = 1 (DWORD)"))

    driver = browser_cfg.get("iedriver_path")
    if driver and Path(driver).is_file():
        lines.append(("ok", f"IEDriverServer at {driver}"))
    elif driver:
        lines.append(("FAIL", f"browser.iedriver_path {driver} does not exist"))
    else:
        lines.append(("WARN", "browser.iedriver_path not set: Selenium Manager will try to download IEDriverServer (needs github.com)"))

    if _first(_reg(HKLM, BFCACHE.format("Wow6432Node\\"), "iexplore.exe"), _reg(HKLM, BFCACHE.format(""), "iexplore.exe")) == 0:
        lines.append(("ok", "FEATURE_BFCACHE iexplore.exe = 0"))
    else:
        lines.append(("FAIL" if engine == "ie11" else "WARN",
                      "registry key missing (administrator, once): HKLM\\" + BFCACHE.format("Wow6432Node\\")
                      + " DWORD iexplore.exe = 0; without it the driver loses the browser after the first page"))

    pm = protected_mode()
    if len(set(pm.values())) == 1:
        lines.append(("ok", f"Protected Mode {'on' if pm[1] else 'off'} in all four zones"))
    else:
        detail = ", ".join(f"{ZONES[z]} {'on' if v else 'off'}" for z, v in pm.items())
        ignore = browser_cfg.get("ignore_protected_mode_settings")
        lines.append(("WARN" if ignore else "FAIL",
                      f"Protected Mode differs between zones ({detail}): Internet Options > Security, tick or untick "
                      "'Enable Protected Mode' identically for all four zones"
                      + (" (ignored: ignore_protected_mode_settings = true)" if ignore else
                         ", or set browser.ignore_protected_mode_settings = true")))

    epm = _first(_reg(HKLM, r"Software\Policies\Microsoft\Internet Explorer\Main", "Isolation"),
                 _reg(HKCU, r"Software\Microsoft\Internet Explorer\Main", "Isolation"))
    lines.append(("FAIL", "Enhanced Protected Mode is on: Internet Options > Advanced > Security, untick 'Enable Enhanced Protected Mode'")
                 if str(epm or "").upper() == "PMEM" else ("ok", "Enhanced Protected Mode off"))

    if engine == "ie11":
        admin = _is_admin()
        esc = _reg(HKLM, ESC_ADMINS if admin else ESC_USERS, "IsInstalled")
        if esc == 1:
            lines.append(("WARN", f"IE Enhanced Security Configuration is on for {'administrators' if admin else 'users'}: pages and "
                                  "scripts of sites outside Trusted sites are blocked. Turn it off (Server Manager > Local Server > "
                                  "IE Enhanced Security Configuration) or add the application URL to Trusted sites"))
        else:
            lines.append(("ok", f"IE Enhanced Security Configuration off for {'administrators' if admin else 'users'}"))

    zoom = _reg(HKCU, r"Software\Microsoft\Internet Explorer\Zoom", "ZoomFactor")
    lines.append(("ok", "IE zoom 100%") if zoom in (None, 100000) else
                 ("WARN", f"IE zoom is {int(zoom) // 1000}%: set it to 100% (Ctrl+0 in Internet Explorer)"))
    dpi = _reg(HKCU, r"Control Panel\Desktop", "LogPixels")
    lines.append(("ok", "display scaling 100%") if dpi in (None, 96) else
                 ("WARN", f"display scaling is {round(int(dpi) / 96 * 100)}%: set 100% so clicks land on the right element"))

    compat = _first(_reg(HKLM, r"Software\Policies\Microsoft\Internet Explorer\BrowserEmulation", "IntranetCompatibilityMode"),
                    _reg(HKCU, r"Software\Policies\Microsoft\Internet Explorer\BrowserEmulation", "IntranetCompatibilityMode"),
                    _reg(HKCU, r"Software\Microsoft\Internet Explorer\BrowserEmulation", "IntranetCompatibilityMode"), 1)
    lines.append(("ok", "Compatibility View for intranet sites: " + (
        "on (Local intranet pages render in IE7 document mode, or quirks mode 5 without a standards DOCTYPE, unless the page "
        "sets X-UA-Compatible; kept as users see it)" if compat == 1
        else "off")))
    return lines
