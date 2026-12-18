"""Orchestrator (supervisor): runs the agent team role by role, then access check, optional probing, comparison and report."""
from __future__ import annotations

import hashlib
import json
import logging
import re
import time
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlsplit

from uiagent import browser as browser_factory
from uiagent import components, design, report
from uiagent import state as state_mod
from uiagent.agents.analyst import Analyst
from uiagent.agents.comparator import Comparator
from uiagent.agents.guard import Guard
from uiagent.agents.judge import Judge
from uiagent.agents.login import LoginAgent
from uiagent.agents.navigator import Navigator
from uiagent.agents.planner import Planner
from uiagent.agents.prober import Prober
from uiagent.agents.reporter import Reporter
from uiagent.config import role_password
from uiagent.llm import LLM, BudgetExceeded
from uiagent.menus import MenuCoverage
from uiagent.safety import Policy, _has_word
from uiagent.state import RunState, Screen, condense, screen_signature, url_pattern

log = logging.getLogger("uiagent")
SIGN_OUT = ["logout", "logoff", "log out", "sign out", "signout", "exit", "خروج"]
EXPIRED_PAGE = re.compile(r"webpage has expired|page has expired|document expired|confirm form resubmission|err_cache_miss|"
                          r"this page isn.t working|resend the information", re.I)


class Orchestrator:
    def __init__(self, cfg: dict, resume: bool = False) -> None:
        self.cfg = cfg
        self.out = Path(cfg["output_dir"])
        self.out.mkdir(parents=True, exist_ok=True)
        self.state_path = self.out / "state.json"
        self.state = RunState.load(self.state_path) if resume and self.state_path.exists() else RunState(
            started=datetime.now(timezone.utc).isoformat(timespec="seconds"), access_done=[], schema=2)
        state_mod.SIGNATURE_ACTIVE = self.state.schema >= 2
        self.llm = LLM(cfg["ai"], max_calls=int(cfg["limits"]["max_llm_calls"]), calls_log=self.out / "llm-calls.jsonl")
        self.policy = Policy(cfg)
        self.planner, self.navigator, self.guard = Planner(self.llm, cfg), Navigator(self.llm, cfg), Guard(self.llm, cfg)
        self.analyst, self.prober, self.judge = Analyst(self.llm, cfg), Prober(self.llm, cfg), Judge(self.llm, cfg)
        self.comparator, self.reporter, self.login_agent = Comparator(self.llm, cfg), Reporter(self.llm, cfg), LoginAgent(self.llm, cfg)
        self.base = cfg["app"]["base_url"]
        self.deadline = time.monotonic() + 60 * int(cfg["limits"]["max_minutes"])
        self.declared = self._declared_paths()
        self.pages: dict[str, str] = {}
        self.runtime = cfg["ai"].get("runtime", "direct")
        self._blocked_keys = {(x["role"], x["screen"], x["element"]) for x in self.state.blocked}
        self._static_frames: dict[str, set[str]] = {}
        self.menu_cov: dict[str, MenuCoverage] = {}
        for name, values in (cfg["app"].get("sample_values") or {}).items():
            bucket = self.state.known_values.setdefault(name, [])
            bucket += [str(v) for v in values if str(v) not in bucket]

    # ================================================================ entry point
    def run(self) -> dict:
        phases = self.cfg["phases"]
        try:
            if phases.get("explore", True):
                explore = self.explore_role
                if self.runtime == "copilot":
                    from uiagent.copilot_runtime import CopilotExplorer

                    explore = CopilotExplorer(self).explore_role
                for role in self.cfg["roles"]:
                    if not self.state.role_done.get(role):
                        self._with_browser(role, explore)
            by_url = self.cfg["browser"].get("navigation", "clicks") == "urls"
            if phases.get("access_check", True) and not by_url:
                log.info("direct-URL access check skipped (browser.navigation = 'clicks'): access per role comes from what each "
                         "role reached by clicking")
            if phases.get("access_check", True) and by_url:
                # state files from before access_done: their check counts as complete unless verdicts failed
                legacy_done = self.state.access_done is None and bool(self.state.access) and not any(
                    r.get("outcome") == "error" for v in self.state.access.values() for r in v.values())
                for role in self.cfg["roles"]:
                    if not legacy_done and role not in (self.state.access_done or []):
                        self._with_browser(role, self.access_check)
            self._retry_missing_analyses()
            if phases.get("probe") and self.cfg["safety"]["mode"] != "read_only":
                if by_url:
                    for role in self.cfg["roles"]:
                        self._with_browser(role, self.probe)
                else:
                    log.warning("validation probing skipped: it reopens forms by their URL, which needs browser.navigation = 'urls'")
            if self.state.comparison is None:
                try:
                    self.state.comparison = self.comparator.compare(self.matrix(), self.screen_summaries())
                except BudgetExceeded:
                    raise
                except RuntimeError as exc:
                    log.warning("role comparison failed (retried on --resume): %s", exc)
                    self.state.errors.append({"phase": "comparison", "error": str(exc)[:300]})
                self._save()
            if phases.get("components", True):
                self.components_summary = components.ComponentAnalysis(self).run()
            if phases.get("design", True):
                self.design_summary = design.DesignAnalysis(self).run()
        except BudgetExceeded as exc:
            log.warning("%s - writing report with what was collected", exc)
            self.state.errors.append({"phase": "budget", "error": str(exc)})
        finally:
            self._save()
        if phases.get("report", True):
            return self.write_report()
        return {}

    def write_report(self) -> dict:
        narrative = None
        try:
            narrative = self.reporter.summarise(self.screen_summaries(), self.state.comparison, self.coverage(), self.state.probes)
        except (BudgetExceeded, RuntimeError) as exc:
            log.warning("reporter failed: %s", exc)
        return report.write(self.out, self.cfg, self.state, self.matrix(), narrative, self.coverage())

    # ================================================================ helpers
    def _retry_missing_analyses(self) -> None:
        """Screens whose analysis call failed (for example a deployment saturated longer than ai.retry.max_wait_s) are
        analysed again from the stored page text and screenshot; no browser needed."""
        for s in self.state.screens.values():
            if s.analysis is None and s.pending_page:
                shot = self.out / s.screenshot
                try:
                    s.analysis = self.analyst.analyse(s.first_role, s.pending_page, shot if shot.exists() else None)
                    s.pending_page = ""
                    log.info("analysed %s on retry", s.url_pattern)
                except BudgetExceeded:
                    raise
                except RuntimeError as exc:
                    log.warning("analysis of %s failed again: %s", s.url_pattern, exc)
        self._save()

    def _save(self) -> None:
        self.state.save(self.state_path)

    def _declared_paths(self) -> list[str]:
        urls = [str(p) for p in self.cfg["app"].get("start_paths") or []]  # operator-given paths, relative to app.base_url
        path = self.cfg["app"].get("declared_paths_file")
        if not path or not Path(path).exists():
            return sorted(set(urls))
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        if isinstance(data, list) and data and isinstance(data[0], dict) and "actions" in data[0]:  # Legacy Decompiler actions.json
            for cfg in data:
                urls += [a["path"] + ".do" for a in cfg["actions"] if a.get("path")]
        elif isinstance(data, list):
            urls += [str(x) for x in data]
        return sorted(set(urls))

    def _with_browser(self, role: str, fn) -> None:
        b = browser_factory.create(self.cfg)
        b.cfg["_dismiss_confirm"] = self.cfg["safety"].get("dismiss_confirm_dialogs", True) or self.cfg["safety"]["mode"] == "read_only"
        b.start()
        try:
            spec = self.cfg["roles"][role]
            if not self.login_agent.login(b, role, spec.get("username", ""), role_password(spec)):
                self.state.errors.append({"role": role, "phase": getattr(fn, "__name__", "phase"), "error": "login failed"})
                return
            fn(b, role)
        except BudgetExceeded:
            raise
        except Exception as exc:  # noqa: BLE001 - keep other roles running
            log.exception("%s failed for %s", getattr(fn, "__name__", "phase"), role)
            self.state.errors.append({"role": role, "phase": getattr(fn, "__name__", "phase"), "error": str(exc)[:500]})
        finally:
            self.state.sessions = sorted(set(self.state.sessions) | set(b.session_ids()))
            self.state.dialogs += [{**d, "role": role} for d in b.dialogs]
            try:
                b.stop()
            finally:
                self._save()

    def _content_url(self, role: str, obs: dict) -> str:
        """URL that identifies the screen: in a frameset, the in-scope frame that differs from the role's landing frames
        (menu and header frames stay the same), so the access check can open that page directly."""
        frames = [u for u in obs.get("frame_urls") or [] if urlsplit(u).netloc == urlsplit(self.base).netloc]
        static = self._static_frames.setdefault(role, {url_pattern(u, self.base) for u in frames})
        changed = [u for u in frames if url_pattern(u, self.base) not in static]
        return changed[-1] if changed else obs["url"]

    def _register(self, b, role: str, obs: dict, analyse: bool = True) -> Screen:
        sig = screen_signature(obs, self.base)
        mc = self.menu_cov.get(role)
        if mc is not None:
            mc.observed(obs, sig)
        content_url = self._content_url(role, obs)
        page, _, _ = condense(obs, self.base, tables=self.cfg["ai"].get("send_table_samples", True),
                              mask=self.cfg["safety"].get("mask_patterns_in_prompts", True))
        shot = self.out / "screenshots" / role / f"{sig}.png"
        screen = self.state.screens.get(sig)
        if role not in (screen.roles if screen else {}):
            try:
                b.screenshot(shot)
            except Exception as exc:  # noqa: BLE001
                log.warning("screenshot failed: %s", exc)
        if screen is None:
            screen = Screen(sig=sig, url_pattern=url_pattern(content_url, self.base), title=obs.get("title", ""),
                            heading=(obs.get("headings") or [""])[0], screenshot=str(shot.relative_to(self.out)), first_role=role,
                            sample_url=content_url)
            self.state.screens[sig] = screen
            self.pages[sig] = page
            log.info("[%s] new screen %s: %s", role, sig, screen.url_pattern)
            design.capture(self, b, sig)
            if not analyse:
                screen.pending_page = page  # analysed later by the agent runtime; kept so a failed analysis can be retried
            if analyse:
                try:
                    screen.analysis = self.analyst.analyse(role, page, shot if shot.exists() else None)
                except BudgetExceeded:
                    screen.pending_page = page
                    raise
                except RuntimeError as exc:
                    screen.pending_page = page
                    log.warning("analysis failed for %s: %s (retried later in this run or on --resume)", sig, exc)
        components.capture(self, b, sig, role)
        entry = screen.roles.setdefault(role, {"visits": 0, "url": content_url, "screenshot": str(shot.relative_to(self.out)),
                                               "actions_visible": [], "menu_links": []})
        entry["visits"] += 1
        entry["actions_visible"] = sorted({(e.get("text") or e.get("name") or "")[:60] for e in obs["elements"]
                                           if e["kind"] in ("button", "link", "clickable") and e.get("visible") and (e.get("text") or e.get("name"))})[:80]
        entry["menu_links"] = sorted({(e.get("text") or "")[:60] for e in obs["elements"] if e.get("nav") and e["kind"] == "link" and e.get("visible")})[:80]
        for e in obs["elements"]:
            if e["kind"] in ("button", "link", "clickable") and e.get("visible") and not e.get("disabled"):
                verdict, reason = self.policy.check(e)
                if verdict == "deny" and reason != "out of scope" and not _has_word(
                        f"{e.get('text') or ''} {e.get('href') or ''}", SIGN_OUT):
                    self._record_blocked(role, screen, e, f"visible, not executed: {reason}")
        self.state.remember_values(obs)
        return screen

    def _record_blocked(self, role: str, screen: Screen, element: dict, reason: str) -> None:
        label = (element.get("text") or element.get("name") or "")[:80]
        key = (role, screen.sig, label)
        if not label or key in self._blocked_keys:
            return
        self._blocked_keys.add(key)
        self.state.blocked.append({"role": role, "screen": screen.sig, "screen_name": (screen.analysis or {}).get("screen_name", screen.title),
                                   "element": label, "kind": element["kind"], "reason": reason})

    @staticmethod
    def _element(obs: dict, element_id: str) -> dict | None:
        return next((e for e in obs["elements"] if e["id"] == element_id), None)

    @staticmethod
    def _key(e: dict) -> str:
        return f"{e['kind']}|{(e.get('text') or e.get('name') or '')[:60]}|{(e.get('href') or '')[-80:]}"

    def _allowed(self, role: str, screen: Screen, obs: dict, element: dict) -> tuple[bool, str]:
        form = obs["forms"][element["form"]] if 0 <= element.get("form", -1) < len(obs.get("forms", [])) else None
        verdict, reason = self.policy.check(element, form)
        if verdict == "ask":
            review = self.guard.review({k: element.get(k) for k in ("kind", "text", "name", "type", "href", "onclick")}, form,
                                       obs.get("title", ""), self.cfg["safety"]["mode"])
            ok = review["read_only"] and review["category"] in ("navigation", "query")
            verdict, reason = ("allow" if ok else "deny"), f"guard: {review['category']} - {review['reason']}"
        if verdict == "deny":
            self._record_blocked(role, screen, element, reason)
        return verdict == "allow", reason

    def _go_home(self, b, role: str, home_url: str) -> None:
        """Back to the landing page: the entry point, the one URL a user opens (also in single-URL applications). Signs in
        again if the application ended the session."""
        mc = self.menu_cov.get(role)
        if mc is not None:
            mc.home()
        for attempt in (1, 2):
            try:
                b.goto(home_url)
                break
            except Exception:  # noqa: BLE001 - e.g. interrupted by a browser error page still loading after Back
                if attempt == 2:
                    raise
                time.sleep(1.5)
        if b.observe().get("has_password") and self.cfg["login"]["mode"] == "form":
            spec = self.cfg["roles"][role]
            self.login_agent.login(b, role, spec.get("username", ""), role_password(spec))

    def _back(self, b, role: str, home_url: str) -> None:
        """Browser Back. In applications that navigate by POST (typical for single-URL applications) Back lands on a
        'page expired / confirm form resubmission' page or fails; the analyst then returns to the landing page instead."""
        try:
            b.back()
            url = b.current_url().lower()
            obs = b.observe()
            if not (url.startswith(("chrome-error:", "edge-error:", "res://")) or
                    EXPIRED_PAGE.search(f"{obs.get('title', '')} {obs.get('text', '')[:300]}")):
                return
            log.info("[%s] Back showed an expired/resubmission page; returning to the landing page", role)
        except Exception as exc:  # noqa: BLE001 - e.g. net::ERR_CACHE_MISS on a POST result
            log.info("[%s] Back failed (%s); returning to the landing page", role, str(exc).splitlines()[0][:120])
        self._go_home(b, role, home_url)

    # ================================================================ phase 1: exploration
    def menus_for(self, role: str) -> MenuCoverage:
        mc = self.menu_cov.get(role)
        if mc is None:
            mc = self.menu_cov[role] = MenuCoverage(self, role)
        return mc

    @staticmethod
    def click(b, element: dict) -> None:
        """Click an element; entries of hover / collapsed menus (hidden in the page) are revealed and clicked by script."""
        hidden = not element.get("visible")
        if hidden or element.get("hm"):
            b.reveal(element["id"])
        b.click(element["id"], script=hidden or bool(element.get("hm")))

    def finish_role(self, role: str, reason: str, steps: int, sweeps: list[dict], done: bool = True) -> None:
        """Records why exploration of a role ended (report section 'Why exploration ended') and marks the role done."""
        mc = self.menu_cov.get(role)
        end = {"reason": reason, "steps": steps, "screens": sum(1 for s in self.state.screens.values() if role in s.roles),
               **(mc.stats() if mc else {}),
               "sweep_clicks": sum(x["sweep_clicks"] for x in sweeps), "sweep_opened": sum(x["sweep_opened"] for x in sweeps),
               "sweep_new_screens": sum(x["sweep_new_screens"] for x in sweeps),
               "sweep_stopped": sweeps[-1]["sweep_stopped"] if sweeps else "not run"}
        self.state.explore_end[role] = end
        if done:
            self.state.role_done[role] = True
        self._save()
        log.info("[%s] exploration finished: %d steps, %d screens, %s of %s menu entries opened (%s; menu sweep: %s)", role, steps,
                 end["screens"], end.get("menu_items_opened", 0), end.get("menu_items_seen", 0), reason, end["sweep_stopped"])

    def explore_role(self, b, role: str) -> None:
        limits = self.cfg["limits"]
        max_steps, max_replans = int(limits["max_steps_per_role"]), int(limits.get("max_replans", 5))
        mc = self.menus_for(role)
        landing_obs = b.observe()
        home_url = landing_obs["url"]
        mc.set_landing(screen_signature(landing_obs, self.base))
        landing = self._register(b, role, landing_obs)
        page, _, _ = condense(landing_obs, self.base)
        others = {r: sorted({(s.analysis or {}).get("screen_name", s.title) for s in self.state.screens.values() if r in s.roles})
                  for r in self.cfg["roles"] if r != role}
        plan = self.state.plans.get(role) or self.planner.plan(role, self.cfg["roles"][role].get("description", ""), page,
                                                                  self.declared, others)
        plan.setdefault("done", [])
        self.state.plans[role] = plan
        goals = [g for g in sorted(plan["goals"], key=lambda g: g["priority"]) if g["goal_id"] not in plan["done"]]
        tried: dict[str, set[str]] = {}
        seen_labels: set[str] = set()
        clicked_labels: set[str] = set()
        history: list[dict] = []
        steps = errors = same = model_errors = 0
        last_sig = landing.sig
        replans = 0
        reason = ""
        sweeps: list[dict] = []
        for round_no in range(3):
            while True:
                if steps >= max_steps:
                    reason = f"step budget used up (limits.max_steps_per_role = {max_steps})"
                    break
                if time.monotonic() >= self.deadline:
                    reason = "time budget used up (limits.max_minutes)"
                    break
                if not goals:
                    if replans >= max_replans:
                        reason = reason or f"no exploration goals left after {replans} re-plans (limits.max_replans)"
                        break
                    replans += 1
                    visited = [(s.analysis or {}).get("screen_name", s.title) for s in self.state.screens.values() if role in s.roles]
                    untried = sorted((seen_labels - clicked_labels) | set(mc.untried()))[:150]
                    new = self.planner.replan(role, [{"goal_id": g} for g in plan["done"]], visited, untried,
                                              [d for d in self.declared if not any(url_pattern(s.sample_url, self.base).startswith(d.split("?")[0])
                                                                                   for s in self.state.screens.values() if role in s.roles)])
                    goals = sorted(new["goals"], key=lambda g: g["priority"])
                    plan["goals"] += goals
                    if not goals:
                        reason = "the planner found no further goals"
                        break
                goal = goals[0]
                steps += 1
                obs = b.observe()
                if obs.get("has_password"):
                    log.info("[%s] session lost - signing in again", role)
                    spec = self.cfg["roles"][role]
                    if not self.login_agent.login(b, role, spec.get("username", ""), role_password(spec)):
                        self.finish_role(role, "session lost and sign-in failed (continues on --resume)", steps, sweeps, done=False)
                        return
                    continue
                screen = self._register(b, role, obs)
                same = same + 1 if screen.sig == last_sig else 0
                last_sig = screen.sig
                page, clickable, fillable = condense(obs, self.base, tables=self.cfg["ai"].get("send_table_samples", True),
                                                     mask=self.cfg["safety"].get("mask_patterns_in_prompts", True))
                seen = tried.setdefault(screen.sig, set())
                elements = {e["id"]: e for e in obs["elements"]}
                blocked_ids = [i for i in clickable if self.policy.check(elements[i])[0] == "deny"]
                allowed_click = [i for i in clickable if i not in blocked_ids]
                tried_ids = [i for i in allowed_click if self._key(elements[i]) in seen]
                seen_labels.update((elements[i].get("text") or "")[:60] for i in allowed_click if elements[i].get("text"))
                if same >= 4 or screen.roles[role]["visits"] > int(limits["max_visits_per_screen"]) * 3:
                    self._go_home(b, role, home_url)
                    history.append({"step": steps, "action": "home", "reason": "loop guard"})
                    same = 0
                    continue
                try:
                    d = self.navigator.decide(role, goal, page, allowed_click, fillable, history,
                                              sorted({(s.analysis or {}).get("screen_name", s.title) for s in self.state.screens.values() if role in s.roles}),
                                              tried_ids, self.state.known_values,
                                              [(elements[i].get("text") or "")[:40] for i in blocked_ids][:40])
                except BudgetExceeded:
                    raise
                except RuntimeError as exc:
                    model_errors += 1
                    self.state.errors.append({"role": role, "step": steps, "error": str(exc)[:300]})
                    if model_errors > 10:
                        log.warning("[%s] exploration interrupted after repeated model errors; it continues on --resume", role)
                        self.finish_role(role, "interrupted by repeated model errors (continues on --resume)", steps, sweeps, done=False)
                        return
                    continue
                model_errors = 0
                record = {"step": steps, "role": role, "goal": goal["goal_id"], "screen": screen.sig, "action": d["action"],
                          "element": (elements.get(d["element_id"]) or {}).get("text", ""), "intent": d["intent"], "result": ""}
                try:
                    if d["action"] in ("goal_done", "goal_unreachable"):
                        plan["done"].append(goal["goal_id"])
                        goal["status"] = d["action"]
                        goals.pop(0)
                        record["result"] = d["action"]
                    elif d["action"] == "role_done":
                        goals = []
                        replans = max_replans
                        reason = "the navigator judged the role complete"
                        record["result"] = "role done"
                    elif d["action"] == "back":
                        self._back(b, role, home_url)
                    elif d["action"] == "home":
                        self._go_home(b, role, home_url)
                    else:
                        element = elements.get(d["element_id"])
                        if element is None:
                            record["result"] = "invalid element"
                        else:
                            seen.add(self._key(element))
                            clicked_labels.add((element.get("text") or "")[:60])
                            ok, why = self._allowed(role, screen, obs, element)
                            if not ok:
                                record["result"] = f"blocked: {why}"
                            else:
                                if d["action"] == "fill_and_click":
                                    for inp in d["inputs"]:
                                        target = elements.get(inp["element_id"])
                                        if not target or target["kind"] != "field" or target.get("readonly"):
                                            continue
                                        if target.get("type") == "select":
                                            b.select(target["id"], inp["value"])
                                        elif target.get("type") in ("checkbox", "radio"):
                                            b.click(target["id"])
                                        else:
                                            b.fill(target["id"], inp["value"])
                                self.click(b, element)
                                popup = b.handle_popups()
                                new_obs = b.observe()
                                new_sig = screen_signature(new_obs, self.base)
                                mc.moved(element, d["action"], screen.sig, new_sig, bool(popup))
                                self.state.transitions.append({"role": role, "from": screen.sig, "to": new_sig, "via": record["element"][:80],
                                                               "action": d["action"], "popup": bool(popup)})
                                record["result"] = "new screen" if new_sig not in self.state.screens else (
                                    "same screen" if new_sig == screen.sig else "known screen")
                    errors = 0
                except Exception as exc:  # noqa: BLE001 - element vanished, timeout, navigation error
                    errors += 1
                    record["result"] = f"error: {str(exc)[:160]}"
                    if errors > 5:
                        self._go_home(b, role, home_url)
                    if errors > 15:
                        log.warning("[%s] exploration interrupted after repeated browser errors; it continues on --resume", role)
                        self.state.steps.append(record)
                        self.finish_role(role, "interrupted by repeated browser errors (continues on --resume)", steps, sweeps, done=False)
                        return
                history.append({k: record[k] for k in ("step", "action", "element", "result")})
                self.state.steps.append(record)
                if steps % 5 == 0:
                    self._save()
            # The AI-led exploration ended: open every menu entry it has not opened (deterministic, no model calls).
            sweep = mc.sweep(b, home_url)
            sweeps.append(sweep)
            if not sweep["sweep_new_screens"] or round_no == 2 or steps >= max_steps or time.monotonic() >= self.deadline:
                break
            # The sweep found new screens: one more planning round so their sub-screens (searches, details) are explored too.
            log.info("[%s] menu sweep found %d new screens; planning another exploration round", role, sweep["sweep_new_screens"])
            goals, replans, reason, same = [], max_replans - 1, "", 0
            last_sig = ""
        self.finish_role(role, reason, steps, sweeps)

    # ================================================================ phase 2: access check
    def access_check(self, b, role: str) -> None:
        targets: dict[str, str] = {}
        for s in self.state.screens.values():
            if (s.analysis or {}).get("screen_type") in ("login", "error"):
                continue
            targets.setdefault(s.url_pattern, s.sample_url)
        root = self.base.rstrip("/")
        for d in self.declared:
            pattern = url_pattern(root + d, self.base)
            if pattern not in targets and self.policy.check({"kind": "link", "text": "", "href": root + d})[0] == "allow":
                targets[pattern] = root + d
        for pattern, url in sorted(targets.items()):
            if time.monotonic() > self.deadline:
                break
            done = self.state.access.get(pattern, {}).get(role)
            if done and done.get("outcome") != "error":  # resumed run: keep verdicts already made
                continue
            reached = any(role in s.roles for s in self.state.screens.values() if s.url_pattern == pattern)
            if reached:
                self.state.access.setdefault(pattern, {})[role] = {"outcome": "allowed", "evidence": "reached by exploration", "via": "crawl"}
                continue
            try:
                b.goto(url)
                b.close_popup()
                obs = b.observe()
                page, _, _ = condense(obs, self.base)
                verdict = self.judge.judge(role, pattern, url_pattern(obs["url"], self.base), pattern, obs, page)
                if verdict["outcome"] == "allowed":
                    shot = self.out / "screenshots" / role / f"direct_{hashlib.sha1(pattern.encode()).hexdigest()[:10]}.png"
                    b.screenshot(shot)
                    verdict["screenshot"] = str(shot.relative_to(self.out))
                if obs.get("has_password"):
                    spec = self.cfg["roles"][role]
                    self.login_agent.login(b, role, spec.get("username", ""), role_password(spec))
            except BudgetExceeded:
                raise
            except Exception as exc:  # noqa: BLE001
                verdict = {"outcome": "error", "evidence": str(exc)[:200]}
            self.state.access.setdefault(pattern, {})[role] = {**verdict, "via": "direct"}
        role_errors = any((v.get(role) or {}).get("outcome") == "error" for v in self.state.access.values())
        if time.monotonic() <= self.deadline and not role_errors:  # verdicts that failed are re-checked on --resume
            self.state.access_done = sorted(set(self.state.access_done or []) | {role})
        self._save()

    # ================================================================ phase 3: validation probing (opt-in)
    def probe(self, b, role: str) -> None:
        max_cases = int(self.cfg["limits"]["max_probe_cases_per_form"])
        for s in list(self.state.screens.values()):
            if s.first_role != role or (s.analysis or {}).get("screen_type") not in ("form_create", "form_edit", "search"):
                continue
            try:
                b.goto(s.sample_url)
                obs = b.observe()
                page, clickable, fillable = condense(obs, self.base)
                elements = {e["id"]: e for e in obs["elements"]}
                buttons = [i for i in clickable if elements[i]["kind"] == "button"]
                cases = self.prober.design(page, fillable, buttons, max_cases)["cases"]
            except Exception as exc:  # noqa: BLE001
                self.state.errors.append({"role": role, "phase": "probe", "screen": s.sig, "error": str(exc)[:200]})
                continue
            for case in cases[:max_cases]:
                try:
                    b.goto(s.sample_url)
                    obs = b.observe()
                    elements = {e["id"]: e for e in obs["elements"]}
                    submit = elements.get(case["submit_element_id"])
                    if not submit or not self._allowed(role, s, obs, submit)[0]:
                        continue
                    for inp in case["inputs"]:
                        target = elements.get(inp["element_id"])
                        if target and target["kind"] == "field" and not target.get("readonly"):
                            (b.select if target.get("type") == "select" else b.fill)(target["id"], inp["value"])
                    before_dialogs = len(b.dialogs)
                    b.click(submit["id"])
                    after = b.observe()
                    self.state.probes.append({"role": role, "screen": (s.analysis or {}).get("screen_name", s.title), "case": case["name"],
                                              "inputs": case["inputs"], "expectation": case["expectation"],
                                              "messages": after.get("messages", [])[:10],
                                              "dialogs": [d["text"] for d in b.dialogs[before_dialogs:]],
                                              "landed": url_pattern(after["url"], self.base)})
                except Exception as exc:  # noqa: BLE001
                    self.state.errors.append({"role": role, "phase": "probe", "case": case.get("name"), "error": str(exc)[:200]})
            self._save()

    # ================================================================ comparison & report inputs
    def matrix(self) -> list[dict]:
        rows = []
        menus = {r: set() for r in self.cfg["roles"]}
        for s in self.state.screens.values():
            for r, entry in s.roles.items():
                menus.setdefault(r, set()).update(entry.get("menu_links", []))
        for s in sorted(self.state.screens.values(), key=lambda x: x.url_pattern):
            name = (s.analysis or {}).get("screen_name", s.title)
            row = {"screen": name, "url": s.url_pattern, "module": (s.analysis or {}).get("business_module", ""),
                   "type": (s.analysis or {}).get("screen_type", "")}
            for r in self.cfg["roles"]:
                direct = self.state.access.get(s.url_pattern, {}).get(r, {})
                row[r] = {"crawl": r in s.roles, "direct": direct.get("outcome", ""),
                          "actions": s.roles.get(r, {}).get("actions_visible", [])[:25],
                          "blocked": sorted({x["element"] for x in self.state.blocked if x["role"] == r and x["screen"] == s.sig})[:20]}
            rows.append(row)
        for pattern, by_role in self.state.access.items():
            if not any(s.url_pattern == pattern for s in self.state.screens.values()):
                rows.append({"screen": "(declared, not reached by exploration)", "url": pattern, "module": "", "type": "",
                             **{r: {"crawl": False, "direct": by_role.get(r, {}).get("outcome", ""), "actions": [], "blocked": []}
                                for r in self.cfg["roles"]}})
        return rows

    def screen_summaries(self) -> list[dict]:
        return [{"screen": (s.analysis or {}).get("screen_name", s.title), "url": s.url_pattern, "roles": sorted(s.roles),
                 **{k: (s.analysis or {}).get(k) for k in ("purpose", "business_module", "screen_type", "visible_rules", "messages")},
                 "fields": [f["label"] or f["name"] for f in (s.analysis or {}).get("fields", [])][:30],
                 "actions": [a["label"] for a in (s.analysis or {}).get("actions", [])][:20]}
                for s in self.state.screens.values()]

    def coverage(self) -> dict:
        per_role = {r: sum(1 for s in self.state.screens.values() if r in s.roles) for r in self.cfg["roles"]}
        reached_patterns = {s.url_pattern.split("?")[0] for s in self.state.screens.values()}
        declared = [url_pattern(self.base.rstrip("/") + d, self.base).split("?")[0] for d in self.declared]
        missed = sorted({d for d in declared if d not in reached_patterns})
        return {"screens_total": len(self.state.screens), "screens_per_role": per_role,
                "declared_paths": len(declared), "declared_not_reached": missed,
                "steps": dict(Counter(s["role"] for s in self.state.steps)),
                "blocked_actions": len(self.state.blocked), "errors": len(self.state.errors),
                "llm_calls": self.llm.calls, "prompt_tokens": self.llm.prompt_tokens, "completion_tokens": self.llm.completion_tokens,
                "rate_limited_responses": self.llm.throttle.events, "rate_limit_wait_s": round(self.llm.throttle.waited_s),
                "exploration_end": self.state.explore_end,
                "stopped": self.llm.exhausted}
