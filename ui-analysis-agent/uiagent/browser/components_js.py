"""In-page component extractor: every interactive and data component of a document with its functional properties.

ES3 only (IE5-11 document modes in Edge IE mode and IE 11): no JSON, forEach, indexOf on arrays, querySelector, trim or
trailing commas. Read-only: the page is not modified. Values are truncated here and masked in Python; passwords and
hidden-field values are never read."""

COMPONENTS_JS = r"""
function (opts) {
  var MAX = (opts && opts.max) || 500, out = {url: '' + location.href, title: '' + (document.title || ''), forms: [], items: [],
      grids: [], scripts: '', script_src: [], truncated: false, document_mode: document.documentMode || null};
  var i, j, k, e, EV = ['onclick', 'ondblclick', 'onchange', 'onblur', 'onfocus', 'onkeypress', 'onkeydown', 'onkeyup',
                        'onmouseover', 'onsubmit', 'onselect', 'oninput', 'onpropertychange'];
  function clean(s) { return ('' + (s === null || s === undefined ? '' : s)).replace(/\s+/g, ' ').replace(/^\s+|\s+$/g, ''); }
  function txt(e) { var t = null; try { t = e.innerText; } catch (x) {} if (t === undefined || t === null) { t = e.textContent; } return clean(t).substring(0, 120); }
  function attr(e, a) { var v = null; try { v = e.getAttribute(a); } catch (x) {} return v === null || v === undefined ? '' : '' + v; }
  function rawAttr(e, a) {
    var v = '';
    try { var n = e.getAttributeNode ? e.getAttributeNode(a) : null; if (n && n.specified !== false && n.value !== null) { v = '' + n.value; } } catch (x) {}
    if (!v) { v = attr(e, a); }
    return /^\[object/.test(v) ? '' : v;
  }
  // only attributes written in the page: old IE document modes report defaults (size=20, tabindex=0) as attributes
  function spec(e, a) {
    try { var n = e.getAttributeNode ? e.getAttributeNode(a) : null; if (n) { return n.specified ? '' + n.value : ''; } } catch (x) {}
    return attr(e, a);
  }
  function rowText(r) { var c = r.cells, s = [], q; for (q = 0; c && q < c.length; q++) { s.push(txt(c[q])); } return clean(s.join(' ')); }
  function has(e, a) {
    try { var n = e.getAttributeNode ? e.getAttributeNode(a) : null; if (n && n.specified) { return true; } } catch (x) {}
    try { return new RegExp('\\s' + a + '(\\s|=|>|$)', 'i').test((e.outerHTML || '').split('>')[0] + '>'); } catch (y) { return false; }
  }
  function vis(e) { return !!(e.offsetWidth || e.offsetHeight); }
  function low(s) { return ('' + (s || '')).toLowerCase(); }
  function put(o, key, v) { if (v !== '' && v !== null && v !== undefined && v !== false && v !== -1) { o[key] = v; } }
  function style(e, css, ie) {
    var v = '';
    try { if (window.getComputedStyle) { v = window.getComputedStyle(e, null).getPropertyValue(css); } } catch (x) {}
    if (!v) { try { v = e.currentStyle ? e.currentStyle[ie] : ''; } catch (y) {} }
    return v ? '' + v : '';
  }
  function events(e) {
    var ev = {}, n = 0, c, q;
    for (q = 0; q < EV.length; q++) { c = attr(e, EV[q]); if (c && c != 'null') { ev[EV[q]] = c.substring(0, 400); n++; } }
    return n ? ev : null;
  }
  function isNav(e) {
    var p = e, d = 0;
    while (p && d < 10) {
      var tn = low(p.tagName), cid = low((p.id || '') + ' ' + (typeof p.className == 'string' ? p.className : ''));
      if (tn == 'nav' || /menu|nav|sidebar|topbar|tabs?\b|tabstrip/.test(cid)) { return true; }
      p = p.parentNode; d++;
    }
    return false;
  }
  function formIndex(e) { var f = e.form, q; if (!f) { return -1; } for (q = 0; q < document.forms.length; q++) { if (document.forms[q] == f) { return q; } } return -1; }
  function label(e) {
    var lbls = document.getElementsByTagName('label'), m, p, prev;
    if (e.id) { for (m = 0; m < lbls.length; m++) { if (lbls[m].htmlFor == e.id) { return txt(lbls[m]); } } }
    p = e.parentNode;
    while (p && p.tagName && low(p.tagName) != 'td' && low(p.tagName) != 'th' && low(p.tagName) != 'label' && low(p.tagName) != 'body') { p = p.parentNode; }
    if (p && low(p.tagName) == 'label') { return txt(p); }
    if (p && (low(p.tagName) == 'td' || low(p.tagName) == 'th')) {
      prev = p.previousSibling;
      while (prev && prev.nodeType != 1) { prev = prev.previousSibling; }
      if (prev) { return txt(prev); }
    }
    prev = e.previousSibling;
    while (prev && prev.nodeType == 3 && !clean(prev.nodeValue)) { prev = prev.previousSibling; }
    if (prev && prev.nodeType == 3) { return clean(prev.nodeValue).substring(0, 80); }
    return spec(e, 'placeholder') || attr(e, 'title') || attr(e, 'aria-label');
  }
  function cellLabel(e) {
    var p = e.parentNode, prev;
    while (p && p.tagName && low(p.tagName) != 'td' && low(p.tagName) != 'th' && low(p.tagName) != 'body') { p = p.parentNode; }
    if (p && (low(p.tagName) == 'td' || low(p.tagName) == 'th')) {
      prev = p.previousSibling;
      while (prev && prev.nodeType != 1) { prev = prev.previousSibling; }
      if (prev) { return txt(prev); }
    }
    p = e.parentNode;
    while (p && p.tagName && low(p.tagName) != 'fieldset' && low(p.tagName) != 'body') { p = p.parentNode; }
    if (p && low(p.tagName) == 'fieldset' && p.getElementsByTagName('legend').length) { return txt(p.getElementsByTagName('legend')[0]); }
    return '';
  }
  function cellText(e) {
    var p = e.parentNode, d = 0;
    while (p && p.tagName && d < 4 && low(p.tagName) != 'td' && low(p.tagName) != 'label') { p = p.parentNode; d++; }
    return p && p.tagName ? txt(p) : '';
  }
  function required(e, lab) {
    var cls = low(typeof e.className == 'string' ? e.className : '');
    if (has(e, 'required')) { return 'attribute'; }
    if (low(attr(e, 'aria-required')) == 'true') { return 'aria-required'; }
    if (/mandatory|required|\breq\b|compulsory/.test(cls)) { return 'class'; }
    if (/\*/.test(lab) || /\*/.test(cellText(e))) { return 'asterisk'; }
    return '';
  }
  var grids = [];
  function gridRow(e) {
    var p = e.parentNode, d = 0, row = null, cell = null;
    while (p && d < 12) {
      var tn = low(p.tagName);
      if ((tn == 'td' || tn == 'th') && !cell) { cell = p; }
      if (tn == 'tr' && !row) { row = p; }
      if (tn == 'table') {
        for (var g = 0; g < grids.length; g++) {
          if (grids[g] == p) {
            return {g: g, head: !row || row.rowIndex <= gridHeads[g], col: cell ? cell.cellIndex : -1, full: !!cell && txt(cell) == txt(e)};
          }
        }
        return null;
      }
      p = p.parentNode; d++;
    }
    return null;
  }
  function gridOf(e) { var r = gridRow(e); return r && !r.head ? r.g : -1; }
  function base(e, kind) {
    var o = {k: kind, tag: low(e.tagName)}, ev = events(e), cls = typeof e.className == 'string' ? clean(e.className) : '';
    put(o, 'name', attr(e, 'name')); put(o, 'id', e.id || ''); put(o, 'cls', cls.substring(0, 60));
    o.visible = vis(e); put(o, 'disabled', !!e.disabled || low(attr(e, 'aria-disabled')) == 'true');
    put(o, 'title', clean(attr(e, 'title')).substring(0, 120)); put(o, 'accesskey', attr(e, 'accesskey'));
    var ti = attr(e, 'tabindex'); if (ti !== '' && ti != '0' && ti != '-32768') { o.tabindex = ti; }
    put(o, 'form', formIndex(e)); var gr = gridRow(e);
    if (gr) { o.grid = gr.g; o.gcol = gr.col; if (gr.head) { o.ghead = true; } if (gr.full) { o.gfull = true; } }
    put(o, 'nav', isNav(e));
    if (ev) { o.events = ev; }
    return o;
  }
  // separate budgets: a results list with hundreds of row links or per-row hidden fields must not crowd out the form controls
  var nMain = 0, nGrid = 0, nHidden = 0;
  function add(o) {
    if (o.k == 'hidden') { if (nHidden >= 300) { return; } nHidden++; }
    else if (o.grid !== undefined) { if (nGrid >= 1500) { out.truncated = true; return; } nGrid++; }
    else { if (nMain >= MAX) { out.truncated = true; return; } nMain++; }
    out.items.push(o);
  }

  // data grids first, so controls inside their rows can be attributed to them. The header row is the first row with th
  // cells (title rows above it are allowed; for a thead, its last row), or a bold first row. A grid has no th below the
  // header row (th row labels mean a form layout) and no data-entry controls in the header row.
  var tables = document.getElementsByTagName('table'), gridHeads = [];
  for (i = 0; i < tables.length && out.grids.length < 30; i++) {
    var t = tables[i], rows = t.rows ? t.rows.length : 0;
    if (rows < 2) { continue; }
    var hIdx = -1, thUpTo = 0, allTh = t.getElementsByTagName('th').length;
    if (t.tHead && t.tHead.rows && t.tHead.rows.length) { hIdx = t.tHead.rows.length - 1; }
    else { for (j = 0; j < rows && j < 4; j++) { if (t.rows[j].getElementsByTagName('th').length) { hIdx = j; break; } } }
    for (j = 0; j <= hIdx; j++) { thUpTo += t.rows[j].getElementsByTagName('th').length; }
    var headRow = t.rows[hIdx < 0 ? 0 : hIdx], headTh = headRow.getElementsByTagName('th').length;
    var hb = headRow.getElementsByTagName('b').length + headRow.getElementsByTagName('strong').length, headCtl = 0;
    var hin = headRow.getElementsByTagName('input');
    for (j = 0; j < hin.length; j++) { if (low(attr(hin[j], 'type')) != 'checkbox' && low(attr(hin[j], 'type')) != 'hidden') { headCtl++; } }
    headCtl += headRow.getElementsByTagName('select').length + headRow.getElementsByTagName('textarea').length;
    if (hIdx < 0) { hIdx = 0; }
    if (t.getElementsByTagName('table').length || headCtl || allTh > thUpTo || hIdx >= rows - 1 ||
        !(headTh >= 2 || (!allTh && hb >= 2 && hb >= headRow.cells.length - 1))) { continue; }
    var heads = [], sortable = [], cells = headRow.cells;
    for (j = 0; j < cells.length && j < 40; j++) {
      var h = txt(cells[j]); heads.push(h);
      if (cells[j].getElementsByTagName('a').length || attr(cells[j], 'onclick')) { sortable.push(h); }
    }
    var gi = {index: grids.length, headers: heads, rows: rows, cols: heads.length || t.rows[1].cells.length, visible: vis(t)};
    put(gi, 'id', t.id || ''); put(gi, 'cls', typeof t.className == 'string' ? clean(t.className).substring(0, 60) : '');
    put(gi, 'caption', t.caption ? txt(t.caption) : ''); put(gi, 'summary', attr(t, 'summary'));
    if (sortable.length) { gi.sortable = sortable; }
    var sample = [], align = [], last = t.rows[rows - 1];
    for (j = hIdx + 1; j < rows && sample.length < 2; j++) {
      var r = [], cs = t.rows[j].cells;
      if (!cs.length) { continue; }
      for (k = 0; k < cs.length && k < 40; k++) {
        r.push(txt(cs[k]).substring(0, 40));
        if (sample.length === 0) { align.push(low(attr(cs[k], 'align') || style(cs[k], 'text-align', 'textAlign'))); }
      }
      sample.push(r);
    }
    gi.sample = sample; gi.align = align;
    put(gi, 'footer', /total|sum|count/i.test(rowText(last)) ? rowText(last).substring(0, 80) : '');
    var ev2 = null; for (j = hIdx + 1; j < rows && j < hIdx + 4; j++) { ev2 = ev2 || events(t.rows[j]); } if (ev2) { gi.row_events = ev2; }
    grids.push(t); gridHeads.push(hIdx); out.grids.push(gi);
  }

  var inputs = document.getElementsByTagName('input');
  for (i = 0; i < inputs.length; i++) {
    e = inputs[i]; var t2 = low(attr(e, 'type') || 'text'), o2, lab;
    if (t2 == 'hidden') { o2 = {k: 'hidden', tag: 'input', visible: false}; put(o2, 'name', attr(e, 'name') || e.id || ''); put(o2, 'form', formIndex(e)); add(o2); continue; }
    if (t2 == 'submit' || t2 == 'button' || t2 == 'reset' || t2 == 'image') {
      o2 = base(e, 'button'); o2.type = t2; o2.text = clean(e.value || attr(e, 'alt') || attr(e, 'title')).substring(0, 80);
      put(o2, 'src', t2 == 'image' ? attr(e, 'src').split('/').pop() : ''); add(o2); continue;
    }
    lab = label(e);
    o2 = base(e, t2 == 'checkbox' ? 'checkbox' : t2 == 'radio' ? 'radio' : t2 == 'file' ? 'file' : t2 == 'password' ? 'password' : 'text_input');
    o2.type = t2; put(o2, 'label', lab); put(o2, 'required', required(e, lab));
    put(o2, 'readonly', !!e.readOnly);
    if (e.maxLength > 0 && e.maxLength < 100000) { o2.maxlength = e.maxLength; }
    put(o2, 'minlength', spec(e, 'minlength')); put(o2, 'size', spec(e, 'size'));
    put(o2, 'pattern', spec(e, 'pattern')); put(o2, 'min', spec(e, 'min')); put(o2, 'max', spec(e, 'max')); put(o2, 'step', spec(e, 'step'));
    put(o2, 'placeholder', spec(e, 'placeholder')); put(o2, 'autocomplete', spec(e, 'autocomplete')); put(o2, 'autofocus', has(e, 'autofocus'));
    put(o2, 'inputmode', spec(e, 'inputmode')); put(o2, 'accept', spec(e, 'accept'));
    put(o2, 'transform', low(style(e, 'text-transform', 'textTransform')) == 'uppercase' ? 'uppercase' : '');
    put(o2, 'align', low(style(e, 'text-align', 'textAlign')) == 'right' ? 'right' : '');
    if (t2 == 'checkbox' || t2 == 'radio') { o2.checked = !!e.checked; put(o2, 'value', clean(e.value).substring(0, 40)); }
    if (t2 == 'radio') { put(o2, 'glabel', cellLabel(e)); }
    else if (t2 != 'password' && t2 != 'file' && t2 != 'checkbox') { put(o2, 'value', clean(e.value).substring(0, 40)); }
    add(o2);
  }
  var selects = document.getElementsByTagName('select');
  for (i = 0; i < selects.length; i++) {
    e = selects[i]; var lab2 = label(e), sz = parseInt(spec(e, 'size'), 10) || 0;
    var o3 = base(e, e.multiple ? 'multi_select' : sz > 1 ? 'listbox' : 'select'), opts = [], groups = [];
    put(o3, 'label', lab2); put(o3, 'required', required(e, lab2)); put(o3, 'size', sz > 1 ? sz : '');
    for (j = 0; j < e.options.length && j < 200; j++) {
      var op = e.options[j], ov = '' + op.value;
      if (ov === '' && !has(op, 'value')) { ov = '' + op.text; }  // old IE modes report '' when the value attribute is absent
      var oo = {v: ov.substring(0, 40), t: clean(op.text).substring(0, 60)};
      if (op.selected) { oo.s = 1; } if (op.disabled) { oo.d = 1; }
      opts.push(oo);
    }
    var og = e.getElementsByTagName('optgroup'); for (j = 0; j < og.length && j < 30; j++) { groups.push(attr(og[j], 'label')); }
    o3.options = opts; o3.option_count = e.options.length; if (groups.length) { o3.groups = groups; }
    add(o3);
  }
  var areas = document.getElementsByTagName('textarea');
  for (i = 0; i < areas.length; i++) {
    e = areas[i]; var lab3 = label(e), o4 = base(e, 'textarea');
    put(o4, 'label', lab3); put(o4, 'required', required(e, lab3)); put(o4, 'readonly', !!e.readOnly);
    put(o4, 'rows', spec(e, 'rows')); put(o4, 'cols', spec(e, 'cols')); put(o4, 'maxlength', spec(e, 'maxlength'));
    put(o4, 'placeholder', spec(e, 'placeholder')); put(o4, 'value', clean(e.value).substring(0, 40));
    add(o4);
  }
  var buttons = document.getElementsByTagName('button');
  for (i = 0; i < buttons.length; i++) { e = buttons[i]; var o5 = base(e, 'button'); o5.type = low(attr(e, 'type') || 'submit'); o5.text = txt(e).substring(0, 80); add(o5); }
  var links = document.getElementsByTagName('a');
  for (i = 0; i < links.length; i++) {
    e = links[i]; var href = attr(e, 'href');
    if (!href && !attr(e, 'onclick')) { continue; }
    var o = base(e, 'link'), hraw = ''; o.text = txt(e) || attr(e, 'title') || (e.getElementsByTagName('img').length ? attr(e.getElementsByTagName('img')[0], 'alt') : '');
    try { hraw = '' + (e.getAttribute('href', 2) || ''); } catch (x2) { hraw = href; }
    put(o, 'href', href ? ('' + e.href).substring(0, 300) : ''); put(o, 'hraw', hraw.substring(0, 40)); put(o, 'target', attr(e, 'target'));
    add(o);
  }
  var tags = ['td', 'div', 'span', 'img', 'li', 'tr'];
  for (j = 0; j < tags.length; j++) {
    var col = document.getElementsByTagName(tags[j]);
    for (i = 0; i < col.length && i < 4000; i++) {
      e = col[i]; if (!attr(e, 'onclick') || (tags[j] == 'tr' && gridOf(e.cells && e.cells.length ? e.cells[0] : e) >= 0)) { continue; }
      var o6 = base(e, 'clickable'); o6.text = txt(e).substring(0, 80) || attr(e, 'alt') || attr(e, 'title'); add(o6);
    }
  }
  var lists = [document.getElementsByTagName('ul'), document.getElementsByTagName('ol')];
  for (j = 0; j < 2; j++) {
    for (i = 0; i < lists[j].length; i++) {
      e = lists[j][i]; var lis = [], c2 = e.firstChild;
      while (c2) { if (c2.nodeType == 1 && low(c2.tagName) == 'li') { lis.push(txt(c2).substring(0, 60)); } c2 = c2.nextSibling; }
      if (lis.length < 2) { continue; }
      var o7 = base(e, isNav(e) ? 'menu' : 'list'); o7.items = lis.slice(0, 40); o7.item_count = lis.length; o7.ordered = j == 1; add(o7);
    }
  }
  var frames = [document.getElementsByTagName('iframe'), document.getElementsByTagName('frame')];
  for (j = 0; j < 2; j++) {
    for (i = 0; i < frames[j].length; i++) { e = frames[j][i]; var o8 = base(e, 'frame'); put(o8, 'src', attr(e, 'src')); o8.iframe = j === 0; add(o8); }
  }
  for (i = 0; i < document.forms.length; i++) {
    var f = document.forms[i], fo = {index: i};
    // attribute nodes, not f.action / f.method: a control named 'action' or 'method' shadows the property in legacy forms,
    // and getAttribute() returns that property in IE 7 document mode
    put(fo, 'name', rawAttr(f, 'name')); put(fo, 'id', rawAttr(f, 'id')); put(fo, 'action', rawAttr(f, 'action').substring(0, 300));
    fo.method = low(rawAttr(f, 'method') || 'get'); put(fo, 'enctype', rawAttr(f, 'enctype')); put(fo, 'target', rawAttr(f, 'target'));
    put(fo, 'onsubmit', attr(f, 'onsubmit').substring(0, 400)); put(fo, 'autocomplete', attr(f, 'autocomplete'));
    out.forms.push(fo);
  }
  var scripts = document.getElementsByTagName('script'), code = '';
  for (i = 0; i < scripts.length; i++) {
    var s = scripts[i];
    if (attr(s, 'src')) { out.script_src.push(attr(s, 'src').split('?')[0].substring(0, 120)); }
    else if (code.length < 80000) { code += '\n' + (s.text || s.innerHTML || ''); }
  }
  out.scripts = code.substring(0, 80000);
  out.body_events = document.body ? events(document.body) : null;
  return out;
}
"""
