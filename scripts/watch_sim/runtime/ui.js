// watch_sim runtime: PersimWear page framework mock (App, Page, setData, pm.*, app.*, page stack, services,
// widget tree, hit testing, tap/touch dispatch).  ES5.1, host-agnostic.
//
// Sources for the semantics: docs/watch-app-api.md, docs/sdk-modules.md, samples/claude_usage/README.md ("Pages and
// navigation", "Background service"), SDK mvvm.js string table (PROGRESS.md 2026-10-31).  Tags: [C] seen on the
// watch or in shipped bytecode, [I] simulator assumption.  Every assumption is a switch in S.cfg where cheap.
//
// Layouts: watch_sim.py passes S.layouts = {'pages/main/main': <normalized layout tree>} (screen_render's tree with
// props as a dict: rect [x,y,w,h] local to the parent, hidden, text, image, color, bg, ...; attrs {bindtap,...}).
// setData({id: {props}}) is applied to a per-page override map in canonical form, which is exactly what
// screen_render.prepare() accepts, so the Python side renders a frame as prepare(layout, page.ov).
(function (S) {
  'use strict';
  var G = S.G;
  S.layouts = S.layouts || {};
  S.stack = [];                         // page records, top = last: {name, url, inst, def, layout, ov, index}
  S.appDef = null;
  S.appInst = null;
  S.running = false;
  S.pendingPage = null;
  S.services = {};
  S.warned = {};

  function warnOnce(key, fields) {
    if (S.warned[key]) { return; }
    S.warned[key] = 1;
    S.log('warn', fields);
  }

  // ------------------------------------------------------------------------------------------ widget tree
  function indexTree(tree) {
    var ws = {}, order = [];
    function walk(w, parent, depth) {
      var p = w.props || {}, r = p.rect || [0, 0, depth === 0 ? 410 : 0, depth === 0 ? 502 : 0], rec;
      rec = { id: w.id, type: w.type, attrs: w.attrs || {}, parent: parent, depth: depth,
              rect: [r[0] | 0, r[1] | 0, r[2] | 0, r[3] | 0], hidden: !!p.hidden, text: p.text, order: order.length };
      if (w.type === 'card') { rec.cdir = p.p7; }     // card prop 7: 2 = pages up/down, 3 = left/right [I] (S.cardSwipe)
      if (w.id !== undefined) { ws[w.id] = rec; }
      order.push(rec);
      var c = w.children || [], i;
      for (i = 0; i < c.length; i++) { walk(c[i], w.id, depth + 1); }
    }
    if (tree) { walk(tree, null, 0); }
    return { ws: ws, order: order, root: tree ? tree.id : null };
  }

  var KNOWN = { value: 1, text: 1, hide: 1, visible: 1, foreground: 1, color: 1, background: 1, bg: 1, rect: 1,
                position: 1, image: 1, src: 1, bgimage: 1 };
  // props seen in stock setData calls that the renderer ignores: kept silently [C research A props list]
  var QUIET = { font: 1, borderRadius: 1, opacity: 1, norImg: 1, downImg: 1, selImg: 1, selectimage: 1, border: 1,
                imageborder: 1, elided: 1, maxrows: 1, width: 1, height: 1, scale: 1, scroll: 1, scrollable: 1,
                scrollbar: 1, autoFade: 1, autoStep: 1, minPageStep: 1, progress: 1, min: 1, max: 1, index: 1,
                enable: 1, gesture: 1, drag: 1, dragExitSupport: 1, anim: 1, direction: 1, enterAnim: 1, exitAnim: 1,
                snapshot: 1, panel: 1, data: 1, empty: 1, remove: 1, list: 1, items: 1 };
  // setData props -> canonical override (value, visible, foreground, background, rect{x,y,width,height}, image, bgimage)
  function applyProps(pg, id, props) {
    var ov = pg.ov[id] || {}, w = pg.tree.ws[id], k, v, r;
    if (props === null || typeof props !== 'object' || props instanceof Array) {
      props = { value: props };                       // setData({id: 'text'}) [I]
    }
    for (k in props) {
      if (!props.hasOwnProperty(k)) { continue; }
      v = props[k];
      if (k === 'value' && w && w.type === 'card' && typeof v === 'number') {
        S.cardSelect(pg, id, v);                      // setData({card2: {value: idx}}) [C Sport encoderChanged]
        ov.value = v;
      } else if (k === 'value' || k === 'text') {
        ov.value = v;
      } else if (k === 'hide') {
        ov.visible = !v;
      } else if (k === 'visible') {
        ov.visible = !!v;
      } else if (k === 'foreground' || k === 'color') {
        ov.foreground = v;
      } else if (k === 'background' || k === 'bg') {
        ov.background = v;
      } else if (k === 'rect' || k === 'position') {
        r = ov.rect || (w ? { x: w.rect[0], y: w.rect[1], width: w.rect[2], height: w.rect[3] } : { x: 0, y: 0, width: 0, height: 0 });
        r = { x: r.x, y: r.y, width: r.width, height: r.height };
        if (v && typeof v === 'object') {
          if (v instanceof Array) { v = { x: v[0], y: v[1], width: v[2], height: v[3] }; }
          if (v.x !== undefined) { r.x = Number(v.x); }
          if (v.y !== undefined) { r.y = Number(v.y); }
          if (k === 'rect') {
            if (v.width !== undefined) { r.width = Number(v.width); }
            if (v.height !== undefined) { r.height = Number(v.height); }
          }
        }
        ov.rect = r;
      } else if (k === 'image' || k === 'src') {
        ov.image = v;
      } else if (k === 'bgimage') {
        ov.bgimage = v;
      } else if (k === 'data' && v && typeof v === 'object' && !(v instanceof Array)) {
        // panel child update: setData({panelId: {data: {childId: props}}}) (faces' setDataHandler, titlePanel) [C];
        // children are matched by id anywhere in the page tree
        for (r in v) { if (v.hasOwnProperty(r)) { applyProps(pg, r, v[r]); } }
      } else if (k === 'size' && v && typeof v === 'object') {
        // size: {width, height} (Sport list rows: sportItem_panel {size: {height: 120}}) [C prop name]
        r = ov.rect || (w ? { x: w.rect[0], y: w.rect[1], width: w.rect[2], height: w.rect[3] } : { x: 0, y: 0, width: 0, height: 0 });
        ov.rect = { x: r.x, y: r.y, width: v.width !== undefined ? Number(v.width) : r.width,
                    height: v.height !== undefined ? Number(v.height) : r.height };
      } else if ((k === 'list' || k === 'card' || k === 'panel') && v && typeof v === 'object' && v.items instanceof Array &&
                 S.expandDyn(pg, id, k, v)) {
        // instantiated from panel layouts (see S.expandDyn); ov keeps only a marker
        ov[k] = { items: v.items.length };
      } else if ((k === 'list' || k === 'card') && v && typeof v === 'object' && v.items instanceof Array) {
        ov[k] = { items: v.items.length, drawn: false };  // no layout for any item (warned in expandDyn)
      } else if ((k === 'num' || k === 'selNum') && typeof v === 'number') {
        ov[k] = v;                                    // dots: page count / selected page (newMovingPage) [C]
      } else if (k === 'panel' && v && typeof v === 'object' && v.items instanceof Array) {
        // panel content: {panel: {items: [{xml, items: {childId: props}}]}} (launcher face loading, mvvm
        // insertCustomPanel) [C]; the xml sub-layout itself is not loaded, its item props go to ids in this tree
        ov.panel = true;
        for (r = 0; r < v.items.length; r++) {
          if (v.items[r] && v.items[r].items && typeof v.items[r].items === 'object' && !(v.items[r].items instanceof Array)) {
            (function (bag) { var c; for (c in bag) { if (bag.hasOwnProperty(c)) { applyProps(pg, c, bag[c]); } } })(v.items[r].items);
          }
        }
      } else if (/^on[a-z]+$/.test(k) && typeof v === 'function') {
        // setData({id: {ontap: fn, onchange: fn}}) registers a handler (mvvm bindEvent, launcher, titlePanel) [C]
        if (!pg.fn[id]) { pg.fn[id] = {}; }
        pg.fn[id][k] = v;
      } else if (QUIET.hasOwnProperty(k)) {
        ov[k] = S.brief(v);                           // copies: kept props may hold the page (cycles) [host]
      } else {
        ov[k] = S.brief(v);
        warnOnce('prop:' + k, { what: 'setData prop not modelled (kept, not rendered)', prop: k, id: id });
      }
    }
    pg.ov[id] = ov;
    if (w) {
      if (ov.visible !== undefined) { w.hidden = !ov.visible; }
      if (ov.rect) { w.rect = [ov.rect.x | 0, ov.rect.y | 0, ov.rect.width | 0, ov.rect.height | 0]; }
      if (ov.value !== undefined) { w.text = ov.value; }
    }
  }

  // ------------------------------------------------------------------------------------------ JS-built content
  // setData({listctrl1: {list: {page, items: [{xml: 'panels/sportItem_panel', items: [row, row, ...]}]}}}),
  // setData({card2: {card: {page, items: [{xml: 'panels/P', items: {P: {id: 'P'}}}, ...]}}}) and
  // setData({main_bar: {panel: {items: [{xml: 'panels/titlePanel', items: {...}}]}}}, 'internal://widgets#...prc')
  // [C stock Sport mainWindow wheelWidgetInit, movingPageInit initScreenNum/initOffside, titlePanel].  Each row is
  // {templateChildId: props}; props.id renames that widget in the instance [C: taps arrive as '2startOutsideRunning'];
  // other template ids keep their name when free, else get '<id>#<n>' so rows do not collide [I].  The instance widgets join the page tree
  // (hit test, later setData by id) and pg.dyn tells the renderer what to clone:
  // pg.dyn[containerId] = {kind, inst: [{xml, idmap: {templateId: instanceId}}]}.
  // Placement [I]: list rows stack from y 0 down the container (row height = template root height or
  // size.height), no scrolling; card pages (static children first, then the items) fill the container and only the
  // selected one (setData {card: .., value: n} / swipes, default 0) is visible; a panel item fills its container.
  S.dynSeq = 0;
  function dynPages(pg, cid) {
    var out = [], o = pg.tree.order, i, d = pg.dyn && pg.dyn[cid], j;
    for (i = 0; i < o.length; i++) { if (o[i].parent === cid && !o[i].dyn) { out.push(o[i].id); } }
    if (d) { for (j = 0; j < d.inst.length; j++) { out.push(d.inst[j].idmap[d.inst[j].root]); } }
    return out;
  }
  S.dynPages = dynPages;
  S.cardSelect = function (pg, cid, idx) {
    var pages = dynPages(pg, cid), i, ov;
    if (!pages.length) { return 0; }
    idx = Math.max(0, Math.min(pages.length - 1, idx | 0));
    for (i = 0; i < pages.length; i++) {
      ov = pg.ov[pages[i]] || {};
      ov.visible = i === idx;
      pg.ov[pages[i]] = ov;
      if (pg.tree.ws[pages[i]]) { pg.tree.ws[pages[i]].hidden = i !== idx; }
    }
    if (!pg.cardIdx) { pg.cardIdx = {}; }
    pg.cardIdx[cid] = idx;
    ov = pg.ov[cid] || {};                            // for the renderer's scrollbar (watch_sim.py _FmtRenderer)
    ov.cardIndex = idx;
    ov.cardPages = pages.length;
    pg.ov[cid] = ov;
    return idx;
  };
  S.expandDyn = function (pg, cid, kind, v) {
    var c = pg.tree.ws[cid], g, tpl, rows, ri, spec, n, idmap, recs, y = 0, inst = [], gi, rootW, rootH, key, pr, q,
        o = pg.tree.order, pos, i, k2, sz;
    if (!c) { return false; }
    for (gi = 0, n = 0; gi < v.items.length; gi++) {
      g = v.items[gi];
      if (g && g.xml && S.layouts[S.normPath(String(g.xml))]) { n++; }
      else if (g && g.xml) { warnOnce('dynxml:' + g.xml, { what: 'panel layout not found: item not drawn', xml: g.xml, id: cid }); }
    }
    if (!n) { return false; }
    // drop earlier instances in this container
    if (pg.dyn && pg.dyn[cid]) {
      for (i = o.length - 1; i >= 0; i--) {
        if (o[i].dyn === cid) { delete pg.tree.ws[o[i].id]; delete pg.ov[o[i].id]; o.splice(i, 1); }
      }
    }
    for (pos = 0; pos < o.length && o[pos].id !== cid; pos++) { }
    pos++;
    while (pos < o.length && o[pos].depth > c.depth) { pos++; }             // after the container's static subtree
    for (gi = 0; gi < v.items.length; gi++) {
      g = v.items[gi];
      tpl = g && g.xml ? S.layouts[S.normPath(String(g.xml))] : null;
      if (!tpl) { continue; }
      rows = g.items instanceof Array ? g.items : [g.items || {}];
      for (ri = 0; ri < rows.length; ri++) {
        spec = rows[ri] || {};
        n = ++S.dynSeq;
        idmap = {};
        recs = [];
        (function walk(w, parent, depth) {
          var p = w.props || {}, r = p.rect || [0, 0, 0, 0], nid, rec, j;
          // a template id the page does not have yet keeps its name: the Sport in-workout panels are filled by
          // plain setData({duration_lab: ..}) on the page [C newMovingPage]; later clashes get '#n' [I]
          nid = (spec[w.id] && spec[w.id].id !== undefined) ? String(spec[w.id].id) :
                (pg.tree.ws.hasOwnProperty(w.id) ? w.id + '#' + n : w.id);
          idmap[w.id] = nid;
          rec = { id: nid, type: w.type, attrs: w.attrs || {}, parent: parent, depth: depth,
                  rect: [r[0] | 0, r[1] | 0, r[2] | 0, r[3] | 0], hidden: !!p.hidden, text: p.text, dyn: cid };
          if (w.type === 'card') { rec.cdir = p.p7; }
          recs.push(rec);
          pg.tree.ws[nid] = rec;
          for (j = 0; j < (w.children || []).length; j++) { walk(w.children[j], nid, depth + 1); }
        })(tpl, cid, c.depth + 1);
        sz = spec[tpl.id] && spec[tpl.id].size;
        rootW = sz && sz.width !== undefined ? Number(sz.width) : (recs[0].rect[2] || c.rect[2]);
        rootH = sz && sz.height !== undefined ? Number(sz.height) : (recs[0].rect[3] || c.rect[3]);
        recs[0].rect = [0, kind === 'list' ? y : 0, rootW, rootH];
        for (i = 0; i < recs.length; i++) { o.splice(pos++, 0, recs[i]); }
        inst.push({ xml: S.normPath(String(g.xml)), idmap: idmap, root: tpl.id });
        for (key in spec) {
          if (spec.hasOwnProperty(key) && idmap.hasOwnProperty(key) && spec[key] && typeof spec[key] === 'object') {
            pr = {};
            for (k2 in spec[key]) { if (spec[key].hasOwnProperty(k2) && k2 !== 'id' && k2 !== 'size') { pr[k2] = spec[key][k2]; } }
            applyProps(pg, idmap[key], pr);
          }
        }
        q = pg.ov[idmap[tpl.id]] || {};
        q.rect = { x: 0, y: kind === 'list' ? y : 0, width: rootW, height: rootH };
        pg.ov[idmap[tpl.id]] = q;
        if (kind === 'list') { y += rootH; }
      }
    }
    for (i = 0; i < o.length; i++) { o[i].order = i; }
    if (!pg.dyn) { pg.dyn = {}; }
    pg.dyn[cid] = { kind: kind, inst: inst };
    S.log('dyn', { page: pg.name, id: cid, kind: kind, instances: inst.length,
                   xml: inst.length ? inst[0].xml : null });
    if (kind === 'card') { S.cardSelect(pg, cid, v.value !== undefined ? v.value : (pg.cardIdx && pg.cardIdx[cid]) || 0); }
    return true;
  };

  // absolute rect and effective visibility of a widget record
  function absOf(pg, w) {
    var x = w.rect[0], y = w.rect[1], vis = !w.hidden, p = w.parent, pw;
    if (w.depth === 0) { x = 0; y = 0; }
    while (p !== null && p !== undefined) {
      pw = pg.tree.ws[p];
      if (!pw) { break; }
      if (pw.hidden) { vis = false; }
      if (pw.depth > 0) { x += pw.rect[0]; y += pw.rect[1]; }
      p = pw.parent;
    }
    return { x: x, y: y, w: w.rect[2], h: w.rect[3], visible: vis };
  }
  S.absOf = absOf;
  S.applyProps = applyProps;
  S.indexTree = indexTree;

  // topmost visible widget at (x, y) that has attribute `attr` (bindtap / bindtouch / ...)
  var FNKEY = { bindtap: 'ontap', bindtouch: 'ontouch', bindchange: 'onchange' };
  function hit(pg, x, y, attr) {
    var o = pg.tree.order, i, w, a, fk = FNKEY[attr];
    for (i = o.length - 1; i >= 0; i--) {
      w = o[i];
      if (!(w.attrs && w.attrs[attr]) && !(fk && pg.fn[w.id] && pg.fn[w.id][fk])) { continue; }
      a = absOf(pg, w);
      if (!a.visible) { continue; }
      if (w.depth === 0 || (x >= a.x && x < a.x + a.w && y >= a.y && y < a.y + a.h)) { return w; }
    }
    return null;
  }
  S.hit = hit;

  // ------------------------------------------------------------------------------------------ App / Page
  G.App = function (def) {
    S.call('App', [def ? Object.keys(def) : def]);
    S.appDef = def;
  };
  S.pageDefs = {};                      // snapshot mode: Page() defs captured while the page snapshot loaded
  G.Page = function (def) {
    S.call('Page', [def ? Object.keys(def) : def]);
    if (def && typeof def === 'object') { attachPage(def); }
    S.pendingPage = def;
    if (S.loading && S.loading.kind === 'page') { S.pageDefs[S.loading.name] = def; }
  };
  G.getApp = function () { return S.appInst; };
  // GetApp(): the spelling the stock Sport app uses (pages/mainWindow top level: GetApp().data.sprt_types) [C]
  G.GetApp = G.getApp;

  // setData before the page is loaded (mvvm compiles bindings inside its constructor, i.e. while the page file's
  // top-level code runs) is queued and applied when the page loads
  function attachPage(def) {
    if (def.__simPage) { return; }
    Object.defineProperty(def, '__simPage', { value: true, enumerable: false });
    Object.defineProperty(def, 'setData', { value: pageProto().setData, enumerable: false, writable: true, configurable: true });
  }
  function pageProto() {
    return {
      setData: function (bag) {
        var pg = this.__sim, id, n = 0, unknown = [];
        if (!pg || pg.gone) {
          if (!pg) {
            if (!this.__pre) { Object.defineProperty(this, '__pre', { value: [], enumerable: false, writable: true }); }
            this.__pre.push(bag);
            S.log('setData', { page: '(loading)', queued: true, ids: bag && typeof bag === 'object' ? Object.keys(bag) : undefined });
            return;
          }
        }
        if (!bag || typeof bag !== 'object') { S.log('warn', { what: 'setData with a non-object', page: pg.name }); return; }
        for (id in bag) {
          if (bag.hasOwnProperty(id)) {
            n++;
            // pg.alias: ids the host maps onto this tree (a face's '<dialId>p' panel is the panel root)
            if (pg.alias && pg.alias.hasOwnProperty(id)) { applyProps(pg, pg.alias[id], bag[id]); continue; }
            if (!pg.tree.ws[id]) { unknown.push(id); }
            applyProps(pg, id, bag[id]);
            if (this.data && typeof this.data === 'object') { this.data[id] = bag[id]; }
          }
        }
        S.log('setData', { page: pg.name, n: n, ids: n <= 12 ? Object.keys(bag) : undefined,
                           unknown: unknown.length ? unknown : undefined, gone: pg.gone ? true : undefined });
      }
    };
  }

  function copyDef(def, inst) {
    var k;
    for (k in def) {
      if (def.hasOwnProperty(k)) {
        if (k === 'data' && def[k] && typeof def[k] === 'object') { inst[k] = JSON.parse(JSON.stringify(def[k])); } else { inst[k] = def[k]; }
      }
    }
  }

  function callHook(obj, name, args, where) {
    if (obj && typeof obj[name] === 'function') {
      S.log('life', { what: where + '.' + name });
      return S.guard(where + '.' + name, obj[name], obj, args || []);
    }
    return undefined;
  }

  // run a page file and build its instance (pages are re-run on every load: their top-level code runs again [I])
  S.loadPage = function (url, value) {
    var name = S.normPath(url), def, inst, pg, lay;
    S.pendingPage = null;
    if (S.defs.hasOwnProperty(name)) {
      S.guard('load ' + name, function () { S.exec(name, true); }, null, []);
    } else if (S.snapFiles.hasOwnProperty(name)) {     // lazy snapshot: the page file runs on every load [I]
      S.guard('load ' + name, function () { S.loadSnap(name); }, null, []);
    } else if (S.pageDefs.hasOwnProperty(name)) {
      S.pendingPage = S.pageDefs[name];   // snapshot: top-level code ran once at startup
    } else {
      S.log('error', { where: 'pm.navigateTo', error: 'no page file ' + name + '.js' });
      return null;
    }
    def = S.pendingPage;
    S.pendingPage = null;
    if (!def) { S.log('error', { where: 'load ' + name, error: 'page file did not call Page({...})' }); return null; }
    // the object given to Page() is the page itself (mvvm holds on to it) [C]; a snapshot page def that is loaded
    // a second time gets a fresh copy so the two stack entries do not share state
    if (def.__sim && !def.__sim.gone) { inst = {}; attachPage(inst); copyDef(def, inst); } else { inst = def; attachPage(inst); }
    lay = S.layouts[name] || null;
    if (!lay) { S.log('warn', { what: 'no layout for page', page: name }); }
    pg = { name: name, url: url, inst: inst, def: def, layoutTree: lay, tree: indexTree(lay), ov: {}, fn: {}, value: value, gone: false };
    Object.defineProperty(inst, '__sim', { value: pg, enumerable: false, writable: true, configurable: true });
    S.stack.push(pg);
    S.log('page', { op: 'load', page: name, value: S.brief(value), depth: S.stack.length });
    if (inst.__pre) { var pre = inst.__pre, j; inst.__pre = null; for (j = 0; j < pre.length; j++) { inst.setData(pre[j]); } }
    callHook(inst, 'onLoad', [value], name);
    callHook(inst, 'onShow', [], name);
    // stock Sport startPage starts its 3-2-1 countdown in onResume only, and it runs on the watch, so the firmware
    // calls onResume when a page first shows (order after onShow [I]); on for compiled apps (watch_sim.py)
    if (S.cfg.resumeOnLoad) { callHook(inst, 'onResume', [], name); }
    return pg;
  };
  // a bare page for a layout that is not an app page (watch faces): {inst (with setData), pg}; pushed on the stack
  S.openPanel = function (name, layout) {
    var inst = {}, pg;
    attachPage(inst);
    pg = { name: name, url: name, inst: inst, def: inst, layoutTree: layout, tree: indexTree(layout), ov: {}, fn: {},
           value: undefined, gone: false };
    Object.defineProperty(inst, '__sim', { value: pg, enumerable: false, writable: true, configurable: true });
    S.stack.push(pg);
    S.running = true;
    S.log('page', { op: 'load', page: name, depth: S.stack.length });
    return pg;
  };
  S.top = function () { return S.stack.length ? S.stack[S.stack.length - 1] : null; };

  function exitPage(pg) {
    callHook(pg.inst, 'onHide', [], pg.name);
    callHook(pg.inst, 'onExit', [], pg.name);
    pg.gone = true;
  }

  // ------------------------------------------------------------------------------------------ pm.*
  // key hash of values/strings.bin: h = 5381; h = (h * 33) ^ byte, 32-bit [C prc_tool.djb2x]; keys are ASCII
  S.djb2x = function (key) {
    var h = 5381, i;
    for (i = 0; i < key.length; i++) { h = ((((h * 33) >>> 0) ^ (key.charCodeAt(i) & 0xff)) >>> 0); }
    return String(h);
  };
  // '@key' -> values/strings.bin text (what the screen shows), else unchanged
  S.tr = function (v) {
    var t = S.cfg.resStrings || {}, h;
    if (typeof v !== 'string' || v.charAt(0) !== '@') { return v; }
    h = S.djb2x(v.substring(1));
    return t.hasOwnProperty(h) ? t[h] : v;
  };
  var pm = {
    navigateTo: function (o) {
      var url = o && o.url, value = o ? o.value : undefined, cur = S.top();
      S.call('pm.navigateTo', arguments);
      S.later.push(function () {
        if (cur && cur === S.top()) { callHook(cur.inst, 'onHide', [], cur.name); }
        S.loadPage(url, value);
      });
    },
    redirectTo: function (o) {
      var url = o && o.url, value = o ? o.value : undefined;
      S.call('pm.redirectTo', arguments);
      S.later.push(function () {
        var cur = S.stack.pop();
        if (cur) { exitPage(cur); }
        S.loadPage(url, value);
      });
    },
    navigateBack: function (o) {
      S.call('pm.navigateBack', arguments);
      S.later.push(function () {
        var cur, nxt;
        if (S.stack.length <= 1) {                     // back on the first page leaves the app [I]
          S.exitApp('navigateBack on the first page');
          return;
        }
        cur = S.stack.pop();
        exitPage(cur);
        nxt = S.top();
        S.log('page', { op: 'back', page: nxt.name, depth: S.stack.length });
        callHook(nxt.inst, 'onShow', [], nxt.name);
        if (S.cfg.resumeOnBack) { callHook(nxt.inst, 'onResume', [], nxt.name); }
        if (o !== undefined && o !== null) { callHook(nxt.inst, 'onUpdate', [o], nxt.name); }   // navigateBack(data) [I sys_api]
      });
    },
    getPages: function () { return S.stack.length; },                       // a number [C: compared > 1]
    getPagesName: function () { var r = [], i; for (i = 0; i < S.stack.length; i++) { r.push(S.stack[i].tree.root || S.stack[i].name.split('/').pop()); } return r; },
    closePage: function (nm) {
      S.call('pm.closePage', arguments);
      S.later.push(function () {
        var i, pg;
        for (i = S.stack.length - 1; i >= 0; i--) {
          pg = S.stack[i];
          if ((pg.tree.root || pg.name.split('/').pop()) === nm || pg.name === nm) {
            S.stack.splice(i, 1); exitPage(pg);
            if (i === S.stack.length && S.top()) { callHook(S.top().inst, 'onShow', [], S.top().name); }
            if (!S.stack.length) { S.exitApp('closePage of the last page'); }
            return;
          }
        }
      });
    },
    transitions: function () { S.call('pm.transitions', arguments); },
    getResString: function (k) {                     // values/strings.bin text (watch_sim.py fills cfg.resStrings)
      var key = String(k).replace(/^@/, ''), t = S.cfg.resStrings || {}, h = S.djb2x(key);
      S.call('pm.getResString', arguments);
      return t.hasOwnProperty(h) ? t[h] : key;
    },
    getSysLanguage: function () { return S.cfg.language || 'en'; },
    onLanguageChanged: function () { S.call('pm.onLanguageChanged', arguments); },
    offLanguageChanged: function () { S.call('pm.offLanguageChanged', arguments); },
    // float pages (alerts over the current page): an own page of this app is pushed on the stack and marked float;
    // one of another app's res is only recorded [I: same-stack model]
    showFloatPage: function (o) {
      S.call('pm.showFloatPage', arguments);
      if (!o || !o.url) { return; }
      if (o.res && String(o.res).indexOf(S.cfg.appId) < 0) { S.log('page', { op: 'float-foreign', url: o.url, res: o.res }); return; }
      S.later.push(function () {
        var cur = S.top(), pg;
        if (cur) { callHook(cur.inst, 'onHide', [], cur.name); }
        pg = S.loadPage(o.url, o.value);
        if (pg) { pg.float = true; }
      });
    },
    hideFloatPage: function (nm) {
      S.call('pm.hideFloatPage', arguments);
      S.later.push(function () {
        var i, pg, n = 0;
        for (i = S.stack.length - 1; i >= 0; i--) {
          pg = S.stack[i];
          if (pg.float && (!nm || (pg.tree.root || pg.name.split('/').pop()) === nm || pg.name === nm)) {
            S.stack.splice(i, 1); exitPage(pg); n++;
          }
        }
        if (n && S.top()) { callHook(S.top().inst, 'onShow', [], S.top().name); }
      });
    },
    floatPageCount: function () { var n = 0, i; for (i = 0; i < S.stack.length; i++) { if (S.stack[i].float) { n++; } } return n; },
    floatPageName: function () {                      // an array [C sys_api stub_gotchas]
      var r = [], i;
      for (i = 0; i < S.stack.length; i++) { if (S.stack[i].float) { r.push(S.stack[i].tree.root || S.stack[i].name.split('/').pop()); } }
      return r;
    },
    showToast: function () { S.call('pm.showToast', arguments); },
    hideToast: function () { S.call('pm.hideToast', arguments); },
    getPageObject: function () { var t = S.top(); return t ? t.inst : null; },
    // live reply showed page:"main" for pages/main/main [C PROGRESS.md 2026-10-31 23:57]
    getPageName: function () { var t = S.top(); return t ? (t.tree.root || t.name.split('/').pop()) : null; }
  };
  G.pm = pm;

  // ------------------------------------------------------------------------------------------ app.*
  S.exitApp = function (why) {
    var pg;
    if (!S.running) { return; }
    S.log('app', { op: 'exit', why: why });
    while (S.stack.length) {
      pg = S.stack.pop();
      exitPage(pg);
    }
    callHook(S.appInst, 'onHide', [], 'App');
    callHook(S.appInst, 'onExit', [], 'App');
    S.running = false;
    S.appLaunched = false;
    // lazy snapshot runs: the next launch runs app.js again, while the require() cache (S.cache) lives on -- the
    // watch re-ran app.js on every launch ("js run fail: app.js" x27) and kept a module's first result across
    // launches (Sport theme v1 stayed dark after the flag went to 0) [C/I 2026-12-21 system.log]
    if (S.snapFiles.hasOwnProperty('app')) { S.appDef = null; }
  };
  function parseUri(uri) {
    var m = /^app:\/\/([^#]+)#(.+)$/.exec(String(uri || ''));
    return m ? { app: m[1], path: m[2] } : null;
  }
  var app = {
    getInstance: function () { return S.appInst; },
    getAppId: function () { return S.cfg.appId; },
    launch: function () { S.call('app.launch', arguments); },
    listAppRunning: function () { return [S.cfg.appId]; },
    exit: function () {
      S.call('app.exit', arguments);
      S.later.push(function () { S.exitApp('app.exit'); });
    },
    serviceStart: function (o) {
      var u = parseUri(o && o.uri), name, rec;
      S.call('app.serviceStart', arguments);
      S.later.push(function () {
        var ok = !!u && (u.app === S.cfg.appId || S.cfg.anyServiceApp) &&
                 (S.defs.hasOwnProperty(S.normPath(u.path)) || S.cache.hasOwnProperty(S.normPath(u.path)) ||
                  S.snapFiles.hasOwnProperty(S.normPath(u.path)));
        if (!ok || S.cfg.serviceStart === 'fail') {
          S.log('service', { op: 'start-fail', uri: o && o.uri });
          if (o && typeof o.fail === 'function') { S.guard('serviceStart fail', o.fail, o, [{ code: -1, msg: 'no such service' }]); }
          return;
        }
        if (S.cfg.serviceStart === 'silent') { S.log('service', { op: 'start-silent', uri: o.uri }); return; }
        name = S.normPath(u.path);
        rec = S.services[o.uri];
        if (!rec) {
          rec = S.services[o.uri] = { name: name, mod: null };
          if (S.defs.hasOwnProperty(name)) {
            S.guard('service load ' + name, function () { rec.mod = S.exec(name, true).exports; }, null, []);
          } else if (S.cache.hasOwnProperty(name)) {
            rec.mod = S.cache[name].exports;
          } else if (S.snapFiles.hasOwnProperty(name)) {
            S.guard('service load ' + name, function () { rec.mod = S.loadSnap(name).exports; }, null, []);
          }
          S.log('service', { op: 'create', uri: o.uri });
          callHook(rec.mod, 'onCreate', [], name);
        }
        S.log('service', { op: 'start', uri: o.uri, arg: S.brief(o.arg) });
        callHook(rec.mod, 'onStartCommand', [o.arg], name);
        if (typeof o.success === 'function') { S.guard('serviceStart success', o.success, o, [0]); }
      });
    },
    serviceStop: function (o) {
      var rec = o && S.services[o.uri];
      S.call('app.serviceStop', arguments);
      S.later.push(function () {
        if (!rec) { return; }
        callHook(rec.mod, 'onDestory', [], rec.name);
        delete S.services[o.uri];
      });
    }
  };
  G.app = app;
  // fill the rest of pm.* / app.* from sys_api.json globals as recording stubs (called by driver.js)
  // (snapshot runs also get guess stubs for every literal name, so firmware calls nobody described yet are
  // recorded instead of throwing 'Expected a function')
  S.fillGlobals = function () {
    var gl = (S.api && S.api.globals) || {}, nm, st, k, names = ['pm', 'app'], i;
    for (i = 0; i < names.length; i++) {
      nm = names[i];
      if (gl.hasOwnProperty(nm)) {
        st = S.autoStub(nm, { exports: gl[nm] });
        for (k in st) { if (st.hasOwnProperty(k) && !(k in G[nm])) { G[nm][k] = st[k]; } }
      }
      if (S.cfg.guessNames) {
        st = S.autoStub(nm, { exports: S.guessSpec() });
        for (k in st) { if (st.hasOwnProperty(k) && !(k in G[nm])) { G[nm][k] = st[k]; } }
      }
    }
  };

  // ------------------------------------------------------------------------------------------ launch
  // App part of a launch: load app.js (source) or take the App() def its snapshot registered, then onLaunch.
  // Snapshot runs call this from the glue right after app.js loaded, so page top-level code (which runs at startup
  // there) sees app.getInstance() and whatever onLaunch set up, as it would on the watch.
  S.launchApp = function (opts) {
    if (S.defs.hasOwnProperty('app')) {
      S.appDef = null;
      S.guard('load app.js', function () { S.exec('app', true); }, null, []);
    } else if (!S.appDef && S.snapFiles.hasOwnProperty('app')) {
      var ran = false;
      S.guard('load app.js', function () { S.loadSnap('app'); ran = true; }, null, []);
      if (!ran) {                               // the watch logs "js run fail: app.js" and opens nothing [C]
        S.appDef = null;
        S.log('app', { op: 'launch failed', why: 'js run fail: app.js' });
        return false;
      }
    }
    if (!S.appDef && !S.defs.hasOwnProperty('app') && !S.snapFiles.hasOwnProperty('app')) {
      throw new Error('watch_sim: app.js missing');
    }
    if (!S.appDef) { S.log('error', { where: 'app.js', error: 'app.js did not call App({...})' }); S.appDef = {}; }
    S.appInst = S.appDef;                       // app.getInstance() returns the App object itself [I]
    S.running = true;
    S.appLaunched = true;
    S.log('app', { op: 'launch' });
    callHook(S.appInst, 'onLaunch', [opts || {}], 'App');
    S.flush();
  };
  S.launch = function (opts) {
    var first;
    if ((!S.appLaunched || !S.running) && S.launchApp(opts) === false) { return; }
    first = S.appInst.page || S.cfg.firstPage || 'pages/main/main';
    S.loadPage(first, undefined);
    callHook(S.appInst, 'onShow', [opts || {}], 'App');
    S.flush();
  };

  // ------------------------------------------------------------------------------------------ input
  function handler(pg, w, attr) {
    var m = w.attrs[attr], f = pg.inst[m];
    if (typeof f !== 'function') {
      S.log('warn', { what: attr + ' handler missing on page', handler: m, id: w.id, page: pg.name });
      return null;
    }
    return m;
  }
  // tap at x,y: the topmost visible widget with bindtap gets {type:'tap', target:{id}, x, y} [C e.target.id,
  // e.type === 'tap' in Timer/Calculator handlers; x/y field names I]
  S.tapAt = function (x, y, label) {
    var pg = S.top(), w, m, ev;
    if (!pg) { S.log('input', { what: 'tap', x: x, y: y, result: 'no page' }); return false; }
    w = hit(pg, x, y, 'bindtap');
    if (!w) { S.log('input', { what: 'tap', x: x, y: y, target: label, result: 'nothing tappable here' }); return false; }
    ev = { type: S.tapType || 'tap', target: { id: w.id }, currentTarget: { id: w.id }, x: x, y: y, timeStamp: S.now };
    if (pg.fn[w.id] && pg.fn[w.id].ontap) {                 // handler registered with setData({id:{ontap:fn}}) [C]
      S.log('input', { what: 'tap', x: x, y: y, target: label, id: w.id, handler: 'ontap (setData)' });
      S.guard(pg.name + '.' + w.id + '.ontap', pg.fn[w.id].ontap, pg.inst, [ev]);
      S.flush();
      return true;
    }
    m = handler(pg, w, 'bindtap');
    S.log('input', { what: 'tap', x: x, y: y, target: label, id: w.id, handler: m });
    if (!m) { return false; }
    S.guard(pg.name + '.' + m, pg.inst[m], pg.inst, [ev]);
    S.flush();
    return true;
  };
  // touch sequence (touchstart, touchmove..., touchend) to the topmost visible widget with bindtouch at the start
  // point (normally the page root) [I event names/fields; see docs/watch-sim.md].  dragExit is sent first for a
  // swipe that starts at the left edge when S.cfg.edgeDragExit is set (touch.js treats dragExit as swipe right [C]).
  S.touchPath = function (pts, holdMs, label) {
    var pg = S.top(), r = touchSeq(pts, holdMs, label);
    if (pg && S.top() === pg && !pg.gone) { S.cardSwipe(pg, pts); }
    return r;
  };
  // card widgets page themselves on a swipe (firmware, not JS): the innermost visible card under the start point
  // whose axis matches moves one page (up/left = next) and its bindchange handler gets {type:'start'} then
  // {type:'change', target:{id}, detail:{value: newIndex}} [C newMovingPage.onchangeCardBack reads e.type 'start' /
  // 'change', e.target.id, e.detail.value; order/'start' payload I].  Wraps around unless setData {looping:false}
  // [I: the app turns looping off for swimming, so on is taken as the default].
  S.cardSwipe = function (pg, pts) {
    var a = pts[0], b = pts[pts.length - 1], dx = b[0] - a[0], dy = b[1] - a[1], vert = Math.abs(dy) > Math.abs(dx),
        o = pg.tree.order, i, w, ab, pages, cur, nx, ov, f, loop;
    if (Math.max(Math.abs(dx), Math.abs(dy)) < 50) { return false; }
    for (i = o.length - 1; i >= 0; i--) {
      w = o[i];
      if (w.type !== 'card' || (w.cdir === 2) !== vert) { continue; }
      ab = absOf(pg, w);
      if (!ab.visible || !(a[0] >= ab.x && a[0] < ab.x + ab.w && a[1] >= ab.y && a[1] < ab.y + ab.h)) { continue; }
      pages = dynPages(pg, w.id);
      if (pages.length < 2) { continue; }
      cur = (pg.cardIdx && pg.cardIdx[w.id]) || 0;
      nx = cur + ((vert ? dy : dx) < 0 ? 1 : -1);
      ov = pg.ov[w.id] || {};
      loop = ov.looping !== false && ov.looping !== 'false';
      if (nx < 0 || nx >= pages.length) {
        if (!loop) { S.log('input', { what: 'card swipe', id: w.id, result: 'at end' }); return true; }
        nx = (nx + pages.length) % pages.length;
      }
      S.cardSelect(pg, w.id, nx);
      S.log('input', { what: 'card swipe', id: w.id, from: cur, to: nx, pages: pages.length });
      f = w.attrs && w.attrs.bindchange;
      if (f && typeof pg.inst[f] === 'function') {
        S.guard(pg.name + '.' + f, pg.inst[f], pg.inst, [{ type: 'start', target: { id: w.id }, detail: { value: cur } }]);
        S.guard(pg.name + '.' + f, pg.inst[f], pg.inst, [{ type: 'change', target: { id: w.id }, detail: { value: nx } }]);
      }
      S.flush();
      return true;
    }
    return false;
  };
  function touchSeq(pts, holdMs, label) {
    var pg = S.top(), w, m, i, dt, send;
    if (!pg) { return false; }
    w = hit(pg, pts[0][0], pts[0][1], 'bindtouch');
    if (!w) { S.log('input', { what: label, result: 'no bindtouch widget' }); return false; }
    m = handler(pg, w, 'bindtouch');
    S.log('input', { what: label, id: w.id, handler: m, from: pts[0], to: pts[pts.length - 1] });
    if (S.cfg.edgeDragExit && label === 'swipe right' && pts[0][0] < 40) {   // firmware edge-back event [I]
      S.guard(pg.name + '.' + m, pg.inst[m], pg.inst, [{ type: 'dragExit', target: { id: w.id }, touchs: [] }]);
      S.flush();
      return true;
    }
    if (!m) { return false; }
    send = function (type, p) {
      var cur = S.top();
      if (cur !== pg || pg.gone) { return; }       // page changed mid-gesture: the rest goes nowhere
      // touch.js reads e.touchs[0].{type,x,y} and e.type === 'dragExit' [C decoded]; e.type for the other
      // events and the target field are [I]
      S.guard(pg.name + '.' + m, pg.inst[m], pg.inst,
              [{ type: type, target: { id: w.id }, touchs: [{ type: type, x: p[0], y: p[1] }], timeStamp: S.now }]);
    };
    dt = pts.length > 1 ? Math.floor((holdMs || 150) / (pts.length - 1)) : (holdMs || 0);
    send('touchstart', pts[0]);
    for (i = 1; i < pts.length; i++) {
      S.advance(dt);
      send('touchmove', pts[i]);
    }
    if (pts.length === 1 && holdMs) { S.advance(holdMs); }
    send('touchend', pts[pts.length - 1]);
    S.flush();
    return true;
  }
})(__sim);
