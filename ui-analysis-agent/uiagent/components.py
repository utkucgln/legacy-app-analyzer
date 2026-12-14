"""Component analysis: a functional inventory of every component on every explored screen.

Deterministic part (no AI): for each screen and each role, the live page is measured with COMPONENTS_JS (all frames). The
result is normalised into components with their properties (required, limits, formats, options, defaults, states), events,
inferred behaviour (navigation, form submission, confirmations, pop-ups, field updates) and validations taken from
attributes and from the page scripts (alert/confirm messages and checks in the functions the events call). Components are
compared across roles (present, visible, enabled; menu items and grid row actions per role).

AI part: the Component Analyst explains each component and derives the screen's features. Outputs go to
<output_dir>/components: component-inventory.json/.csv, features.csv, validation-rules.csv, role-differences.csv,
component-report.html/.md and facts.json."""
from __future__ import annotations

import csv
import hashlib
import html
import json
import logging
import re
from collections import Counter, defaultdict
from urllib.parse import urljoin, urlsplit

from uiagent.agents.component_analyst import ComponentAnalyst
from uiagent.llm import BudgetExceeded
from uiagent.state import mask_text, screen_signature, url_pattern

log = logging.getLogger("uiagent.components")

FIELD_KINDS = {"text_input", "password", "textarea", "select", "listbox", "multi_select", "checkbox", "radio_group", "file"}
ACTION_KINDS = {"button", "link", "clickable"}
PROPERTY_KEYS = ("type", "required", "readonly", "maxlength", "minlength", "size", "pattern", "min", "max", "step", "placeholder",
                 "autocomplete", "autofocus", "inputmode", "accept", "transform", "align", "rows", "cols", "title", "accesskey",
                 "tabindex", "target", "src", "cls")
PAGER = re.compile(r"\d{1,3}|next|prev(?:ious)?|first|last|>>?|<<?|\u00bb|\u00ab|\.\.\.", re.I)
ACTION_WORD = re.compile(r"(view|edit|update|modify|change|delete|remove|open|select|details?|approve|reject|decline|print|"
                         r"download|upload|show|more|go|cancel|copy|history|attach|assign|release|close|reopen|submit|save|add|"
                         r"new|amend|authori[sz]e|verify|confirm|عرض|تعديل|حذف|اعتماد|رفض|طباعة|تفاصيل)\b", re.I)

# ------------------------------------------------------------------------------------------------ script analysis
_FUNC = re.compile(r"function\s+([A-Za-z_$][\w$]*)\s*\([^)]*\)\s*\{")
_FUNC_ASSIGN = re.compile(r"([A-Za-z_$][\w$.]*)\s*=\s*function\s*\([^)]*\)\s*\{")
_MSG = re.compile(r"\b(alert|confirm|prompt)\s*\(\s*(['\"])((?:\\.|(?!\2).){1,300})\2(\s*\+)?")
_ELEM = [(re.compile(r"getElementById\(\s*['\"]([\w$-]+)['\"]\s*\)"), r"\1"),
         (re.compile(r"getElementsByName\(\s*['\"]([\w$-]+)['\"]\s*\)\s*\[\s*\d+\s*\]"), r"\1"),
         (re.compile(r"(?:elements|all)\s*\[\s*['\"]([\w$-]+)['\"]\s*\]"), r"\1"),
         (re.compile(r"\$\(\s*['\"]#([\w$-]+)['\"]\s*\)\.val\(\s*\)"), r"\1.value")]
_CHECKS = [
    (re.compile(r"([\w$]+)\.value(?:\.replace\([^)]*\))?\s*={2,3}\s*(['\"])\2|([\w$]+)\.value\.length\s*={2,3}\s*0|"
                r"trim\(\s*(?:[\w$]+\.)*([\w$]+)\.value\s*\)\s*={2,3}\s*(['\"])\5"),
     lambda m: f"{m.group(1) or m.group(3) or m.group(4)} must not be empty"),
    (re.compile(r"([\w$]+)\.value\.length\s*(<=?|>=?|!=|={2,3})\s*(\d+)"), lambda m: f"{m.group(1)} length {m.group(2)} {m.group(3)}"),
    (re.compile(r"isNaN\(\s*(?:parse(?:Int|Float)\(\s*)?(?:[\w$]+\.)*([\w$]+)\.value"), lambda m: f"{m.group(1)} must be numeric"),
    (re.compile(r"/((?:\\/|[^/\n]){2,80})/[gim]*\.test\(\s*(?:[\w$]+\.)*([\w$]+)\.value"), lambda m: f"{m.group(2)} must match /{m.group(1)}/"),
    (re.compile(r"(?:parseInt|parseFloat|Number)\(\s*(?:[\w$]+\.)*([\w$]+)\.value[^)]*\)\s*(<=?|>=?)\s*([\d.]+)"),
     lambda m: f"{m.group(1)} checked {m.group(2)} {m.group(3)}"),
    (re.compile(r"if\s*\(\s*!\s*(?:[\w$]+\.)*([\w$]+)\.checked\s*\)|([\w$]+)\.checked\s*={2,3}\s*false"),
     lambda m: f"{m.group(1) or m.group(2)} must be checked"),
    (re.compile(r"([\w$]+)\.selectedIndex\s*(?:={2,3}|<=?)\s*0"), lambda m: f"{m.group(1)} requires a selection"),
]
def _q(name: str) -> str:
    """A quoted JS string literal captured in the named group `name`."""
    return rf"""(?P<{name}_q>['"])(?P<{name}>(?:\\.|(?!(?P={name}_q)).){{1,200}})(?P={name}_q)"""


_BEHAVIOURS = [
    (re.compile(r"\bconfirm\s*\(\s*" + _q("v") + r"(?P<more>\s*\+)?"), lambda m: f"asks for confirmation: \"{m.group('v')}{'…' if m.group('more') else ''}\""),
    (re.compile(r"window\.open\s*\(\s*" + _q("v")), lambda m: f"opens a pop-up window: {m.group('v')}"),
    (re.compile(r"window\.open\s*\((?!\s*['\"])"), lambda m: "opens a pop-up window"),
    (re.compile(r"show(?:Modal|Modeless)Dialog\s*\(\s*" + _q("v")), lambda m: f"opens a modal dialog: {m.group('v')}"),
    (re.compile(r"location(?:\.href)?\s*=\s*" + _q("v")), lambda m: f"navigates to {m.group('v')}"),
    (re.compile(r"location\.(?:replace|assign)\(\s*" + _q("v")), lambda m: f"navigates to {m.group('v')}"),
    (re.compile(r"\.action\s*=\s*" + _q("v")), lambda m: f"sets the form action to {m.group('v')}"),
    (re.compile(r"\.submit\s*\(\s*\)"), lambda m: "submits the form"),
    (re.compile(r"\.reset\s*\(\s*\)"), lambda m: "resets the form"),
    (re.compile(r"\.disabled\s*=\s*(?:true|false|!)"), lambda m: "enables/disables other controls"),
    (re.compile(r"\.style\.(?:display|visibility)\s*=|\.className\s*="), lambda m: "shows/hides or restyles elements"),
    (re.compile(r"(?<![=!<>])\.value\s*=(?!=)"), lambda m: "sets field values"),
    (re.compile(r"\.options\.length\s*=|\.options\.add\(|\.add\(\s*new\s+Option|\.options\[[^\]]+\]\s*=\s*new\s+Option"),
     lambda m: "fills a list (cascading)"),
    (re.compile(r"XMLHttpRequest|XMLHTTP|\$\.(?:ajax|get|post)\(|\bfetch\("), lambda m: "calls the server in the background (AJAX)"),
    (re.compile(r"history\.(?:back|go)\s*\("), lambda m: "goes back"),
    (re.compile(r"window\.print\s*\("), lambda m: "prints the page"),
    (re.compile(r"window\.close\s*\("), lambda m: "closes the window"),
    (re.compile(r"\.focus\s*\(\s*\)"), lambda m: "moves the focus"),
    (re.compile(r"toUpperCase\s*\("), lambda m: "converts input to upper case"),
    (re.compile(r"keyCode|event\.which|charCode"), lambda m: "filters or reacts to keystrokes"),
    (re.compile(r"setTimeout|setInterval"), lambda m: "uses a timer"),
    (re.compile(r"document\.cookie"), lambda m: "reads or writes cookies"),
]
_BINDING = re.compile(r"(?:getElementById\(\s*['\"]([\w$-]+)['\"]\s*\)|\b([A-Za-z_$][\w$]*))\.(on[a-z]+)\s*=\s*([A-Za-z_$][\w$]*|function)")


def _body_end(code: str, start: int) -> int:
    depth, i, n, quote = 1, start, len(code), ""
    while i < n and depth:
        ch = code[i]
        if quote:
            if ch == "\\":
                i += 2
                continue
            if ch == quote or ch == "\n":
                quote = ""
        elif ch in "'\"":
            quote = ch
        elif ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
        i += 1
    return i


def script_functions(code: str) -> dict[str, str]:
    funcs: dict[str, str] = {}
    for rx in (_FUNC, _FUNC_ASSIGN):
        for m in rx.finditer(code or ""):
            name = m.group(1).split(".")[-1]
            if name not in funcs:
                funcs[name] = code[m.end(): _body_end(code, m.end()) - 1][:8000]
    return funcs


def normalise_js(code: str) -> str:
    """Element lookups rewritten to the element's name/id, so checks read 'custId.value' whatever the lookup style."""
    code = code or ""
    for rx, rep in _ELEM:
        code = rx.sub(rep, code)
    return code


def handler_js(code: str) -> str:
    """Inline event handler source; IE 7 document mode returns it wrapped as 'function anonymous() { ... }'."""
    code = code or ""
    unwrapped = re.sub(r"^\s*function\s*[\w$]*\s*\([^)]*\)\s*\{\s*", "", code)
    if unwrapped != code:
        code = re.sub(r"\}\s*$", "", unwrapped)
    return normalise_js(code.strip())


def resolve(code: str, funcs: dict[str, str], depth: int = 3) -> tuple[str, list[str]]:
    """Handler code plus the bodies of the page functions it calls (transitively), and the called function names."""
    seen: list[str] = []
    text, frontier = normalise_js(code), [normalise_js(code)]
    for _ in range(depth):
        nxt = []
        for chunk in frontier:
            for name in re.findall(r"\b([A-Za-z_$][\w$]*)\s*\(", chunk):
                if name in funcs and name not in seen:
                    seen.append(name)
                    body = normalise_js(funcs[name])
                    nxt.append(body)
                    text += "\n" + body
        frontier = nxt
        if not frontier:
            break
    return text, seen


def behaviours(text: str) -> list[str]:
    out = []
    for rx, fmt in _BEHAVIOURS:
        m = rx.search(text)
        if m:
            out.append(fmt(m))
    return list(dict.fromkeys(out))


def validations(text: str) -> list[str]:
    out = [fmt(m) for rx, fmt in _CHECKS for m in rx.finditer(text)]
    out += [f"shows message: \"{m.group(3)}{'…' if m.group(4) else ''}\"" for m in _MSG.finditer(text) if m.group(1) == "alert"]
    return list(dict.fromkeys(out))[:25]


def script_summary(code: str, funcs: dict[str, str]) -> dict:
    """Page-level script facts: functions with their messages and checks, event bindings made in script, libraries."""
    out = {"functions": [], "bindings": []}
    for name, body in list(funcs.items())[:120]:
        text, calls = resolve(body, funcs, depth=1)
        msgs = [f"{m.group(1)}: \"{m.group(3)}{'…' if m.group(4) else ''}\"" for m in _MSG.finditer(normalise_js(body))]
        checks = [v for v in validations(normalise_js(body)) if not v.startswith("shows message")]
        beh = behaviours(normalise_js(body))
        if msgs or checks or beh or calls:
            out["functions"].append({"name": name, "messages": msgs[:15], "checks": checks[:15], "behaviour": beh[:10],
                                     "calls": [c for c in calls if c != name][:10]})
    for m in _BINDING.finditer(code or ""):
        target, event, handler = m.group(1) or m.group(2), m.group(3), m.group(4)
        if target not in ("window", "document", "this", "e", "el") or event == "onload":
            out["bindings"].append({"target": target, "event": event, "handler": handler})
    return out


# ------------------------------------------------------------------------------------------------ inventory
def _href(href: str, base: str) -> str:
    if not href or href.lower().startswith("javascript"):
        return href[:200] if href else ""
    if urlsplit(href).netloc and urlsplit(href).netloc != urlsplit(base).netloc:
        return href.split("?")[0][:200]
    return url_pattern(href, base)


def clean_label(text: str) -> str:
    return re.sub(r"[\s*:]+$", "", re.sub(r"^[\s*]+", "", text or ""))


def _props(item: dict) -> dict:
    return {k: item[k] for k in PROPERTY_KEYS if k in item and item[k] not in ("", None, False)}


def _attr_rules(c: dict) -> list[str]:
    p, rules = c["properties"], []
    label = c.get("label") or c.get("name") or c["kind"]
    if p.get("required"):
        rules.append(f"{label} is mandatory ({p['required']})")
    if p.get("maxlength"):
        rules.append(f"{label}: at most {p['maxlength']} characters")
    if p.get("minlength"):
        rules.append(f"{label}: at least {p['minlength']} characters")
    if p.get("pattern"):
        rules.append(f"{label}: format /{p['pattern']}/")
    if p.get("min") or p.get("max"):
        rules.append(f"{label}: range {p.get('min', '')}..{p.get('max', '')}")
    if p.get("type") in ("number", "email", "date", "tel", "url"):
        rules.append(f"{label}: {p['type']} input")
    if p.get("readonly"):
        rules.append(f"{label} is read-only")
    if p.get("transform") == "uppercase":
        rules.append(f"{label} is shown in upper case")
    if p.get("accept"):
        rules.append(f"{label}: accepted file types {p['accept']}")
    return rules


def build_inventory(raw: dict, base: str, mask: bool = True) -> dict:
    m = mask_text if mask else (lambda s: s)
    forms, comps, scripts = [], [], []
    keys: Counter = Counter()

    def key_for(frame: str, kind: str, ident: str) -> str:
        k = f"{frame}|{kind}|{ident}"
        keys[k] += 1
        return k if keys[k] == 1 else f"{k}#{keys[k]}"

    for f in raw.get("frames", []):
        frame = url_pattern(f.get("url", ""), base)
        code = f.get("scripts") or ""
        funcs = script_functions(code)
        summary = script_summary(code, funcs)
        if summary["functions"] or f.get("script_src"):
            scripts.append({"frame": frame, "libraries": f.get("script_src", [])[:30], **summary})
        bound = defaultdict(list)
        for b in summary["bindings"]:
            bound[b["target"]].append(f"{b['event']}={b['handler']}")

        def analyse_events(events: dict | None, extra: str = "") -> tuple[dict, list[str], list[str], list[str]]:
            ev = {k: handler_js(v)[:300] for k, v in (events or {}).items()}
            text, calls = resolve(" ;\n".join(list(ev.values()) + ([extra] if extra else [])), funcs)
            return ev, behaviours(text), validations(text), calls

        form_info = {}
        for fo in f.get("forms", []):
            ev, beh, val, calls = analyse_events({"onsubmit": fo["onsubmit"]} if fo.get("onsubmit") else None)
            action = urljoin(f.get("url", ""), fo["action"]) if fo.get("action") else f.get("url", "")
            info = {"key": key_for(frame, "form", fo.get("name") or fo.get("id") or str(fo["index"])), "frame": frame,
                    "name": fo.get("name") or fo.get("id") or f"form{fo['index']}", "method": fo.get("method", "get").upper(),
                    "action": _href(action, base), "enctype": fo.get("enctype", ""), "target": fo.get("target", ""),
                    "events": ev, "behaviour": beh, "validations": val, "calls": calls}
            forms.append(info)
            form_info[fo["index"]] = info
        items = f.get("items", [])
        has_controls = any(i["k"] in ("text_input", "textarea", "select", "listbox", "multi_select", "button", "password") and i.get("visible")
                           for i in items) or any(g.get("visible") for g in f.get("grids", []))
        menu_frame = not has_controls and sum(1 for i in items if i["k"] == "link") >= 3
        grid_rows: dict[int, dict] = defaultdict(lambda: {"actions": {}, "row_selectors": 0, "editable": []})
        radios: dict[tuple, dict] = {}
        hidden: dict[int, list[str]] = defaultdict(list)
        menu_links: list[dict] = []
        pager: list[str] = []
        links_seen: dict[tuple, dict] = {}
        for it in items:
            kind = it["k"]
            if it.get("ghead"):  # sort links and select-all boxes in a grid header row belong to the grid
                continue
            if kind == "hidden":
                if it.get("name"):
                    hidden[it.get("form", -1)].append(it["name"])
                continue
            if it.get("grid", -1) >= 0 and kind in ("link", "button", "clickable", "checkbox", "text_input", "select", "textarea"):
                g = grid_rows[it["grid"]]
                if kind in ACTION_KINDS:
                    href = str(it.get("href") or "")
                    js_href = href if href.lower().startswith("javascript") else ""
                    if href and not js_href and not str(it.get("hraw", "")).startswith("#") and not href.endswith("#"):
                        action_sig = "nav:" + _href(href, base)
                    else:
                        code = " ;".join(handler_js(v) for v in (it.get("events") or {}).values()) + js_href
                        # row-specific literals (ids, names) removed, so the same action in every row groups together
                        action_sig = ("js:" + re.sub(r"'[^']*'|\"[^\"]*\"|\d+", "#", code)[:200]) if code.strip() else "text:" + (it.get("text") or "")[:40]
                    grp = g["actions"].setdefault((action_sig, it.get("gcol", -1)),
                                                  {"texts": {}, "full": {}, "item": it, "href": js_href, "sig": action_sig})
                    text = (it.get("text") or "").strip()[:40]
                    if text and (text in grp["texts"] or len(grp["texts"]) < 200):
                        grp["texts"][text] = grp["texts"].get(text, 0) + 1
                        grp["full"][text] = grp["full"].get(text) or bool(it.get("gfull"))
                elif kind == "checkbox":
                    g["row_selectors"] += 1
                elif (it.get("name") or it.get("label")) and (it.get("name") or it.get("label")) not in g["editable"]:
                    g["editable"].append(it.get("name") or it.get("label"))
                continue
            if kind == "link" and (it.get("nav") or menu_frame):
                menu_links.append({"text": it.get("text", "")[:60], "href": _href(it.get("href", ""), base), "target": it.get("target", ""),
                                   "visible": it.get("visible", False)})
                continue
            if kind == "link" and PAGER.fullmatch((it.get("text") or "").strip()):
                pager.append(it.get("text", "").strip())
                continue
            if kind == "menu" and menu_frame:
                continue
            if kind == "radio":
                rk = (it.get("form", -1), it.get("name") or it.get("id") or "")
                grp = radios.get(rk)
                if grp is None:
                    grp = radios[rk] = {"item": it, "options": []}
                grp["options"].append({"value": it.get("value", ""), "text": it.get("label", ""), **({"selected": True} if it.get("checked") else {})})
                continue
            if kind == "link":
                lk = (it.get("text", ""), _href(it.get("href", ""), base))
                if lk in links_seen:
                    links_seen[lk]["properties"]["occurrences"] = links_seen[lk]["properties"].get("occurrences", 1) + 1
                    continue
            ident = it.get("name") or it.get("id") or it.get("label") or it.get("text") or it.get("src") or str(len(comps))
            js_href = it.get("href", "") if str(it.get("href", "")).lower().startswith("javascript") else ""
            ev, beh, val, calls = analyse_events(it.get("events"), js_href)
            for b in bound.get(it.get("id") or "", []) + bound.get(it.get("name") or "", []):
                ev.setdefault("script-bound", b)
                t2, c2 = resolve(b.split("=", 1)[1] + "()", funcs)
                beh += behaviours(t2)
                val += validations(t2)
                calls += c2
            fi = form_info.get(it.get("form", -1))
            if kind == "link" and it.get("href") and not js_href and not str(it.get("hraw", "")).startswith("#") and not it["href"].endswith("#"):
                beh = [f"navigates to {_href(it['href'], base)}" + (f" (target {it['target']})" if it.get("target") else "")] + beh
            if kind == "button" and it.get("type") in ("submit", "image") and fi:
                beh = beh + [f"submits form {fi['name']} ({fi['method']} {fi['action']})"]
                val = val + fi["validations"]
            elif kind == "button" and it.get("type") == "reset":
                beh = beh + ["resets the form"]
            c = {"key": key_for(frame, kind, ident[:60]), "frame": frame, "kind": kind,
                 "label": clean_label(it.get("label") or it.get("text") or "")[:120], "name": it.get("name", ""), "html_id": it.get("id", ""),
                 "properties": _props(it), "events": ev, "behaviour": list(dict.fromkeys(beh)), "script_validations": list(dict.fromkeys(val)),
                 "calls": list(dict.fromkeys(calls)), "form": fi["name"] if fi else "", "visible": bool(it.get("visible")),
                 "enabled": not it.get("disabled"), "readonly": bool(it.get("readonly"))}
            if kind == "checkbox":
                c["properties"]["default"] = "checked" if it.get("checked") else "unchecked"
                if it.get("value") and it["value"] != "on":
                    c["properties"]["value"] = it["value"]
            elif it.get("value") and kind not in ("password",):
                c["properties"]["default"] = m(str(it["value"]))[:40]
            if kind in ("select", "listbox", "multi_select"):
                opts = it.get("options", [])
                c["options"] = [{"value": o.get("v", ""), "text": o.get("t", ""), **({"selected": True} if o.get("s") else {}),
                                 **({"disabled": True} if o.get("d") else {})} for o in opts]
                c["properties"]["option_count"] = it.get("option_count", len(opts))
                if opts and not str(opts[0].get("v", "")).strip():
                    c["properties"]["prompt_option"] = opts[0].get("t", "")
                if it.get("groups"):
                    c["properties"]["option_groups"] = it["groups"]
            if kind in ("list", "menu"):
                c["items"] = it.get("items", [])
                c["properties"]["item_count"] = it.get("item_count", len(c["items"]))
            if kind == "frame":
                c["properties"]["src"] = _href(it.get("src", ""), base)
            c["attribute_rules"] = _attr_rules(c)
            comps.append(c)
            if kind == "link":
                links_seen[(it.get("text", ""), _href(it.get("href", ""), base))] = c
        for (form_idx, name), grp in radios.items():
            it = grp["item"]
            fi = form_info.get(form_idx)
            ev, beh, val, calls = analyse_events(it.get("events"))
            c = {"key": key_for(frame, "radio_group", name or "radio"), "frame": frame, "kind": "radio_group",
                 "label": clean_label(it.get("glabel") or name), "name": name, "html_id": "",
                 "properties": {k: v for k, v in _props(it).items() if k in ("required", "title", "accesskey", "tabindex")},
                 "options": grp["options"], "events": ev, "behaviour": beh, "script_validations": val, "calls": calls,
                 "form": fi["name"] if fi else "", "visible": bool(it.get("visible")), "enabled": not it.get("disabled"), "readonly": False}
            checked = [o["text"] or o["value"] for o in grp["options"] if o.get("selected")]
            if checked:
                c["properties"]["default"] = checked[0]
            c["attribute_rules"] = _attr_rules(c)
            comps.append(c)
        for g in f.get("grids", []):
            extra = grid_rows.get(g["index"], {"actions": {}, "row_selectors": 0, "editable": []})
            heads, align, sample = g.get("headers", []), g.get("align", []), g.get("sample", [])
            row_actions, row_behaviour = [], {}
            for grp in extra["actions"].values():
                it, action_sig = grp["item"], grp["sig"]
                col = it.get("gcol", -1)
                column = heads[col] if 0 <= col < len(heads) and heads[col] else "row"
                _, beh, _, _ = analyse_events(it.get("events"), grp["href"])
                if action_sig.startswith("nav:"):
                    beh = [f"navigates to {action_sig[4:]}"] + beh
                for text, n in (grp["texts"] or {"": 1}).items():
                    # an action repeats in every row, is an action word, or shares its cell with other actions; a text seen
                    # once that fills its cell or looks like a value is record data shown as a link (never reported verbatim)
                    data = n == 1 and not ACTION_WORD.match(text) and (grp["full"].get(text) or bool(re.search(r"\d|@", text)))
                    label = f"{column} link" if data or not text else text
                    if label not in row_actions:
                        row_actions.append(label)
                        row_behaviour[label] = beh[:4]
            numeric = [h for i, h in enumerate(heads) if (i < len(align) and align[i] == "right") or
                       (sample and i < len(sample[0]) and re.fullmatch(r"[-+(]?[\d.,\s]+%?\)?", sample[0][i] or "") and sample[0][i].strip())]
            ev, beh, _, calls = analyse_events(g.get("row_events"))
            c = {"key": key_for(frame, "data_grid", g.get("id") or g.get("caption") or ",".join(heads[:4]) or str(g["index"])),
                 "frame": frame, "kind": "data_grid", "label": g.get("caption") or g.get("summary") or ", ".join(heads[:6]),
                 "name": "", "html_id": g.get("id", ""),
                 "properties": {k: v for k, v in {"rows": g.get("rows"), "columns": g.get("cols"), "cls": g.get("cls", ""),
                                                  "footer": g.get("footer", ""), "row_selectors": extra["row_selectors"]}.items() if v},
                 "columns": heads, "numeric_columns": numeric, "sortable_columns": g.get("sortable", []),
                 "row_actions": row_actions, "row_action_behaviour": row_behaviour, "editable_columns": extra["editable"],
                 "sample_row": [m(x) for x in (sample[0] if sample else [])], "events": ev,
                 "behaviour": (["row click: " + b for b in beh]), "script_validations": [], "calls": calls, "form": "",
                 "visible": bool(g.get("visible")), "enabled": True, "readonly": False}
            c["attribute_rules"] = []
            comps.append(c)
        if pager:
            comps.append({"key": key_for(frame, "pagination", "pager"), "frame": frame, "kind": "pagination", "label": "Paging",
                          "name": "", "html_id": "", "properties": {"item_count": len(pager)}, "items": list(dict.fromkeys(pager)),
                          "events": {}, "behaviour": ["moves between result pages"], "script_validations": [], "calls": [], "form": "",
                          "visible": True, "enabled": True, "readonly": False, "attribute_rules": []})
        if menu_links:
            c = {"key": key_for(frame, "navigation_menu", "links"), "frame": frame, "kind": "navigation_menu",
                 "label": f"Menu frame {frame}" if menu_frame and f.get("path") else "Navigation", "name": "", "html_id": "",
                 "properties": {"item_count": len(menu_links)}, "items": [x["text"] for x in menu_links], "links": menu_links,
                 "events": {}, "behaviour": ["navigates to the linked screens"], "script_validations": [], "calls": [], "form": "",
                 "visible": any(x["visible"] for x in menu_links), "enabled": True, "readonly": False, "attribute_rules": []}
            comps.append(c)
        for idx, names in hidden.items():
            fi = form_info.get(idx)
            comps.append({"key": key_for(frame, "hidden_fields", fi["name"] if fi else "page"), "frame": frame, "kind": "hidden_fields",
                          "label": f"Hidden fields of {fi['name'] if fi else 'the page'}", "name": "", "html_id": "",
                          "properties": {"count": len(names)}, "items": sorted(set(names))[:60], "events": {}, "behaviour": [],
                          "script_validations": [], "calls": [], "form": fi["name"] if fi else "", "visible": False, "enabled": True,
                          "readonly": True, "attribute_rules": []})
    return {"forms": forms, "components": comps, "scripts": scripts,
            "truncated": any(f.get("truncated") for f in raw.get("frames", [])),
            "document_modes": sorted({f["document_mode"] for f in raw.get("frames", []) if f.get("document_mode")})}


def presence(inv: dict) -> dict:
    """What one role sees of each component: visible / enabled / read-only, plus menu items and grid row actions."""
    out = {}
    for c in inv["components"]:
        p = {"visible": c["visible"], "enabled": c["enabled"], "readonly": c["readonly"]}
        if c["kind"] in ("navigation_menu", "menu"):
            p["items"] = c.get("items", [])
        if c["kind"] == "data_grid":
            p["row_actions"] = c.get("row_actions", [])
        out[c["key"]] = p
    return out


def capture(orch, b, sig: str, role: str) -> None:
    """Measure the components of the current screen for this role (once per screen and role). Never breaks exploration."""
    if not orch.cfg["phases"].get("components", True):
        return
    entry = orch.state.components_raw.get(sig)
    if entry and role in entry["roles"]:
        return
    try:
        raw = b.extract_components(int(orch.cfg.get("components", {}).get("max_items_per_frame", 500)))
        inv = build_inventory(raw, orch.base, orch.cfg["safety"].get("mask_patterns_in_prompts", True))
    except Exception as exc:  # noqa: BLE001
        log.debug("component capture failed for %s: %s", sig, exc)
        return
    if entry is None:
        orch.state.components_raw[sig] = {"inventory": inv, "roles": {role: presence(inv)}}
        return
    known = {c["key"] for c in entry["inventory"]["components"]}
    entry["inventory"]["components"] += [c for c in inv["components"] if c["key"] not in known]
    known_forms = {f["key"] for f in entry["inventory"]["forms"]}
    entry["inventory"]["forms"] += [f for f in inv["forms"] if f["key"] not in known_forms]
    for c in inv["components"]:  # union of items and row actions so the inventory lists everything any role sees
        mine = next(x for x in entry["inventory"]["components"] if x["key"] == c["key"])
        for field in ("items", "row_actions"):
            if c.get(field):
                mine[field] = list(dict.fromkeys((mine.get(field) or []) + c[field]))
        if mine.get("items") and "item_count" in mine["properties"]:
            mine["properties"]["item_count"] = max(mine["properties"]["item_count"], len(mine["items"]))
    entry["roles"][role] = presence(inv)


DISPLAY_KINDS = {"data_grid", "list", "menu", "navigation_menu", "pagination", "frame", "hidden_fields"}


def availability(entry: dict, key: str, roles: list[str], kind: str = "") -> dict[str, str]:
    """Per-role state of one component: enabled / disabled / read-only (shown for display components) / hidden / absent
    (the role reached the screen but the component was not there)."""
    out = {}
    for r in roles:
        p = entry["roles"].get(r)
        if p is None:
            continue
        s = p.get(key)
        out[r] = ("absent" if s is None else "hidden" if not s["visible"] else "shown" if kind in DISPLAY_KINDS
                  else "disabled" if not s["enabled"] else "read-only" if s["readonly"] else "enabled")
    return out


def role_differences(entry: dict, comp: dict, roles: list[str]) -> list[str]:
    seen_roles = [r for r in roles if r in entry["roles"]]
    if len(seen_roles) < 2:
        return []
    diffs = []
    avail = availability(entry, comp["key"], seen_roles, comp["kind"])
    if len(set(avail.values())) > 1:
        diffs.append("; ".join(f"{r}: {v}" for r, v in avail.items()))
    for field in ("items", "row_actions"):
        per = {r: set((entry["roles"][r].get(comp["key"]) or {}).get(field) or []) for r in seen_roles}
        union = set().union(*per.values())
        for r in seen_roles:
            missing = sorted(union - per[r])
            if missing and entry["roles"][r].get(comp["key"]) is not None:
                diffs.append(f"{r} lacks {('menu items' if field == 'items' else 'row actions')}: {', '.join(missing[:12])}")
    return diffs


# ------------------------------------------------------------------------------------------------ AI phase and outputs
def _line(cid: str, c: dict, entry: dict, roles: list[str]) -> str:
    p = dict(c["properties"])
    parts = [f"{cid} | {c['kind']} '{c['label'][:80]}'" + (f" name={c['name']}" if c["name"] else "") + (f" id={c['html_id']}" if c["html_id"] else "")
             + (f" form={c['form']}" if c["form"] else "") + f" frame={c['frame']}"]
    if p:
        parts.append("props: " + ", ".join(f"{k}={v}" for k, v in p.items() if k != "cls")[:400])
    if c.get("options"):
        parts.append("options: " + "; ".join(f"{o['value']}={o['text']}" for o in c["options"][:40]) + (" ..." if len(c["options"]) > 40 else ""))
    for field in ("items", "columns", "numeric_columns", "sortable_columns", "row_actions", "editable_columns", "sample_row"):
        if c.get(field):
            parts.append(f"{field}: " + "; ".join(str(x) for x in c[field][:30]))
    if c.get("row_action_behaviour"):
        parts.append("row action behaviour: " + "; ".join(f"{k} -> {', '.join(v)}" for k, v in c["row_action_behaviour"].items())[:300])
    if c["events"]:
        parts.append("events: " + "; ".join(f"{k}={v[:160]}" for k, v in c["events"].items()))
    if c["behaviour"]:
        parts.append("behaviour: " + "; ".join(c["behaviour"]))
    rules = c.get("attribute_rules", []) + c.get("script_validations", [])
    if rules:
        parts.append("validations: " + "; ".join(rules[:15]))
    avail = availability(entry, c["key"], roles, c["kind"])
    if avail:
        parts.append("roles: " + ", ".join(f"{r}={v}" for r, v in avail.items()))
    diffs = role_differences(entry, c, roles)
    if diffs:
        parts.append("role differences: " + " | ".join(diffs))
    return " | ".join(parts)


def render(entry: dict, roles: list[str], limit: int) -> tuple[str, dict[str, str]]:
    comps = sorted(entry["inventory"]["components"], key=lambda c: (not c["visible"], c["kind"] == "hidden_fields"))[:limit]
    cids = {f"c{i + 1}": c["key"] for i, c in enumerate(comps)}
    lines = [_line(cid, c, entry, roles) for cid, c in zip(cids, comps)]
    for f in entry["inventory"]["forms"]:
        lines.append(f"FORM {f['name']} | {f['method']} {f['action']} | frame={f['frame']}"
                     + (f" | onsubmit: {f['events'].get('onsubmit', '')[:160]}" if f["events"] else "")
                     + (f" | validations: {'; '.join(f['validations'][:12])}" if f["validations"] else ""))
    for s in entry["inventory"]["scripts"]:
        for fn in s["functions"][:30]:
            lines.append(f"SCRIPT {s['frame']} function {fn['name']}: " + " | ".join(
                x for x in ("messages: " + "; ".join(fn["messages"]) if fn["messages"] else "",
                            "checks: " + "; ".join(fn["checks"]) if fn["checks"] else "",
                            "behaviour: " + "; ".join(fn["behaviour"]) if fn["behaviour"] else "",
                            "calls: " + ", ".join(fn["calls"]) if fn["calls"] else "") if x))
    if len(entry["inventory"]["components"]) > limit:
        lines.append(f"... {len(entry['inventory']['components']) - limit} more components not listed")
    return "\n".join(lines)[:30000], cids


class ComponentAnalysis:
    def __init__(self, orch) -> None:
        self.o = orch
        self.cfg = orch.cfg
        self.ccfg = orch.cfg.get("components", {})
        self.out = orch.out / "components"
        self.out.mkdir(parents=True, exist_ok=True)
        self.roles = list(self.cfg["roles"])

    def run(self) -> dict:
        self._revisit_missing()
        try:
            self._analyse()
        except BudgetExceeded as exc:
            log.warning("component analysis stopped: %s", exc)
        return self.write()

    def _screens(self) -> list:
        limit = int(self.ccfg.get("max_screens", 200))
        return sorted(self.o.state.screens.values(), key=lambda s: s.url_pattern)[:limit]

    def _revisit_missing(self) -> None:
        missing = [s for s in self._screens() if s.sig not in self.o.state.components_raw]
        if missing and self.cfg["browser"].get("navigation", "clicks") != "urls":
            # screens are measured when first reached by clicking; reopening them by URL would land elsewhere in
            # single-URL applications
            log.info("%d screens without component measurements (reached before this feature or not measurable); "
                     "not reopened by URL because browser.navigation = 'clicks'", len(missing))
            return
        by_role: dict[str, list] = defaultdict(list)
        for s in missing:
            by_role[s.first_role].append(s)
        for role, screens in by_role.items():
            def visit(b, _role, screens=screens):
                for s in screens:
                    try:
                        b.goto(s.sample_url)
                        obs = b.observe()
                        # one URL can serve several screens (GET search page vs POSTed results): accept only the same screen
                        if screen_signature(obs, self.o.base) == s.sig:
                            capture(self.o, b, s.sig, _role)
                        else:
                            log.info("component revisit: %s shows another screen now; not captured (run `ui-analyst run` "
                                     "to capture it during exploration)", s.url_pattern)
                    except Exception as exc:  # noqa: BLE001
                        log.debug("component revisit %s failed: %s", s.url_pattern, exc)
            visit.__name__ = "component_capture"
            self.o._with_browser(role, visit)

    def _analyse(self) -> None:
        analyst = ComponentAnalyst(self.o.llm, self.cfg)
        limit = int(self.ccfg.get("max_components_per_screen", 150))
        for s in self._screens():
            entry = self.o.state.components_raw.get(s.sig)
            if not entry or s.sig in self.o.state.component_analysis or not entry["inventory"]["components"]:
                continue
            a = s.analysis or {}
            screen = {"name": a.get("screen_name") or s.title, "url": s.url_pattern, "type": a.get("screen_type"), "purpose": a.get("purpose")}
            roles = [r for r in self.roles if r in entry["roles"]] or sorted(s.roles)
            text, cids = render(entry, roles, limit)
            shot = self.o.out / s.screenshot
            try:
                result = analyst.analyse(screen, text, list(cids), roles, shot)
            except BudgetExceeded:
                raise
            except RuntimeError as exc:
                log.warning("component analysis failed for %s: %s", s.url_pattern, exc)
                continue
            result["cid_keys"] = cids
            self.o.state.component_analysis[s.sig] = result
            log.info("component analysis: %s (%d components, %d features)", screen["name"], len(result.get("components", [])),
                     len(result.get("features", [])))
            self.o._save()

    # ---------------------------------------------------------------- dataset
    def dataset(self) -> list[dict]:
        screens = []
        for s in self._screens():
            entry = self.o.state.components_raw.get(s.sig)
            if not entry:
                continue
            a = s.analysis or {}
            ai = self.o.state.component_analysis.get(s.sig) or {}
            by_key = {ai["cid_keys"][x["cid"]]: x for x in ai.get("components", []) if x.get("cid") in ai.get("cid_keys", {})}
            label_of = {c["key"]: c["label"] or c["name"] or c["kind"] for c in entry["inventory"]["components"]}
            cid_label = {cid: label_of.get(key, cid) for cid, key in ai.get("cid_keys", {}).items()}

            def named(value):
                """Component ids the model used in free text, replaced by component labels."""
                if isinstance(value, list):
                    return [named(v) for v in value]
                if not isinstance(value, str) or not cid_label:
                    return value
                value = re.sub(r"\b(c\d+)\s*[\u2013-]\s*(c\d+)\b", lambda m: f"'{cid_label.get(m.group(1), m.group(1))}' to "
                               f"'{cid_label.get(m.group(2), m.group(2))}'", value)
                return re.sub(r"\b(c\d+)\b", lambda m: f"'{cid_label[m.group(1)]}'" if m.group(1) in cid_label else m.group(1), value)
            roles = [r for r in self.roles if r in entry["roles"]]
            comps = []
            for c in entry["inventory"]["components"]:
                x = by_key.get(c["key"], {})
                comps.append({**c, "availability": availability(entry, c["key"], roles, c["kind"]), "role_differences": role_differences(entry, c, roles),
                              "analysis": {k: named(x[k]) for k in ("functional_role", "description", "behaviour", "validations", "dependencies",
                                                                    "data_meaning", "target_component") if k in x}})
            features = [{**{k: named(v) for k, v in f.items() if k != "components"},
                         "components": [label_of.get(ai["cid_keys"].get(cid, ""), cid) for cid in f.get("components", [])]}
                        for f in ai.get("features", [])]
            screens.append({"screen": a.get("screen_name") or s.title, "sig": s.sig, "url": s.url_pattern, "module": a.get("business_module", ""),
                            "type": a.get("screen_type", ""), "roles": roles, "screenshot": s.screenshot,
                            "document_modes": entry["inventory"].get("document_modes", []), "truncated": entry["inventory"].get("truncated", False),
                            "forms": entry["inventory"]["forms"], "components": comps, "features": features,
                            "scripts": entry["inventory"]["scripts"], "interaction_notes": named(ai.get("interaction_notes", ""))})
        return screens

    def write(self) -> dict:
        data = self.dataset()
        (self.out / "component-inventory.json").write_text(json.dumps(data, indent=1, ensure_ascii=False), encoding="utf-8")
        roles = self.roles
        with (self.out / "component-inventory.csv").open("w", newline="", encoding="utf-8") as fh:
            w = csv.writer(fh)
            w.writerow(["screen", "url", "module", "frame", "component_key", "kind", "label", "name", "html_id", "form", "functional_role",
                        "description", "required", "readonly", "maxlength", "properties", "options_or_items", "events", "behaviour",
                        "validations", "dependencies", "data_meaning", "target_component", *[f"{r}" for r in roles], "role_differences"])
            for s in data:
                for c in s["components"]:
                    p, x = c["properties"], c["analysis"]
                    listing = c.get("options") and "; ".join(f"{o['value']}={o['text']}" for o in c["options"][:60]) or \
                        "; ".join(str(i) for i in (c.get("items") or c.get("columns") or [])[:60])
                    w.writerow([s["screen"], s["url"], s["module"], c["frame"], c["key"], c["kind"], c["label"], c["name"], c["html_id"], c["form"],
                                x.get("functional_role", ""), x.get("description", ""), p.get("required", ""), "yes" if c["readonly"] else "",
                                p.get("maxlength", ""), json.dumps({k: v for k, v in p.items() if k not in ("required", "maxlength")}, ensure_ascii=False),
                                listing, json.dumps(c["events"], ensure_ascii=False) if c["events"] else "",
                                " | ".join(c["behaviour"] + ([x["behaviour"]] if x.get("behaviour") else [])),
                                " | ".join(c["attribute_rules"] + c["script_validations"] + x.get("validations", [])),
                                x.get("dependencies", ""), x.get("data_meaning", ""), x.get("target_component", ""),
                                *[c["availability"].get(r, "") for r in roles], " | ".join(c["role_differences"])])
        with (self.out / "features.csv").open("w", newline="", encoding="utf-8") as fh:
            w = csv.writer(fh)
            w.writerow(["module", "screen", "url", "feature", "type", "description", "components", "roles", "preconditions", "business_rules"])
            for s in data:
                for f in s["features"]:
                    w.writerow([s["module"], s["screen"], s["url"], f["name"], f["type"], f["description"], "; ".join(f["components"]),
                                ", ".join(f["roles"]), f["preconditions"], " | ".join(f["business_rules"])])
        rules = self._rules(data)
        with (self.out / "validation-rules.csv").open("w", newline="", encoding="utf-8") as fh:
            w = csv.DictWriter(fh, fieldnames=["screen", "url", "component", "source", "rule"])
            w.writeheader()
            w.writerows(rules)
        diffs = [{"screen": s["screen"], "url": s["url"], "component": c["label"] or c["key"], "kind": c["kind"], "difference": d}
                 for s in data for c in s["components"] for d in c["role_differences"]]
        with (self.out / "role-differences.csv").open("w", newline="", encoding="utf-8") as fh:
            w = csv.DictWriter(fh, fieldnames=["screen", "url", "component", "kind", "difference"])
            w.writeheader()
            w.writerows(diffs)
        facts = self._facts(data, rules)
        (self.out / "facts.json").write_text(json.dumps(facts, indent=1, ensure_ascii=False), encoding="utf-8")
        (self.out / "component-report.md").write_text(self._markdown(data, rules, diffs), encoding="utf-8")
        (self.out / "component-report.html").write_text(self._html(data, rules, diffs), encoding="utf-8")
        kinds = Counter(c["kind"] for s in data for c in s["components"])
        return {"screens_inventoried": len(data), "screens_analysed": sum(1 for s in data if s["features"] or any(c["analysis"] for c in s["components"])),
                "components": sum(kinds.values()), "by_kind": dict(kinds.most_common()), "features": sum(len(s["features"]) for s in data),
                "validation_rules": len(rules), "role_differences": len(diffs), "facts": len(facts),
                "report": str(self.out / "component-report.html")}

    @staticmethod
    def _rules(data: list[dict]) -> list[dict]:
        rows, seen = [], set()
        for s in data:
            for c in s["components"]:
                for source, items in (("attribute", c["attribute_rules"]), ("script", c["script_validations"]),
                                      ("ai", c["analysis"].get("validations", []))):
                    for r in items:
                        key = (s["url"], c["key"], r)
                        if key not in seen:
                            seen.add(key)
                            rows.append({"screen": s["screen"], "url": s["url"], "component": c["label"] or c["name"] or c["kind"], "source": source, "rule": r})
            for f in s["forms"]:
                for r in f["validations"]:
                    if (s["url"], f["key"], r) not in seen:
                        seen.add((s["url"], f["key"], r))
                        rows.append({"screen": s["screen"], "url": s["url"], "component": f"form {f['name']} (on submit)", "source": "script", "rule": r})
        return rows

    @staticmethod
    def _facts(data: list[dict], rules: list[dict]) -> list[dict]:
        def fact(type_: str, statement: str, keys: list[str], confidence: str, module: str, **attrs) -> dict:
            digest = hashlib.sha1(f"{type_}|{statement}|{'|'.join(sorted(keys))}".encode("utf-8")).hexdigest()[:10]
            return {"type": type_, "statement": statement, "keys": list(dict.fromkeys(keys)),
                    "sources": [{"pillar": "ui", "artifact": "ui-agent", "locator": "components/component-inventory.json"}],
                    "confidence": confidence, "conflicts": [], "business_module": module, "attrs": attrs, "fact_id": f"UI-{type_}-{digest}"}

        facts = []
        for s in data:
            path = "path:" + re.sub(r"\.do$", "", s["url"].split("?")[0])
            for c in s["components"]:
                if c["kind"] == "hidden_fields" or not (c["visible"] or c["availability"]):
                    continue
                p = c["properties"]
                detail = ", ".join(f"{k}={v}" for k, v in p.items() if k in ("required", "maxlength", "pattern", "type", "option_count", "default"))
                text = (f"{c['kind'].replace('_', ' ').capitalize()} '{c['label'] or c['name']}' on {s['screen']}"
                        + (f" ({detail})" if detail else "") + (f": {c['analysis']['description']}" if c["analysis"].get("description") else "")
                        + (f" Behaviour: {'; '.join(c['behaviour'][:4])}." if c["behaviour"] else "")
                        + (f" Roles: {', '.join(f'{r} {v}' for r, v in c['availability'].items())}." if c["availability"] else ""))
                keys = [path] + ([f"field:{path[5:]}#{c['name']}"] if c["name"] else [])
                facts.append(fact("control", text, keys, "Confirmed", s["module"], kind=c["kind"], component=c["key"]))
            for f in s["features"]:
                facts.append(fact("control", f"Feature '{f['name']}' ({f['type']}) on {s['screen']}: {f['description']} "
                                  f"Roles: {', '.join(f['roles'])}. Components: {', '.join(f['components'][:10])}.",
                                  [path, *[f"role:{r}" for r in f["roles"]]], "Probable", s["module"], feature=True))
        for r in rules:
            path = "path:" + re.sub(r"\.do$", "", r["url"].split("?")[0])
            facts.append(fact("rule", f"{r['screen']} / {r['component']}: {r['rule']}", [path],
                              "Confirmed" if r["source"] != "ai" else "Probable", "", source=r["source"]))
        return facts

    # ---------------------------------------------------------------- reports
    def _markdown(self, data: list[dict], rules: list[dict], diffs: list[dict]) -> str:
        def esc(x) -> str:
            return str(x or "").replace("|", "\\|").replace("\n", " ")
        kinds = Counter(c["kind"] for s in data for c in s["components"])
        lines = [f"# Component and feature analysis: {self.cfg['app']['name']}", "",
                 f"{len(data)} screens, {sum(kinds.values())} components, {sum(len(s['features']) for s in data)} features, "
                 f"{len(rules)} validation rules, {len(diffs)} role differences.", "",
                 "| Component kind | Count |", "|---|---|", *[f"| {k} | {n} |" for k, n in kinds.most_common()], "",
                 "## Feature catalogue", "", "| Module | Screen | Feature | Type | Roles | Description |", "|---|---|---|---|---|---|"]
        for s in sorted(data, key=lambda x: (x["module"], x["screen"])):
            for f in s["features"]:
                lines.append(f"| {esc(s['module'])} | {esc(s['screen'])} | **{esc(f['name'])}** | {f['type']} | {esc(', '.join(f['roles']))} | {esc(f['description'])} |")
        if diffs:
            lines += ["", "## Role differences on shared screens", "", "| Screen | Component | Difference |", "|---|---|---|",
                      *[f"| {esc(d['screen'])} | {esc(d['component'])} | {esc(d['difference'])} |" for d in diffs]]
        for s in data:
            lines += ["", f"## {s['screen']}", "", f"`{s['url']}` · {s['module']} · {s['type']} · roles: {', '.join(s['roles'])}"
                      + (f" · IE document mode {', '.join(map(str, s['document_modes']))}" if s["document_modes"] else ""), ""]
            if s["features"]:
                lines += ["Features:", *[f"- **{f['name']}** ({f['type']}; {', '.join(f['roles'])}): {f['description']}"
                                         + (f" Rules: {'; '.join(f['business_rules'])}" if f["business_rules"] else "") for f in s["features"]], ""]
            lines += ["| Component | Kind | Role | Properties | Behaviour | Validations | Roles |", "|---|---|---|---|---|---|---|"]
            for c in s["components"]:
                if c["kind"] == "hidden_fields":
                    continue
                props = ", ".join(f"{k}={v}" for k, v in c["properties"].items() if k != "cls")
                if c.get("options"):
                    props += f"; options: {', '.join(o['text'] for o in c['options'][:10])}"
                if c.get("columns"):
                    props += f"; columns: {', '.join(c['columns'][:10])}; row actions: {', '.join(c.get('row_actions', []))}"
                if c.get("items"):
                    props += f"; items: {', '.join(c['items'][:12])}"
                lines.append(f"| **{esc(c['label'] or c['name'])}**{(' — ' + esc(c['analysis'].get('description'))) if c['analysis'].get('description') else ''} "
                             f"| {c['kind']} | {c['analysis'].get('functional_role', '')} | {esc(props)} "
                             f"| {esc('; '.join(c['behaviour'] + ([c['analysis']['behaviour']] if c['analysis'].get('behaviour') else [])))} "
                             f"| {esc('; '.join(c['attribute_rules'] + c['script_validations'] + c['analysis'].get('validations', [])))} "
                             f"| {esc(', '.join(f'{r}: {v}' for r, v in c['availability'].items()))} |")
        return "\n".join(lines) + "\n"

    def _html(self, data: list[dict], rules: list[dict], diffs: list[dict]) -> str:
        e = html.escape
        kinds = Counter(c["kind"] for s in data for c in s["components"])
        css = ("body{font-family:Segoe UI,Arial,sans-serif;margin:24px;color:#222}table{border-collapse:collapse;margin:8px 0}"
               "td,th{border:1px solid #ccc;padding:4px 8px;font-size:13px;vertical-align:top;text-align:left}th{background:#305496;color:#fff}"
               "h1{color:#203864}.card{border:1px solid #ddd;padding:12px;margin:14px 0}.muted{color:#666;font-size:12px}"
               ".enabled{background:#c6efce}.disabled,.read-only{background:#ffeb9c}.absent,.hidden{background:#f8cbad}code{font-size:12px}"
               "details summary{cursor:pointer;font-weight:600;margin-top:6px}")
        p = [f"<!doctype html><html><head><meta charset='utf-8'><title>Components - {e(self.cfg['app']['name'])}</title><style>{css}</style></head><body>",
             f"<h1>Component and feature analysis: {e(self.cfg['app']['name'])}</h1>",
             f"<p>{len(data)} screens · {sum(kinds.values())} components · {sum(len(s['features']) for s in data)} features · "
             f"{len(rules)} validation rules · {len(diffs)} role differences. Datasets: <code>component-inventory.csv/.json</code>, "
             "<code>features.csv</code>, <code>validation-rules.csv</code>, <code>role-differences.csv</code>.</p>",
             "<table><tr><th>Component kind</th><th>Count</th></tr>" + "".join(f"<tr><td>{e(k)}</td><td>{n}</td></tr>" for k, n in kinds.most_common()) + "</table>",
             "<h2>Feature catalogue</h2><table><tr><th>Module</th><th>Screen</th><th>Feature</th><th>Type</th><th>Roles</th><th>Description</th><th>Business rules</th></tr>"]
        for s in sorted(data, key=lambda x: (x["module"], x["screen"])):
            for f in s["features"]:
                p.append(f"<tr><td>{e(s['module'])}</td><td>{e(s['screen'])}</td><td><b>{e(f['name'])}</b></td><td>{e(f['type'])}</td>"
                         f"<td>{e(', '.join(f['roles']))}</td><td>{e(f['description'])}</td><td>{e('; '.join(f['business_rules']))}</td></tr>")
        p.append("</table>")
        if diffs:
            p.append("<h2>Role differences on shared screens</h2><table><tr><th>Screen</th><th>Component</th><th>Difference</th></tr>"
                     + "".join(f"<tr><td>{e(d['screen'])}</td><td>{e(d['component'])}</td><td>{e(d['difference'])}</td></tr>" for d in diffs) + "</table>")
        p.append("<h2>Screens</h2>")
        for s in data:
            p.append(f"<div class='card'><h3>{e(s['screen'])}</h3><p class='muted'><code>{e(s['url'])}</code> · {e(s['module'])} · {e(s['type'])} · "
                     f"roles: {e(', '.join(s['roles']))}" + (f" · IE document mode {e(', '.join(map(str, s['document_modes'])))}" if s["document_modes"] else "")
                     + (" · inventory truncated" if s["truncated"] else "") + "</p>")
            if s["features"]:
                p.append("<ul>" + "".join(f"<li><b>{e(f['name'])}</b> ({e(f['type'])}; {e(', '.join(f['roles']))}): {e(f['description'])}"
                                          + (f"<br><span class='muted'>Components: {e(', '.join(f['components']))}"
                                             + (f" · Preconditions: {e(f['preconditions'])}" if f['preconditions'] else "") + "</span>") + "</li>"
                                          for f in s["features"]) + "</ul>")
            p.append("<table><tr><th>Component</th><th>Kind / role</th><th>Properties</th><th>Behaviour</th><th>Validations</th><th>Dependencies / data</th>"
                     + "".join(f"<th>{e(r)}</th>" for r in s["roles"]) + "</tr>")
            for c in s["components"]:
                a = c["analysis"]
                props = "<br>".join(f"{e(k)}: {e(str(v))}" for k, v in c["properties"].items() if k != "cls")
                if c.get("options"):
                    props += "<br><details><summary>options ({})</summary>{}</details>".format(
                        len(c["options"]), "<br>".join(e(f"{o['value']} = {o['text']}") for o in c["options"][:100]))
                for field, title in (("columns", "columns"), ("numeric_columns", "numeric"), ("sortable_columns", "sortable"),
                                     ("row_actions", "row actions"), ("editable_columns", "editable"), ("items", "items")):
                    if c.get(field):
                        props += f"<br><b>{title}:</b> {e(', '.join(map(str, c[field][:40])))}"
                events = "<br>".join(f"<code>{e(k)}={e(v[:120])}</code>" for k, v in c["events"].items())
                beh = "<br>".join(e(b) for b in c["behaviour"]) + (f"<br><i>{e(a['behaviour'])}</i>" if a.get("behaviour") else "")
                val = "<br>".join(e(v) for v in c["attribute_rules"] + c["script_validations"]) + \
                    "".join(f"<br><i>{e(v)}</i>" for v in a.get("validations", []))
                dep = "<br>".join(x for x in (e(a.get("dependencies", "")), e(a.get("data_meaning", "")),
                                              f"<b>target:</b> {e(a['target_component'])}" if a.get("target_component") else "") if x)
                p.append(f"<tr><td><b>{e(c['label'] or c['name'] or c['kind'])}</b>" + (f"<br><span class='muted'>{e(a['description'])}</span>" if a.get("description") else "")
                         + (f"<br><code>{e(c['name'])}</code>" if c["name"] else "") + f"</td><td>{e(c['kind'])}<br>{e(a.get('functional_role', ''))}</td>"
                         f"<td>{props}</td><td>{beh}{('<br>' + events) if events else ''}</td><td>{val}</td><td>{dep}</td>"
                         + "".join(f"<td class='{e(c['availability'].get(r, ''))}'>{e(c['availability'].get(r, ''))}</td>" for r in s["roles"]) + "</tr>")
            p.append("</table>")
            fns = [fn for sc in s["scripts"] for fn in sc["functions"] if fn["messages"] or fn["checks"]]
            if fns:
                p.append("<details><summary>Script functions with validations and messages</summary><table><tr><th>Function</th><th>Checks</th><th>Messages</th></tr>"
                         + "".join(f"<tr><td><code>{e(fn['name'])}</code></td><td>{e('; '.join(fn['checks']))}</td><td>{e('; '.join(fn['messages']))}</td></tr>" for fn in fns)
                         + "</table></details>")
            if s["interaction_notes"]:
                p.append(f"<p class='muted'>{e(s['interaction_notes'])}</p>")
            p.append("</div>")
        p.append("<p class='muted'>Italic text is AI interpretation; everything else is measured in the live pages and their scripts.</p></body></html>")
        return "".join(p)
