"""Browser abstraction shared by the IE engines (Edge IE mode, IE 11 desktop; Selenium) and the Edge engine (Playwright)."""
from __future__ import annotations

import re
from abc import ABC, abstractmethod
from pathlib import Path

# ES3-only so it runs in IE5/7/8 document modes inside Edge IE mode: no querySelector, map/filter, JSON or arrow functions.
OBSERVE_JS = r"""
function (prefix) {
  var out = {title: '' + (document.title || ''), url: '' + location.href, headings: [], messages: [], elements: [], tables: [],
             forms: [], text: '', has_password: false, frames: 0, active: []};
  var n = 0, i, j, el;
  function clean(s) { return ('' + (s || '')).replace(/\s+/g, ' ').replace(/^\s+|\s+$/g, ''); }
  function txt(e) { var t = e.innerText; if (t === undefined || t === null) { t = e.textContent; } if (!t) { t = e.value || e.title || e.alt || ''; } return clean(t).substring(0, 120); }
  function vis(e) { return !!(e.offsetWidth || e.offsetHeight); }
  function attr(e, a) { var v = null; try { v = e.getAttribute(a); } catch (x) {} return v === null || v === undefined ? '' : '' + v; }
  // Navigation container: nav element, or a class/id token naming a menu, navigation, side/top bar or tab strip. Tab content
  // panes and record/context action menus hold the record's own actions and do not count.
  function navLike(e) {
    var p = e, d = 0, k;
    while (p && d < 10) {
      var tn = (p.tagName || '').toLowerCase();
      if (tn == 'nav') { return true; }
      var toks = ((p.id || '') + ' ' + (typeof p.className == 'string' ? p.className : '')).toLowerCase().split(/\s+/);
      for (k = 0; k < toks.length; k++) {
        var tk = toks[k];
        if (!tk || /context|action|row|record|content|pane|panel|body/.test(tk)) { continue; }
        if (/menu|nav|sidebar|topbar/.test(tk) || /^tabs?([_-]?(strip|bar|list|set|header|head))?$/.test(tk)) { return true; }
      }
      p = p.parentNode; d++;
    }
    return false;
  }
  // Record actions (links in data grids: a header row, or the same link text repeated on several rows) are never menu entries.
  function inGrid(e) {
    var p = e.parentNode, d = 0, tr = null, c, r;
    while (p && d < 12) {
      var tn = (p.tagName || '').toLowerCase();
      if (tn == 'tr' && !tr) { tr = p; }
      if (tn == 'table') {
        var rows = p.rows;
        if (!rows || rows.length < 2) { return false; }
        if (tr) { for (c = 0; c < tr.cells.length; c++) { if ((tr.cells[c].tagName || '').toLowerCase() == 'th') { return false; } } }
        for (r = 0; r < rows.length && r < 3; r++) {
          for (c = 0; c < rows[r].cells.length; c++) { if ((rows[r].cells[c].tagName || '').toLowerCase() == 'th') { return true; } }
        }
        if ((e.tagName || '').toLowerCase() != 'a' || rows.length < 3) { return false; }
        if (!p.uiaRepeat) {
          var seenT = {}, rep = {}, as = p.getElementsByTagName('a');
          for (c = 0; c < as.length && c < 400; c++) { var at = '#' + txt(as[c]); if (seenT[at]) { rep[at] = true; } seenT[at] = true; }
          try { p.uiaRepeat = rep; } catch (x) { return !!rep['#' + txt(e)]; }
        }
        return !!p.uiaRepeat['#' + txt(e)];
      }
      p = p.parentNode; d++;
    }
    return false;
  }
  // Hover menus: an ancestor (below body) opens a sub-menu on mouse-over. Handlers that only highlight, swap an image or set
  // the status bar text are not menus.
  function hoverMenu(e) {
    var p = e.parentNode, d = 0, h;
    while (p && p.getAttribute && d < 8) {
      var ptn = (p.tagName || '').toLowerCase();
      if (ptn == 'body' || ptn == 'html') { return false; }
      h = attr(p, 'onmouseover') || attr(p, 'onmouseenter');
      if (h && !/status\s*=|swapimage|\.src\s*=|this\.(style|classname|bgcolor)|highlight/i.test(h)) { return true; }
      p = p.parentNode; d++;
    }
    return false;
  }
  function formIndex(e) { var f = e.form; if (!f) { return -1; } for (var k = 0; k < document.forms.length; k++) { if (document.forms[k] == f) { return k; } } return -1; }
  function labelFor(e) {
    var lbls = document.getElementsByTagName('label'), k;
    if (e.id) { for (k = 0; k < lbls.length; k++) { if (lbls[k].htmlFor == e.id) { return txt(lbls[k]); } } }
    var p = e.parentNode;
    while (p && p.tagName && p.tagName.toLowerCase() != 'td' && p.tagName.toLowerCase() != 'label' && p.tagName.toLowerCase() != 'body') { p = p.parentNode; }
    if (p && p.tagName && p.tagName.toLowerCase() == 'label') { return txt(p); }
    if (p && p.tagName && p.tagName.toLowerCase() == 'td') {
      var prev = p.previousSibling;
      while (prev && prev.nodeType != 1) { prev = prev.previousSibling; }
      if (prev) { return txt(prev); }
    }
    return attr(e, 'placeholder') || attr(e, 'title');
  }
  function add(e, kind, info) {
    n++; var id = prefix + 'e' + n;
    try { e.setAttribute('data-uia', id); } catch (x) {}
    info.id = id; info.kind = kind; info.tag = (e.tagName || '').toLowerCase(); info.visible = vis(e); info.nav = navLike(e);
    info.form = formIndex(e); info.disabled = !!e.disabled;
    if (kind == 'link' || kind == 'clickable' || kind == 'hover') { info.grid = inGrid(e); info.hm = hoverMenu(e); }
    out.elements.push(info);
  }
  var links = document.getElementsByTagName('a');
  for (i = 0; i < links.length && n < 600; i++) {
    el = links[i]; var href = attr(el, 'href'), oc = attr(el, 'onclick') || attr(el, 'onmousedown');
    if (!href && !oc) { continue; }
    add(el, 'link', {text: txt(el) || attr(el, 'title'), href: href ? '' + el.href : '', onclick: oc.substring(0, 160), target: attr(el, 'target')});
  }
  var areas0 = document.getElementsByTagName('area');  // image-map menus
  for (i = 0; i < areas0.length && n < 650; i++) {
    el = areas0[i]; var ah = attr(el, 'href'), ao = attr(el, 'onclick');
    if (!ah && !ao) { continue; }
    add(el, 'link', {text: attr(el, 'alt') || attr(el, 'title'), href: ah ? '' + el.href : '', onclick: ao.substring(0, 160), target: attr(el, 'target')});
    out.elements[out.elements.length - 1].visible = true;
  }
  var inputs = document.getElementsByTagName('input');
  for (i = 0; i < inputs.length && n < 900; i++) {
    el = inputs[i]; var t = (attr(el, 'type') || 'text').toLowerCase();
    if (t == 'submit' || t == 'button' || t == 'image' || t == 'reset') {
      add(el, 'button', {text: clean(el.value || attr(el, 'alt') || attr(el, 'title')), name: attr(el, 'name'), type: t, onclick: attr(el, 'onclick').substring(0, 160)});
    } else if (t == 'hidden') {
      add(el, 'hidden', {name: attr(el, 'name'), type: t});
    } else {
      if (t == 'password') { out.has_password = out.has_password || vis(el); }
      add(el, 'field', {name: attr(el, 'name'), type: t, label: labelFor(el), value: t == 'password' ? '' : clean(el.value).substring(0, 60),
                        checked: !!el.checked, readonly: !!el.readOnly, maxlength: el.maxLength > 0 && el.maxLength < 100000 ? el.maxLength : null});
    }
  }
  var selects = document.getElementsByTagName('select');
  for (i = 0; i < selects.length && n < 1000; i++) {
    el = selects[i]; var opts = [];
    for (j = 0; j < el.options.length && j < 40; j++) { opts.push({value: '' + el.options[j].value, text: clean(el.options[j].text).substring(0, 60)}); }
    add(el, 'field', {name: attr(el, 'name'), type: 'select', label: labelFor(el), value: el.selectedIndex >= 0 && el.options.length ? clean(el.options[el.selectedIndex].text) : '', options: opts});
  }
  var areas = document.getElementsByTagName('textarea');
  for (i = 0; i < areas.length; i++) { el = areas[i]; add(el, 'field', {name: attr(el, 'name'), type: 'textarea', label: labelFor(el), value: clean(el.value).substring(0, 60)}); }
  var buttons = document.getElementsByTagName('button');
  for (i = 0; i < buttons.length; i++) { el = buttons[i]; add(el, 'button', {text: txt(el), name: attr(el, 'name'), type: (attr(el, 'type') || 'submit').toLowerCase(), onclick: attr(el, 'onclick').substring(0, 160)}); }
  var tags = ['td', 'div', 'span', 'img', 'li', 'tr', 'th'], hovers = 0;
  for (j = 0; j < tags.length; j++) {
    var col = document.getElementsByTagName(tags[j]);
    for (i = 0; i < col.length && n < 1200; i++) {
      el = col[i]; var c = attr(el, 'onclick') || attr(el, 'onmousedown') || attr(el, 'ondblclick'), rl = attr(el, 'role').toLowerCase();
      if (c || rl == 'menuitem' || rl == 'tab' || rl == 'treeitem' || rl == 'link' || rl == 'button') {
        add(el, 'clickable', {text: txt(el) || attr(el, 'alt') || attr(el, 'title'), onclick: c.substring(0, 160)});
      } else if ((attr(el, 'onmouseover') || attr(el, 'onmouseenter')) && hovers < 80) {
        hovers++;
        add(el, 'hover', {text: (txt(el) || attr(el, 'alt') || attr(el, 'title')).substring(0, 60), onclick: ''});
      }
    }
  }
  // Selected tab / highlighted menu entry: tells apart screens that share URL, headings and fields (tabs, same-layout reports).
  var actRe = /(^|[\s_-])(active|selected|current)($|[\s_-])/i, atags = ['a', 'li', 'td', 'span', 'div', 'th'];
  for (j = 0; j < atags.length && out.active.length < 4; j++) {
    var ac = document.getElementsByTagName(atags[j]);
    for (i = 0; i < ac.length && i < 4000 && out.active.length < 4; i++) {
      el = ac[i];
      var aria = attr(el, 'aria-selected') == 'true' || (attr(el, 'aria-current') && attr(el, 'aria-current') != 'false');
      if (!aria && !actRe.test('' + (el.className || ''))) { continue; }
      var arl = attr(el, 'role').toLowerCase(), alinks = atags[j] == 'a' ? 1 : el.getElementsByTagName('a').length;
      if (!(atags[j] == 'a' || attr(el, 'onclick') || arl == 'tab' || arl == 'menuitem' || arl == 'treeitem' || (alinks > 0 && alinks < 3))) { continue; }
      var atx = txt(el);
      if (atx && atx.length <= 40 && !inGrid(el)) {
        var dup = false; for (var q = 0; q < out.active.length; q++) { if (out.active[q] == atx) { dup = true; } }
        if (!dup) { out.active.push(atx); }
      }
    }
  }
  for (i = 0; i < document.forms.length; i++) {
    var f = document.forms[i];
    out.forms.push({index: i, name: attr(f, 'name') || attr(f, 'id'), action: '' + (f.action || ''), method: (attr(f, 'method') || 'get').toLowerCase()});
  }
  var hs = ['h1', 'h2', 'h3', 'legend', 'caption'];
  for (j = 0; j < hs.length; j++) { var hc = document.getElementsByTagName(hs[j]); for (i = 0; i < hc.length && i < 10; i++) { var ht = txt(hc[i]); if (ht) { out.headings.push(ht); } } }
  var mt = ['div', 'span', 'td', 'li', 'p', 'font', 'b'];
  for (j = 0; j < mt.length && out.messages.length < 20; j++) {
    var mc = document.getElementsByTagName(mt[j]);
    for (i = 0; i < mc.length && i < 3000 && out.messages.length < 20; i++) {
      el = mc[i]; var cls = ((el.className || '') + ' ' + (el.id || '')).toLowerCase(), color = (attr(el, 'color') || '').toLowerCase();
      if ((/error|message|msg|alert|warn|info|success|notice|valid/.test(cls) || color == 'red' || color == '#ff0000') && vis(el)) {
        var m = txt(el); if (m && m.length > 2) { out.messages.push(m); }
      }
    }
  }
  var tables = document.getElementsByTagName('table');
  for (i = 0; i < tables.length && out.tables.length < 12; i++) {
    var tb = tables[i], rows = tb.rows; if (!rows || rows.length < 2) { continue; }
    var head = [], ths = tb.getElementsByTagName('th');
    for (j = 0; j < ths.length && j < 30; j++) { head.push(txt(ths[j])); }
    var sample = [];
    for (j = (ths.length ? 1 : 0); j < rows.length && sample.length < 3; j++) {
      var cells = rows[j].cells, r = [];
      for (var k = 0; k < cells.length && k < 12; k++) { r.push(txt(cells[k]).substring(0, 40)); }
      if (r.length > 1) { sample.push(r); }
    }
    if (head.length || sample.length) { out.tables.push({headers: head, rows: rows.length, sample: sample}); }
  }
  out.frames = window.frames ? window.frames.length : 0;
  var body = document.body;
  out.text = body ? clean(body.innerText || body.textContent || '').substring(0, 3000) : '';
  return out;
}
"""

FRAME_ID = re.compile(r"^f([\d.]+)\.(e\d+)$")

# Fires mouse-over on an element (mode 'self') or on its ancestors that own a mouse-over handler (mode 'reveal': opens the
# hover/drop-down menu that contains a hidden menu entry). ES3, works in IE document modes 5-11 and in Chromium.
HOVER_JS = r"""
function (arg) {
  var all = document.getElementsByTagName('*'), el = null, i;
  for (i = 0; i < all.length; i++) { if (all[i].getAttribute && all[i].getAttribute('data-uia') == arg.id) { el = all[i]; break; } }
  if (!el) { return false; }
  var chain = [];
  if (arg.mode == 'self') { chain.push(el); } else {
    var p = el.parentNode, d = 0;
    while (p && p.getAttribute && d < 10) {
      if (p.getAttribute('onmouseover') || p.getAttribute('onmouseenter')) { chain.unshift(p); }
      p = p.parentNode; d++;
    }
  }
  function fire(t, name) {
    try {
      if (document.createEvent) {
        var ev = document.createEvent('MouseEvents');
        ev.initMouseEvent(name, name != 'mouseenter', true, window, 0, 0, 0, 0, 0, false, false, false, false, 0, null);
        t.dispatchEvent(ev);
      } else if (t.fireEvent) { t.fireEvent('on' + name); }
    } catch (x) {}
  }
  for (i = 0; i < chain.length; i++) { fire(chain[i], 'mouseover'); fire(chain[i], 'mouseenter'); }
  return chain.length > 0;
}
"""


def split_element_id(element_id: str) -> tuple[list[int], str]:
    m = FRAME_ID.match(element_id)
    if not m:
        return [], element_id
    return [int(x) for x in m.group(1).split(".")], m.group(2)


class Browser(ABC):
    """Engine-independent operations used by the Executor agent."""

    engine = "base"
    dialogs: list[dict]

    @abstractmethod
    def start(self) -> None: ...

    @abstractmethod
    def stop(self) -> None: ...

    @abstractmethod
    def goto(self, url: str) -> None: ...

    @abstractmethod
    def current_url(self) -> str: ...

    @abstractmethod
    def observe_frame(self, path: list[int]) -> dict | None: ...

    @abstractmethod
    def frame_count(self, path: list[int]) -> int: ...

    @abstractmethod
    def click(self, element_id: str, script: bool = False) -> None:
        """Click; script=True clicks through JavaScript without moving the mouse (hidden or hover-menu entries)."""

    def hover(self, element_id: str) -> bool:
        """Mouse-over the element (opens a hover menu)."""
        path, _ = split_element_id(element_id)
        return bool(self.eval_frame(path, HOVER_JS, {"id": element_id, "mode": "self"}))

    def reveal(self, element_id: str) -> bool:
        """Open the hover menus that contain the element, so a hidden menu entry can be clicked."""
        path, _ = split_element_id(element_id)
        return bool(self.eval_frame(path, HOVER_JS, {"id": element_id, "mode": "reveal"}))

    @abstractmethod
    def fill(self, element_id: str, value: str) -> None: ...

    @abstractmethod
    def select(self, element_id: str, value: str) -> None: ...

    @abstractmethod
    def screenshot(self, path: Path) -> None: ...

    @abstractmethod
    def back(self) -> None: ...

    @abstractmethod
    def session_ids(self) -> list[str]: ...

    @abstractmethod
    def handle_popups(self) -> str | None:
        """Switch to a newly opened window if any; returns its URL."""

    @abstractmethod
    def close_popup(self) -> bool: ...

    @abstractmethod
    def eval_frame(self, path: list[int], source: str, arg) -> dict | None:
        """Run `source` (a JS function expression) with `arg` in the frame at `path`."""

    def extract_design(self) -> dict:
        """Design extract of the top document and up to two frame levels (framesets are common in legacy apps)."""
        from uiagent.browser.design_js import DESIGN_JS

        parts = []
        for path in [[]] + [[i] for i in range(min(self.frame_count([]), 8))]:
            got = self.eval_frame(path, DESIGN_JS, {})
            if got:
                parts.append(got)
            if path:
                for j in range(min(self.frame_count(path), 6)):
                    sub = self.eval_frame(path + [j], DESIGN_JS, {})
                    if sub:
                        parts.append(sub)
        return {"frames": parts}

    def extract_components(self, max_items: int = 500) -> dict:
        """Component extract of the top document and up to two frame levels; each part carries its frame path."""
        from uiagent.browser.components_js import COMPONENTS_JS

        parts = []
        for path in [[]] + [[i] for i in range(min(self.frame_count([]), 8))]:
            got = self.eval_frame(path, COMPONENTS_JS, {"max": max_items})
            if got:
                parts.append({"path": path, **got})
            if path:
                for j in range(min(self.frame_count(path), 6)):
                    sub = self.eval_frame(path + [j], COMPONENTS_JS, {"max": max_items})
                    if sub:
                        parts.append({"path": path + [j], **sub})
        return {"frames": parts}

    def observe(self) -> dict:
        """Merge the top document and up to two levels of frames into one observation."""
        top = self.observe_frame([]) or {"title": "", "url": self.current_url(), "headings": [], "messages": [], "elements": [],
                                         "tables": [], "forms": [], "text": "", "has_password": False}
        frames: list[dict] = []
        for i in range(min(self.frame_count([]), 8)):
            sub = self.observe_frame([i])
            if sub:
                frames.append({"path": [i], **sub})
                for j in range(min(self.frame_count([i]), 6)):
                    sub2 = self.observe_frame([i, j])
                    if sub2:
                        frames.append({"path": [i, j], **sub2})
        merged = dict(top)
        merged["active"] = list(top.get("active") or [])
        merged["frame_urls"] = [f["url"] for f in frames]
        for f in frames:
            merged["elements"] += f["elements"]
            merged["headings"] += f["headings"]
            merged["messages"] += f["messages"]
            merged["tables"] += f["tables"]
            merged["active"] += f.get("active") or []
            merged["has_password"] = merged["has_password"] or f["has_password"]
            merged["text"] = (merged["text"] + " | " + f["text"])[:5000]
        return merged

    @staticmethod
    def frame_prefix(path: list[int]) -> str:
        return "f" + ".".join(str(p) for p in path) + "." if path else ""


def create(cfg: dict) -> Browser:
    engine = cfg["browser"]["engine"]
    cfg["browser"].setdefault("initial_url", cfg["app"].get("login_url") or cfg["app"]["base_url"])
    if engine in ("ie", "ie11"):
        from uiagent.browser.iemode import IEModeBrowser

        return IEModeBrowser(cfg["browser"], standalone=engine == "ie11")
    from uiagent.browser.edge import EdgeBrowser

    return EdgeBrowser(cfg["browser"])
