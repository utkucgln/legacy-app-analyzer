"""Menu coverage: every navigation-menu entry a role can see is opened at least once.

The AI-led exploration decides on its own what to open next and may stop while menu entries are still unopened. This
module records every menu entry seen by a role (including entries of hover / drop-down menus and collapsed tree menus,
which are in the page but hidden), remembers how it was reached from the landing page, and - when the AI-led exploration
ends - opens every entry not opened yet, deterministically and without model calls (the menu sweep). Newly found
screens are analysed as usual.

A link counts as a menu entry when it is not a record action in a data grid and
  - it sits in a navigation container (nav element or a class/id such as menu, nav, sidebar, tab) or in a hover menu, or
  - it is shown on two or more screens (the application's frame: menus, tree menus, menu frames), or
  - it is on the landing page (a sweep candidate; the normal safety words still apply to these).
"""
from __future__ import annotations

import logging
import re
import time

from uiagent.llm import BudgetExceeded
from uiagent.state import screen_signature, url_pattern

log = logging.getLogger("uiagent")
DOWNLOAD = re.compile(r"\.(pdf|xls|xlsx|csv|doc|docx|zip|txt|rtf)(\?|$)", re.I)
# A record identifier: a numeric query value (approve.do?id=5), or a path part / script argument with 3+ digits
# (/payments/10023/release, doApprove('PAY-1001')): a record action, not a menu entry.
RECORD_ID = re.compile(r"[?&][^=&#]+=\s*[A-Za-z]{0,4}[-_]?\d|[/(,'\"]\s*['\"]?[A-Za-z]{0,4}[-_]?\d{3,}")
MAX_ITEMS = 600
MAX_PATH = 6


class MenuCoverage:
    def __init__(self, orch, role: str) -> None:
        self.o = orch
        self.role = role
        self.items: dict[str, dict] = orch.state.menus.setdefault(role, {})
        self.landing_sig = ""
        self.cur_path: list[dict] = []
        self.sig_path: dict[str, list[dict]] = {}
        self.last_sig = ""
        for it in self.items.values():  # resumed run: an interrupted sweep attempt is tried again
            if it.get("status") == "trying":
                it["status"] = "seen"

    # ------------------------------------------------------------------ bookkeeping
    def key(self, e: dict) -> str:
        text = re.sub(r"\d+", "#", re.sub(r"\s+", " ", (e.get("text") or e.get("name") or "").strip().lower()))[:60]
        href = e.get("href") or ""
        target = url_pattern(href, self.o.base) if href.lower().startswith(("http:", "https:")) else href[:80]
        return f"{e['kind']}|{text}|{target}|{(e.get('onclick') or '')[:80] if not target else ''}"

    def set_landing(self, sig: str) -> None:
        self.landing_sig = sig
        self.sig_path[sig] = []
        self.cur_path = []
        self.last_sig = sig

    def observed(self, obs: dict, sig: str) -> None:
        """Called for every observed page (from Orchestrator._register): records menu entries and marks the elements that
        are menu entries ('menu': True, used by the safety policy and shown to the Navigator)."""
        if sig != self.last_sig and sig in self.sig_path:
            self.cur_path = list(self.sig_path[sig])  # arrived at a known screen: use its shortest known path
        if self.cur_path is not None:
            self.sig_path.setdefault(sig, list(self.cur_path))
        self.last_sig = sig
        for e in obs.get("elements", []):
            if e["kind"] not in ("link", "clickable", "hover") or e.get("disabled") or e.get("grid"):
                continue
            if not (e.get("text") or e.get("href") or e.get("onclick")):
                continue
            href = e.get("href") or ""
            if href and (not self.o.policy.in_scope(href) or DOWNLOAD.search(href)):
                continue
            k = self.key(e)
            it = self.items.get(k)
            if it is None:
                if len(self.items) >= MAX_ITEMS:
                    continue
                it = self.items[k] = {"label": (e.get("text") or e.get("name") or href or e.get("onclick") or "")[:80], "kind": e["kind"],
                                      "path": list(self.cur_path) if self.cur_path is not None else None, "vpath": None,
                                      "status": "seen", "reason": "", "screens": [],
                                      "landing": False, "structural": False, "menu": False, "opened_screen": ""}
            if sig == self.landing_sig:
                it["landing"] = True
            if sig not in it["screens"] and len(it["screens"]) < 5:
                it["screens"].append(sig)
            if e.get("visible") and it["vpath"] is None and self.cur_path is not None:
                it["vpath"] = list(self.cur_path)
            structural = bool(e.get("nav") or e.get("hm"))
            it["structural"] = it["structural"] or structural
            # the application frame: shown on the landing page and on other screens
            persistent = it["landing"] and len(it["screens"]) >= 2
            it["menu"] = it["menu"] or structural or persistent or it["landing"]
            # Relaxed safety (business words allowed) only for real navigation: never for a label that is just an action
            # word ('Approve'); script-driven entries (onclick / javascript:) need both a menu container and the frame.
            script = bool(e.get("onclick")) or e["kind"] == "clickable" or not href.lower().startswith(("http:", "https:"))
            relaxed = (structural and persistent) if script else (structural or persistent)
            record = bool(RECORD_ID.search(href) or RECORD_ID.search(e.get("onclick") or ""))  # e.g. approve.do?id=5
            if relaxed and not record and not self.o.policy.action_only(it["label"]) and (e.get("visible") or structural):
                e["menu"] = True

    def moved(self, element: dict | None, action: str, from_sig: str, to_sig: str, popup: bool = False) -> None:
        """After a click / hover: extends the path from the landing page and marks the entry as opened."""
        if element is None:
            return
        k = self.key(element)
        kind = {"hover": "hover", "fill_and_click": "fill"}.get(action, "click")
        step = {"a": kind, "k": k, "label": (element.get("text") or "")[:60], "popup": bool(popup)}
        base = self.cur_path if to_sig == from_sig else self.sig_path.get(from_sig, self.cur_path)
        if base is None or len(base) >= MAX_PATH:
            self.cur_path = None  # too deep to replay; entries first seen here are reported as not reached
        else:
            self.cur_path = list(base) + [step]
            if to_sig != from_sig and to_sig not in self.sig_path:
                self.sig_path[to_sig] = list(self.cur_path)
        it = self.items.get(k)
        if it is not None and it["status"] in ("seen", "trying"):
            it["status"], it["opened_screen"] = "opened", to_sig

    def home(self) -> None:
        self.cur_path = []
        self.last_sig = ""

    def untried(self) -> list[str]:
        return sorted({it["label"][:60] for it in self.items.values() if it["menu"] and it["status"] == "seen"})

    def stats(self) -> dict:
        menu = [it for it in self.items.values() if it["menu"] and it["kind"] != "hover"]
        return {"menu_items_seen": len(menu), "menu_items_opened": sum(1 for it in menu if it["status"] == "opened"),
                "menu_items_not_opened": sum(1 for it in menu if it["status"] != "opened")}

    # ------------------------------------------------------------------ deterministic sweep
    def _find(self, obs: dict, key: str) -> dict | None:
        found = [e for e in obs.get("elements", []) if e["kind"] in ("link", "clickable", "hover") and self.key(e) == key]
        return next((e for e in found if e.get("visible")), found[0] if found else None)

    def _act(self, b, e: dict, action: str) -> None:
        if action == "hover" or e["kind"] == "hover":
            b.hover(e["id"])
            time.sleep(0.3)
            return
        self.o.click(b, e)

    def _replay(self, b, path: list[dict], target: str) -> tuple[bool, str]:
        """Replays the clicks from the landing page, starting at the furthest step already shown on the current page
        (menu frames and tree menus show deep entries on the landing page too)."""
        obs = b.observe()
        start = 0
        for i, k in reversed(list(enumerate([s["k"] for s in path] + [target]))):
            e = self._find(obs, k)
            if e is not None and e.get("visible"):
                start = i
                break
        for step in path[start:]:
            if step.get("popup"):
                return False, "reached only inside a pop-up window"
            if step["a"] == "fill":
                return False, f"reached only after the search '{step['label']}' (add app.sample_values)"
            obs = b.observe()
            e = self._find(obs, step["k"])
            if e is None:
                return False, f"path step '{step['label']}' not found"
            screen = self.o._register(b, self.role, obs)
            before = screen.sig
            if step["a"] == "click" and e["kind"] != "hover":
                ok, reason = self.o._allowed(self.role, screen, obs, e)
                if not ok:
                    return False, f"path step '{step['label']}' blocked: {reason}"
            self._act(b, e, step["a"])
            self.sweep_clicks += 1
            after = screen_signature(b.observe(), self.o.base)
            self.moved(e, step["a"], before, after)
        return True, ""

    def sweep(self, b, home_url: str) -> dict:
        """Open every menu entry this role has seen but not opened. Returns statistics; the reason it stopped is in 'stopped'."""
        limit = int(self.o.cfg["limits"].get("menu_sweep_max_clicks", 300))
        self.sweep_clicks = 0
        result = {"sweep_clicks": 0, "sweep_opened": 0, "sweep_new_screens": 0, "sweep_stopped": "complete"}
        if limit <= 0:
            result["sweep_stopped"] = "disabled (limits.menu_sweep_max_clicks = 0)"
            return result
        errors = 0
        while True:
            pending = []
            for k, it in self.items.items():
                if not it["menu"] or it["status"] != "seen":
                    continue
                path = it["vpath"] if it["vpath"] is not None else it["path"]
                if path is None:
                    it["status"], it["reason"] = "not_reached", f"more than {MAX_PATH} clicks from the landing page"
                    continue
                pending.append((len(path), k))
            if not pending:
                break
            if self.sweep_clicks >= limit:
                result["sweep_stopped"] = f"click budget used up (limits.menu_sweep_max_clicks = {limit})"
                break
            if time.monotonic() > self.o.deadline:
                result["sweep_stopped"] = "time budget used up (limits.max_minutes)"
                break
            if self.o.llm.exhausted:
                result["sweep_stopped"] = "model quota used up"
                break
            k = min(pending)[1]
            it = self.items[k]
            it["status"] = "trying"
            try:
                obs = b.observe()
                if obs.get("has_password"):
                    self.o._go_home(b, self.role, home_url)
                    self.home()
                    obs = b.observe()
                e = self._find(obs, k)
                if e is None or not e.get("visible"):  # not on the current page: start from the landing page
                    self.o._go_home(b, self.role, home_url)
                    self.home()
                    ok, why = self._replay(b, it["vpath"] if it["vpath"] is not None else it["path"], k)
                    if not ok:
                        it["status"], it["reason"] = "not_reached", why
                        continue
                    obs = b.observe()
                    e = self._find(obs, k)
                    if e is None:
                        it["status"], it["reason"] = "not_reached", "not shown after replaying the path from the landing page"
                        continue
                screen = self.o._register(b, self.role, obs)
                if e["kind"] != "hover":
                    ok, reason = self.o._allowed(self.role, screen, obs, e)
                    if not ok:
                        it["status"], it["reason"] = "blocked", reason
                        continue
                self._act(b, e, "hover" if e["kind"] == "hover" else "click")
                self.sweep_clicks += 1
                popup = b.handle_popups()
                new_obs = b.observe()
                new_sig = screen_signature(new_obs, self.o.base)
                if new_sig == screen.sig and e["kind"] == "link" and (e.get("href") or "").lower().startswith(("http:", "https:")):
                    time.sleep(1.5)  # a link that navigates: give a slow page time to start loading, then look again
                    new_obs = b.observe()
                    new_sig = screen_signature(new_obs, self.o.base)
                is_new = new_sig not in self.o.state.screens
                label = (e.get("text") or e.get("name") or "")[:80]
                if e["kind"] != "hover":
                    self.o.state.transitions.append({"role": self.role, "from": screen.sig, "to": new_sig, "via": label,
                                                     "action": "menu-sweep", "popup": bool(popup)})
                    self.o.state.steps.append({"step": len(self.o.state.steps) + 1, "role": self.role, "goal": "menu-sweep",
                                               "screen": screen.sig, "action": "click", "element": label,
                                               "intent": "open every menu entry", "runtime": "sweep",
                                               "result": "new screen" if is_new else ("same screen" if new_sig == screen.sig else "known screen")})
                self.moved(e, "hover" if e["kind"] == "hover" else "click", screen.sig, new_sig, bool(popup))
                it["status"], it["opened_screen"] = "opened", new_sig
                self.o._register(b, self.role, new_obs)
                result["sweep_opened"] += 1
                result["sweep_new_screens"] += int(is_new)
                if is_new:
                    log.info("[%s] menu sweep: '%s' opened a new screen", self.role, label)
                if popup:
                    b.close_popup()
                errors = 0
            except BudgetExceeded:
                it["status"] = "seen"
                raise
            except Exception as exc:  # noqa: BLE001 - element vanished, navigation error
                it["status"], it["reason"] = "error", str(exc).splitlines()[0][:200] if str(exc) else type(exc).__name__
                errors += 1
                if errors > 10:
                    result["sweep_stopped"] = "repeated browser errors"
                    break
                try:
                    self.o._go_home(b, self.role, home_url)
                    self.home()
                except Exception:  # noqa: BLE001
                    pass
            if result["sweep_opened"] % 5 == 0:
                self.o._save()
        result["sweep_clicks"] = self.sweep_clicks
        self.o._save()
        log.info("[%s] menu sweep: %d entries opened, %d new screens, %d clicks (%s)", self.role, result["sweep_opened"],
                 result["sweep_new_screens"], self.sweep_clicks, result["sweep_stopped"])
        return result
