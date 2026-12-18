"""Engines 'ie' (Microsoft Edge in Internet Explorer mode) and 'ie11' (the Internet Explorer 11 desktop browser, for example on
Windows Server 2012 R2), both driven by Selenium's IEDriverServer (Windows only)."""
from __future__ import annotations

import logging
import subprocess
import threading
import time
from pathlib import Path

from uiagent.browser import OBSERVE_JS, Browser, split_element_id

log = logging.getLogger("uiagent.ie")


def _quiet(fn) -> None:
    try:
        fn()
    except Exception:  # noqa: BLE001 - best-effort shutdown
        pass


def _try(fn):
    try:
        return fn()
    except Exception as exc:  # noqa: BLE001 - reported by the caller
        return exc


# Edge trees started by IEDriverServer use a temporary IEDriver-<guid> profile; the user's own Edge never matches.
_SWEEP = ("$live = @(Get-Process IEDriverServer -ErrorAction SilentlyContinue | ForEach-Object Id); "
          "$all = @(Get-Process | ForEach-Object Id); "
          "Get-CimInstance Win32_Process -Filter \"Name='msedge.exe'\" | Where-Object { "
          "$_.CommandLine -match 'IEDriver-[0-9a-fA-F-]{36}' -and $_.CommandLine -notmatch '--type=' -and "
          "$live -notcontains $_.ParentProcessId } | ForEach-Object { taskkill /PID $_.ProcessId /T /F | Out-Null; $_.ProcessId }; "
          "Get-CimInstance Win32_Process -Filter \"Name='iexplore.exe'\" | Where-Object { "
          "$_.CommandLine -match 'dualengineadapter' -and $all -notcontains $_.ParentProcessId } | "
          "ForEach-Object { taskkill /PID $_.ProcessId /F | Out-Null; $_.ProcessId }")


# Sets a field value and raises the events legacy pages listen for; fireEvent covers document modes 5-8.
_SET_VALUE_JS = """
var el = arguments[0], v = arguments[1], names = ['keydown', 'keypress', 'keyup', 'input', 'change'];
if (el.maxLength > 0 && el.maxLength < v.length) { v = v.substring(0, el.maxLength); }
el.value = v;
for (var i = 0; i < names.length; i++) {
  try {
    if (document.createEvent) { var ev = document.createEvent('HTMLEvents'); ev.initEvent(names[i], true, true); el.dispatchEvent(ev); }
    else if (names[i] !== 'input') { el.fireEvent('on' + names[i]); }
  } catch (e) {}
}
"""

_SELECT_JS = """
var el = arguments[0], want = arguments[1], i, t;
for (i = 0; i < el.options.length; i++) {
  t = el.options[i].text.replace(/^\\s+|\\s+$/g, '');
  if (el.options[i].value === want || t === want) {
    el.selectedIndex = i;
    try {
      if (document.createEvent) { var ev = document.createEvent('HTMLEvents'); ev.initEvent('change', true, true); el.dispatchEvent(ev); }
      else { el.fireEvent('onchange'); }
    } catch (e) {}
    return true;
  }
}
return false;
"""


def _sweep_orphans() -> int:
    """Stop IE-mode Edge trees whose IEDriverServer has exited; they make the next session start stall."""
    try:
        out = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", _SWEEP],
                             capture_output=True, text=True, timeout=60, check=False).stdout
    except (OSError, subprocess.TimeoutExpired):
        return 0
    return sum(1 for line in out.splitlines() if line.strip().isdigit())


class IEModeBrowser(Browser):
    engine = "ie"

    def __init__(self, cfg: dict, standalone: bool = False) -> None:
        self.cfg = cfg
        self.standalone = standalone
        self.engine = "ie11" if standalone else "ie"
        self.label = "Internet Explorer 11" if standalone else "Edge IE mode"
        self.driver = None
        self.main_handle: str | None = None
        self.dialogs: list[dict] = []

    def start(self) -> None:
        from selenium import webdriver
        from selenium.webdriver.common.proxy import Proxy, ProxyType
        from selenium.webdriver.ie.options import Options
        from selenium.webdriver.ie.service import Service

        opts = Options()
        if not self.standalone:
            opts.attach_to_edge_chrome = True
            opts.edge_executable_path = self.cfg["edge_path"]
        opts.ignore_zoom_level = True
        opts.native_events = False
        opts.page_load_strategy = "normal"
        opts.set_capability("unhandledPromptBehavior", "ignore")
        if self.cfg.get("initial_url"):
            # Opening the application directly avoids a Protected Mode zone change from the driver's localhost start page.
            opts.initial_browser_url = self.cfg["initial_url"]
        # With system settings, WinINet proxy auto-detection stalled session start for ~2 minutes.
        proxy = self.cfg.get("proxy") or "direct"
        if proxy != "system":
            opts.use_per_process_proxy = True
            opts.proxy = Proxy({"proxyType": ProxyType.DIRECT} if proxy == "direct" else
                               {"proxyType": ProxyType.MANUAL, "httpProxy": proxy, "sslProxy": proxy})
        if self.cfg.get("ignore_protected_mode_settings"):
            opts.ignore_protected_mode_settings = True
        args = ["--log-level=DEBUG", f"--log-file={self.cfg['iedriver_log']}"] if self.cfg.get("iedriver_log") else None
        timeout = int(self.cfg.get("start_timeout_s", 60))
        for attempt in (1, 2):
            swept = 0 if self.standalone else _sweep_orphans()
            if swept:
                log.info("stopped %d orphaned IE-mode Edge windows from earlier sessions", swept)
            service = Service(executable_path=self.cfg["iedriver_path"], service_args=args) if self.cfg.get("iedriver_path") else Service(service_args=args)
            box: dict = {}
            starter = threading.Thread(target=lambda: box.update(d=_try(lambda: webdriver.Ie(service=service, options=opts))), daemon=True)
            starter.start()
            starter.join(timeout)
            driver = box.get("d")
            if driver is not None and not isinstance(driver, Exception):
                self.driver = driver
                break
            reason = str(driver)[:200] if driver is not None else f"no {self.label} session after {timeout}s"
            proc = getattr(service, "process", None)  # Selenium 4.4x+ does not set it when the driver failed to start
            if proc:
                subprocess.run(["taskkill", "/PID", str(proc.pid), "/T", "/F"], capture_output=True, check=False)
            if not self.standalone:
                _sweep_orphans()
            if attempt == 2:
                raise RuntimeError(f"{self.label} did not start: {reason}")
            log.warning("%s start failed (%s); retrying once", self.label, reason)
        self.driver.set_page_load_timeout(int(self.cfg.get("page_timeout_s", 60)))
        w, h = self.cfg.get("window", [1600, 1000])
        try:
            self.driver.set_window_size(w, h)
        except Exception:  # noqa: BLE001 - some IE-mode windows refuse resizing
            pass
        self.main_handle = self.driver.current_window_handle

    def stop(self) -> None:
        if not self.driver:
            return
        driver, self.driver = self.driver, None
        pid = getattr(getattr(driver, "service", None), "process", None)
        pid = pid.pid if pid else None
        # quit() can block for minutes on a stuck IE-mode tab; leftover IE-mode processes then stall the next session start.
        closer = threading.Thread(target=lambda: _quiet(driver.quit), daemon=True)
        closer.start()
        closer.join(20)
        if pid:
            subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"], capture_output=True, check=False)

    # ------------------------------------------------------------ navigation & dialogs
    def goto(self, url: str) -> None:
        self.driver.switch_to.default_content()
        self.driver.get(url)
        self._after_action()

    def current_url(self) -> str:
        try:
            return self.driver.current_url
        except Exception:  # noqa: BLE001
            return ""

    def document_mode(self) -> int | None:
        """IE document mode of the current top page (7 = IE7, which Compatibility View uses for intranet sites)."""
        try:
            self.driver.switch_to.default_content()
            mode = self.driver.execute_script("return document.documentMode || null;")
            return int(mode) if mode else None
        except Exception:  # noqa: BLE001
            return None

    def back(self) -> None:
        if self.close_popup():
            return
        self.driver.switch_to.default_content()
        self.driver.back()
        self._after_action()

    def _after_action(self) -> None:
        self._drain_dialogs()
        deadline = time.monotonic() + int(self.cfg.get("page_timeout_s", 60))
        while time.monotonic() < deadline:
            try:
                if self.driver.execute_script("return document.readyState") == "complete":
                    break
            except Exception:  # noqa: BLE001 - dialog or navigation in progress
                self._drain_dialogs()
            time.sleep(0.3)
        self._drain_dialogs()

    def _drain_dialogs(self) -> None:
        from selenium.common.exceptions import NoAlertPresentException

        for _ in range(5):
            try:
                alert = self.driver.switch_to.alert
                text = alert.text
            except NoAlertPresentException:
                return
            except Exception:  # noqa: BLE001
                return
            accept = not self.cfg.get("_dismiss_confirm", True)
            self.dialogs.append({"text": text, "accepted": accept, "url": self.current_url()})
            try:
                alert.accept() if accept else alert.dismiss()
            except Exception:  # noqa: BLE001 - plain alerts may only allow accept
                alert.accept()

    # ------------------------------------------------------------ frames & observation
    def _switch(self, path: list[int]) -> bool:
        self.driver.switch_to.default_content()
        try:
            for idx in path:
                self.driver.switch_to.frame(idx)
            return True
        except Exception:  # noqa: BLE001
            self.driver.switch_to.default_content()
            return False

    def frame_count(self, path: list[int]) -> int:
        if not self._switch(path):
            return 0
        try:
            return int(self.driver.execute_script("return window.frames ? window.frames.length : 0;") or 0)
        except Exception:  # noqa: BLE001
            return 0
        finally:
            self.driver.switch_to.default_content()

    def observe_frame(self, path: list[int]) -> dict | None:
        return self.eval_frame(path, OBSERVE_JS, self.frame_prefix(path))

    def eval_frame(self, path: list[int], source: str, arg) -> dict | None:
        if not self._switch(path):
            return None
        try:
            return self.driver.execute_script("return (" + source + ")(arguments[0]);", arg)
        except Exception as exc:  # noqa: BLE001 - cross-domain or unloaded frames
            log.debug("script in frame %s failed: %s", path, exc)
            return None
        finally:
            self.driver.switch_to.default_content()

    # ------------------------------------------------------------ actions
    def _element(self, element_id: str):
        from selenium.webdriver.common.by import By

        path, _ = split_element_id(element_id)
        if not self._switch(path):
            raise LookupError(f"frame for {element_id} is gone")
        return self.driver.find_element(By.XPATH, f"//*[@data-uia='{element_id}']")

    def click(self, element_id: str, script: bool = False) -> None:
        el = self._element(element_id)
        try:
            if script:
                self.driver.execute_script("arguments[0].click();", el)
                time.sleep(0.5)  # a scripted click returns before the navigation it starts
            else:
                el.click()
        except Exception:  # noqa: BLE001 - fall back to a script click for elements IE reports as not interactable
            self.driver.execute_script("arguments[0].click();", el)
            time.sleep(0.5)
        self.driver.switch_to.default_content()
        self._after_action()

    def fill(self, element_id: str, value: str) -> None:
        el = self._element(element_id)
        try:
            el.clear()
            el.send_keys(value)
        except Exception as exc:  # noqa: BLE001 - fall back to setting the value by script
            log.debug("typing into %s failed: %s", element_id, exc)
        # Synthetic typing can leave fields empty in IE 11 (seen with quirks / IE7 document modes on Windows Server).
        # get_attribute() injects a script that fails in quirks mode, so the value is read directly.
        if (self.driver.execute_script("return arguments[0].value;", el) or "") != value:
            self.driver.execute_script(_SET_VALUE_JS, el, value)
        self.driver.switch_to.default_content()

    def select(self, element_id: str, value: str) -> None:
        from selenium.webdriver.support.ui import Select

        el = self._element(element_id)
        try:
            sel = Select(el)
            try:
                sel.select_by_value(value)
            except Exception:  # noqa: BLE001
                sel.select_by_visible_text(value)
        except Exception as exc:  # noqa: BLE001 - Selenium's helpers can fail in quirks document mode
            log.debug("Select on %s failed (%s); selecting by script", element_id, exc)
            if not self.driver.execute_script(_SELECT_JS, el, value):
                raise LookupError(f"option {value!r} not found in {element_id}") from exc
        self.driver.switch_to.default_content()

    def screenshot(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        self.driver.switch_to.default_content()
        self.driver.save_screenshot(str(path))

    def session_ids(self) -> list[str]:
        try:
            return [c["value"] for c in self.driver.get_cookies() if "session" in c["name"].lower() or c["name"].upper() == "JSESSIONID"]
        except Exception:  # noqa: BLE001
            return []

    # ------------------------------------------------------------ popups
    def handle_popups(self) -> str | None:
        handles = self.driver.window_handles
        new = [h for h in handles if h != self.main_handle and h != self.driver.current_window_handle]
        if not new:
            return None
        self.driver.switch_to.window(new[-1])
        self._after_action()
        return self.current_url()

    def close_popup(self) -> bool:
        if self.driver.current_window_handle == self.main_handle:
            return False
        self.driver.close()
        self.driver.switch_to.window(self.main_handle)
        return True
