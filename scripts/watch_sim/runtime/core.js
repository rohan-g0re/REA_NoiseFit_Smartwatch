// watch_sim runtime: core (event log, virtual clock, timers, Date, console, module registry).
// ES5.1 only, host-agnostic: runs in Node (scripts/watch_sim/host_node.js, a vm context) and in a host JerryScript
// (one bundle built by scripts/watch_sim.py, output through print).  The host must define, before this file:
//   __host = { emit: function (line) {...}, name: 'node' | 'jerry' }
// Everything the simulator knows lives on the global __sim; the other runtime files add to it.
// Load order (watch_sim.py RUNTIME_FILES): core.js, storage.js, ui.js, mods.js, driver.js.
var __sim = (function (G) {
  'use strict';
  var S = {};
  S.G = G;
  S.cfg = {};                           // filled by the config script (watch_sim.py) before driver.js runs
  S.t0 = 0;                             // virtual clock at start (ms since epoch)
  S.now = 0;                            // virtual clock (ms since epoch)
  S.nlog = 0;
  S.step = -1;

  // ---------------------------------------------------------------------------------------------- output
  S.out = function (obj) {
    __host.emit('@@SIM ' + JSON.stringify(obj));
  };
  // one log event: {k: kind, t: ms since start, s: step, ...fields}
  S.log = function (kind, fields) {
    var e = { k: kind, t: S.now - S.t0, s: S.step }, key;
    if (fields) { for (key in fields) { if (fields.hasOwnProperty(key)) { e[key] = fields[key]; } } }
    S.nlog++;
    S.out(e);
  };
  // safe, short JSON of call arguments (functions -> "fn", cycles cut, long strings trimmed)
  S.brief = function (v, depth) {
    var out, k, i, n = 0;
    depth = depth || 0;
    if (typeof v === 'function') { return 'fn'; }
    if (v === undefined) { return '(undefined)'; }
    if (v === null || typeof v !== 'object') {
      if (typeof v === 'string' && v.length > 400) { return v.slice(0, 400) + '...'; }
      return v;
    }
    if (depth > 4) { return '{...}'; }
    if (v instanceof Array) {
      out = [];
      for (i = 0; i < v.length && i < 50; i++) { out.push(S.brief(v[i], depth + 1)); }
      return out;
    }
    out = {};
    for (k in v) {
      if (v.hasOwnProperty(k)) {
        if (++n > 60) { out['...'] = '...'; break; }
        out[k] = S.brief(v[k], depth + 1);
      }
    }
    return out;
  };
  S.args = function (a) {
    var r = [], i;
    for (i = 0; i < a.length; i++) { r.push(S.brief(a[i])); }
    return r;
  };
  // record a native call; returns nothing
  S.call = function (name, args, extra) {
    var f = { fn: name, args: S.args(args || []) }, k;
    if (extra) { for (k in extra) { if (extra.hasOwnProperty(k)) { f[k] = extra[k]; } } }
    S.log('call', f);
  };
  S.errText = function (e) {
    var s;
    try { s = (e && e.stack) ? String(e.stack) : String(e); } catch (x) { s = 'error'; }
    return s.length > 2000 ? s.slice(0, 2000) : s;
  };
  // run fn guarded; an exception becomes an 'error' event (the watch prints it and goes on [I])
  S.guard = function (where, fn, self, args) {
    try {
      return fn.apply(self, args || []);
    } catch (e) {
      S.log('error', { where: where, error: S.errText(e) });
      return undefined;
    }
  };

  // ---------------------------------------------------------------------------------------------- Date
  // new Date() / Date.now() read the virtual clock; everything else is the real Date (instanceof still works).
  var RealDate = G.Date;
  S.RealDate = RealDate;
  function SimDate(a, b, c, d, e, f, g) {
    var n = arguments.length;
    if (!(this instanceof SimDate)) { return new RealDate(S.now).toString(); }
    if (n === 0) { return new RealDate(S.now); }
    if (n === 1) { return new RealDate(a); }
    return new RealDate(a, b, n > 2 ? c : 1, n > 3 ? d : 0, n > 4 ? e : 0, n > 5 ? f : 0, n > 6 ? g : 0);
  }
  SimDate.prototype = RealDate.prototype;
  SimDate.UTC = RealDate.UTC;
  SimDate.parse = RealDate.parse;
  SimDate.now = function () { return S.now; };
  G.Date = SimDate;

  // ---------------------------------------------------------------------------------------------- timers
  // Virtual timer queue: nothing runs until the driver advances the clock (S.advance) or settles a step.
  S.timers = [];
  S.nextTimer = 1;
  S.timerFires = 0;
  function addTimer(fn, ms, args, repeat, kind) {
    var id = S.nextTimer++;
    ms = Number(ms);
    if (!(ms >= 0)) { ms = 0; }
    S.timers.push({ id: id, at: S.now + ms, ms: ms, fn: fn, args: args, repeat: repeat });
    S.log('timer', { op: kind, id: id, ms: ms });
    return id;
  }
  function clearTimer(id, kind) {
    var i;
    for (i = 0; i < S.timers.length; i++) {
      if (S.timers[i].id === id) { S.timers.splice(i, 1); S.log('timer', { op: kind, id: id }); return; }
    }
    S.log('timer', { op: kind, id: id, missing: true });
  }
  G.setTimeout = function (fn, ms) {
    return addTimer(fn, ms, Array.prototype.slice.call(arguments, 2), false, 'setTimeout');
  };
  G.setInterval = function (fn, ms) {
    return addTimer(fn, ms, Array.prototype.slice.call(arguments, 2), true, 'setInterval');
  };
  G.clearTimeout = function (id) { clearTimer(id, 'clearTimeout'); };
  G.clearInterval = function (id) { clearTimer(id, 'clearInterval'); };
  // run every timer due at or before now + ms, in time order (ties: creation order); the clock ends at now + ms
  S.advance = function (ms) {
    var target = S.now + (ms > 0 ? ms : 0), best, i, t, guard = 0;
    for (;;) {
      best = null;
      for (i = 0; i < S.timers.length; i++) {
        t = S.timers[i];
        if (t.at <= target && (best === null || t.at < best.at || (t.at === best.at && t.id < best.id))) { best = t; }
      }
      if (best === null) { break; }
      if (++guard > 20000) { S.log('error', { where: 'timers', error: 'more than 20000 timer callbacks in one advance' }); break; }
      if (best.at > S.now) { S.now = best.at; }
      if (best.repeat) {
        best.at = S.now + (best.ms > 0 ? best.ms : 1);
      } else {
        for (i = 0; i < S.timers.length; i++) { if (S.timers[i] === best) { S.timers.splice(i, 1); break; } }
      }
      S.timerFires++;
      if (typeof best.fn === 'function') {
        S.guard('timer ' + best.id, best.fn, G, best.args);
      }
      S.flush();
    }
    S.now = target;
  };
  // deferred actions (navigation requested inside a handler runs after it returns)
  S.later = [];
  S.flush = function () {
    var n = 0, f;
    while (S.later.length && n++ < 100) {
      f = S.later.shift();
      S.guard('deferred', f, null, []);
    }
  };

  // ------------------------------------------------------------------------------------- other global natives
  // crown (rotary encoder) listeners and unrequire [sys_api.json global_functions]; the driver's 'crown' step
  // calls the registered callbacks
  S.encoderSubs = [];
  S.encoderNext = 1;
  G.onEncoderChanged = function (fn) {             // returns a handle for offEncoderChanged [C sys_api]
    var h = S.encoderNext++;
    S.call('onEncoderChanged', arguments);
    if (typeof fn === 'function') { S.encoderSubs.push({ h: h, fn: fn }); }
    return h;
  };
  G.offEncoderChanged = function (x) {
    var i;
    S.call('offEncoderChanged', arguments);
    for (i = S.encoderSubs.length - 1; i >= 0; i--) {
      if (S.encoderSubs[i].h === x || S.encoderSubs[i].fn === x || x === undefined || x === null) { S.encoderSubs.splice(i, 1); }
    }
  };
  G.unrequire = function (id) { S.call('unrequire', arguments); };

  // ---------------------------------------------------------------------------------------------- console
  function cat(a) {
    var r = [], i;
    for (i = 0; i < a.length; i++) {
      try { r.push(typeof a[i] === 'string' ? a[i] : JSON.stringify(a[i])); } catch (e) { r.push(String(a[i])); }
    }
    return r.join(' ');
  }
  G.console = {
    log: function () { S.log('console', { level: 'log', text: cat(arguments) }); },
    info: function () { S.log('console', { level: 'info', text: cat(arguments) }); },
    warn: function () { S.log('console', { level: 'warn', text: cat(arguments) }); },
    error: function () { S.log('console', { level: 'error', text: cat(arguments) }); },
    debug: function () { S.log('console', { level: 'debug', text: cat(arguments) }); },
    dir: function () { S.log('console', { level: 'dir', text: cat(arguments) }); }
  };
  if (typeof G.print !== 'function' || __host.name !== 'jerry') {
    G.print = function () { S.log('console', { level: 'print', text: cat(arguments) }); };
  }

  // ---------------------------------------------------------------------------------------------- modules
  // App files are registered with S.define(name, fn) by the loader (Node host or the jerry bundle); fn is the
  // file's source wrapped as function (module, exports, require) { 'use strict'; ... } (app_build.py compiles every
  // .js with jerry-snapshot generate --strict).  name = app-root relative path without '.js'.
  S.defs = {};
  S.cache = {};
  S.sys = {};                           // hand-written system module mocks (mods.js)
  S.api = null;                         // sys_api.json (auto stubs for everything else)
  S.define = function (name, fn) { S.defs[name] = fn; };
  function normPath(id, from) {
    var parts, out = [], i, base;
    id = String(id).replace(/\\/g, '/');
    if (id.slice(-3) === '.js') { id = id.slice(0, -3); }
    if (id.charAt(0) === '/') { id = id.slice(1); }
    if (id.slice(0, 2) === './' || id.slice(0, 3) === '../') {
      base = from ? from.split('/').slice(0, -1) : [];
      parts = base.concat(id.split('/'));
    } else {
      parts = id.split('/');
    }
    for (i = 0; i < parts.length; i++) {
      if (parts[i] === '.' || parts[i] === '') { continue; }
      if (parts[i] === '..') { if (out.length) { out.pop(); } continue; }
      out.push(parts[i]);
    }
    return out.join('/');
  }
  S.normPath = normPath;
  // run one app file; returns its module object
  S.exec = function (name, fresh) {
    var m = { exports: {}, id: name }, fn = S.defs[name];
    if (!fn) { throw new Error('watch_sim: no app file ' + name); }
    if (!fresh) { S.cache[name] = m; }
    fn.call(undefined, m, m.exports, S.makeRequire(name));
    return m;
  };
  S.makeRequire = function (from) {
    return function require(id) { return S.require(id, from); };
  };
  S.require = function (id, from) {
    var n = normPath(id, from), m, sysName;
    if (!S.defs.hasOwnProperty(n) && S.cache.hasOwnProperty(n)) { return S.cache[n].exports; }   // snapshot-loaded
    if (S.snapFiles.hasOwnProperty(n) && S.snapFiles[n].kind !== 'page') { return S.loadSnap(n).exports; }   // lazy
    sysName = String(id).replace(/^\/?system\/lib\/js\//, '').replace(/\.js$/, '');
    if (!S.cache.hasOwnProperty('lib:' + sysName) && S.snapFiles.hasOwnProperty('lib:' + sysName)) {
      return S.loadSnap('lib:' + sysName).exports;
    }
    if (S.defs.hasOwnProperty(n)) {
      if (S.cache.hasOwnProperty(n)) { return S.cache[n].exports; }
      S.log('require', { id: String(id), from: from, file: n });
      m = S.exec(n, false);
      return m.exports;
    }
    sysName = String(id).replace(/^\/?system\/lib\/js\//, '').replace(/\.js$/, '');
    if (S.cache.hasOwnProperty('lib:' + sysName)) { return S.cache['lib:' + sysName].exports; }   // real SDK snapshot
    if (S.sys.hasOwnProperty(sysName)) {
      if (!S.cache.hasOwnProperty('sys:' + sysName)) {
        S.cache['sys:' + sysName] = { exports: S.sys[sysName]() };
        // members the hand mock does not model: recording stubs from sys_api.json
        if (S.api && S.api.modules && S.api.modules.hasOwnProperty(sysName) && typeof S.cache['sys:' + sysName].exports === 'object') {
          S.autoStub(sysName, S.api.modules[sysName], S.cache['sys:' + sysName].exports);
        }
        S.log('require', { id: String(id), from: from, sys: sysName, mock: 'hand' });
      }
      return S.cache['sys:' + sysName].exports;
    }
    if (S.api && S.api.modules && S.api.modules.hasOwnProperty(sysName)) {
      if (!S.cache.hasOwnProperty('sys:' + sysName)) {
        S.cache['sys:' + sysName] = { exports: S.autoStub(sysName, S.api.modules[sysName]) };
        S.log('require', { id: String(id), from: from, sys: sysName, mock: 'auto' });
      }
      return S.cache['sys:' + sysName].exports;
    }
    // snapshot apps: a native module nobody described yet gets a stub whose methods are the identifier-like string
    // literals of the loaded snapshots (watch_sim.py cfg.guessNames); every call is logged with stub:'auto'
    if (S.cfg.guessNames && !/^modules\//.test(n)) {
      if (!S.cache.hasOwnProperty('sys:' + sysName)) {
        S.cache['sys:' + sysName] = { exports: S.autoStub(sysName, { exports: S.guessSpec() }) };
        S.log('require', { id: String(id), from: from, sys: sysName, mock: 'guess' });
      }
      return S.cache['sys:' + sysName].exports;
    }
    S.log('require', { id: String(id), from: from, missing: true });
    throw new Error('Cannot find module \'' + id + '\'');
  };
  S.guessSpec = function () {
    var ex = {}, i, g = S.cfg.guessNames || [];
    for (i = 0; i < g.length; i++) { ex[g[i]] = {}; }
    return ex;
  };
  // Object.assign: stock faces call it (bolt01 returnItem) so the watch firmware provides it although the engine is
  // ES5.1 [C]; host jerry (es5.1 profile) and the Node context (ES2015 removed) lack it
  if (typeof Object.assign !== 'function') {
    Object.defineProperty(Object, 'assign', { writable: true, configurable: true, value: function (t) {
      var i, k, s;
      if (t === null || t === undefined) { throw new TypeError('Cannot convert undefined or null to object'); }
      t = Object(t);
      for (i = 1; i < arguments.length; i++) {
        s = arguments[i];
        if (s !== null && s !== undefined) { for (k in s) { if (Object.prototype.hasOwnProperty.call(s, k)) { t[k] = s[k]; } } }
      }
      return t;
    } });
  }

  // recording stub from a sys_api.json module entry: functions record the call and return ret_default.
  // Markers [sys_api.json _doc.conventions]: '<Name>' = stub object built from ret_methods, 'self' = chainable,
  // '<function>' = no-op function, '<current page this>' = top page, '<module>' = the stub itself.
  // ret_default_by_key picks a value by the call's key (first string arg, or .datatype/.key/.hub/.pool of an
  // options object).  cfg.native = {"mod.fn": value, "mod.fn:key": value} overrides both.
  // on*/subscribe* calls register their callback in S.subs so the driver can fire events ('fire' step).
  S.subs = {};
  function callKey(a) {
    var o = a[0];
    if (typeof o === 'string' || typeof o === 'number') { return String(o); }
    if (o && typeof o === 'object') {
      if (o.datatype !== undefined) { return String(o.datatype); }
      if (o.key !== undefined) { return String(o.key); }
      if (o.hub !== undefined) { return String(o.hub) + (o.channel !== undefined ? '.' + o.channel : ''); }
      if (o.pool !== undefined) { return String(o.pool); }
    }
    return undefined;
  }
  S.callKey = callKey;
  function copyVal(r) { return (r && typeof r === 'object') ? JSON.parse(JSON.stringify(r)) : r; }
  S.autoStub = function (name, spec, self) {
    var o = self || {}, ex = (spec && spec.exports) || spec || {}, k;
    function retOf(fname, d, a) {
      var key = callKey(a), nat = S.cfg.native || {}, full = name + '.' + fname, r;
      if (key !== undefined && nat.hasOwnProperty(full + ':' + key)) { return copyVal(nat[full + ':' + key]); }
      if (nat.hasOwnProperty(full)) { return copyVal(nat[full]); }
      if (!d) { return undefined; }
      if (key !== undefined && d.ret_default_by_key && d.ret_default_by_key.hasOwnProperty(key)) { r = d.ret_default_by_key[key]; }
      else { r = d.hasOwnProperty('ret_default') ? d.ret_default : undefined; }
      if (r === null) { return undefined; }
      if (r === 'self') { return o; }
      if (r === '<function>') { return function () {}; }
      if (r === '<current page this>') { var t = S.top && S.top(); return t ? t.inst : null; }
      if (r === '<module>') { return o; }
      if (typeof r === 'string' && /^<[A-Za-z]+>$/.test(r) && d.ret_methods) { return S.autoStub(full + '()', { exports: d.ret_methods }); }
      return copyVal(r);
    }
    // one shared function, bound per member: a closure per member would keep one live scope per member whose
    // binding names ('fname', 'd') are ref-counted strings; past ~8190 stubs (pm + app + a few modules of guess
    // stubs in a big app) the host jerry dies with ERR_REF_COUNT_LIMIT (exit 12) [host]
    function invoke(fname, d) {
      var a = Array.prototype.slice.call(arguments, 2), r = retOf(fname, d, a), i, cb, fn, key, ok;
        S.call(name + '.' + fname, a, { stub: 'auto' });
        if (/^(on[A-Z]|subscribe)/.test(fname)) {    // also plain subscribe (system.keypad.subscribe({callback})) [C]
          fn = typeof a[0] === 'function' ? a[0] : (typeof a[1] === 'function' ? a[1] :
               (a[0] && typeof a[0].callback === 'function' ? a[0].callback : null));
          if (fn) {
            key = callKey(a);
            if (!S.subs[name + '.' + fname]) { S.subs[name + '.' + fname] = []; }
            S.subs[name + '.' + fname].push({ key: key, fn: fn, obj: a[0] });
          }
          return r;
        }
        if (/^(off[A-Z]|unsubscribe)/.test(fname)) {
          var on = name + '.' + fname.replace(/^off/, 'on').replace(/^unsubscribe/, 'subscribe'), L = S.subs[on] || [], j;
          for (j = L.length - 1; j >= 0; j--) { if (L[j].obj === a[0] || L[j].fn === a[0] || L[j].fn === a[1]) { L.splice(j, 1); } }
          return r;
        }
        // callback-object style ({success, fail, complete}): answer success(ret) / complete() later
        for (i = 0; i < a.length; i++) {
          if (a[i] && typeof a[i] === 'object' && (typeof a[i].success === 'function' || typeof a[i].complete === 'function')) {
            cb = a[i];
            // success gets the return value, or the export's success_arg (sys_api.json) when it has one
            ok = d && d.hasOwnProperty('success_arg') ? copyVal(d.success_arg) : r;
            S.later.push(function () {
              if (typeof cb.success === 'function') { S.guard(name + '.' + fname + ' success', cb.success, cb, [ok]); }
              if (typeof cb.complete === 'function') { S.guard(name + '.' + fname + ' complete', cb.complete, cb, []); }
            });
            break;
          }
        }
        return r;
    }
    for (k in ex) {
      if (ex.hasOwnProperty(k) && !(k in o)) {
        if (ex[k] && typeof ex[k] === 'object' && ex[k].hasOwnProperty('value')) { o[k] = ex[k].value; } else { o[k] = invoke.bind(null, k, ex[k]); }
      }
    }
    return o;
  };
  // deliver an event to callbacks registered through an auto stub: S.fire('service.health.subscribeValueChange',
  // 'target.steps', {changevalue: 1234}).  key null/undefined = every registration.
  S.fire = function (sub, key, ev) {
    var L = (S.subs[sub] || []).slice(), i, n = 0;
    for (i = 0; i < L.length; i++) {
      if (key === undefined || key === null || key === '' || L[i].key === String(key)) {
        n++;
        S.guard(sub + ' callback', L[i].fn, L[i].obj || null, [ev]);
      }
    }
    S.log('fire', { sub: sub, key: key, ev: S.brief(ev), delivered: n });
    return n;
  };

  // ---------------------------------------------------------------------------------------------- snapshots
  // Compiled watch files (JerryScript v17 snapshots) are zero-argument strict IIFEs that read the free globals
  // `module` and `require` and call App()/Page() at load time [C docs/watch-sim.md].  The host jerry runs all
  // snapshots up front, so watch_sim.py interleaves them with one tiny glue snapshot that calls S.glue(): it closes
  // the file just run (keeps its module.exports: app module, service, or real /system/lib/js lib) and opens the next
  // one from S.snapOrder ([{name, kind: 'lib'|'module'|'service'|'app'|'page'}]), setting module/require for it.
  S.snapOrder = [];
  S.snapPos = 0;
  S.loading = null;
  S.glue = function () {
    var cur = S.loading, nx;
    if (cur) {
      if (cur.kind === 'lib') { S.cache['lib:' + cur.name] = G.module; }
      else if (cur.kind === 'module' || cur.kind === 'service') { S.cache[cur.name] = G.module; }
      S.log('snapshot', { op: 'loaded', name: cur.name, kind: cur.kind,
                          exports: G.module && G.module.exports ? Object.keys(G.module.exports).length : 0 });
      if (cur.kind === 'app' && S.cfg.launch !== false) { S.step = 0; S.guard('launch', S.launchApp, S, [S.cfg.launchArg || {}]); }
    }
    nx = S.snapOrder[S.snapPos++] || null;
    S.loading = nx;
    if (nx) {
      G.module = { exports: {}, id: nx.name };
      G.require = S.makeRequire(nx.kind === 'lib' ? null : nx.name);
      if (S.cfg.traceSnapshots) { S.log('snapshot', { op: 'run', name: nx.name, kind: nx.kind }); }
    }
  };
  // Lazy snapshot loading (host jerry built with `jerry_build_win.py --heap N`, which adds the global
  // simLoadSnapshot(path)): nothing but the prelude runs up front; app.js runs at launch, a module / SDK lib at its
  // first require(), a page each time it is loaded -- the order the firmware runs them in [I: require() executing
  // the file at call time is the CommonJS model the snapshots' free `module`/`require` globals imply].
  // S.snapFiles = {name: {kind, path}}; names as in snapOrder, SDK libs as 'lib:<name>'.
  S.snapFiles = {};
  // what the firmware has done to shared SDK lib state before an app runs [I]: musicGlobalData.RingtonePlayer is {}
  // in the lib and becomes a system.audio player in PlayerManagement.onCreateAudio (run by the system at boot);
  // without it the stock Sport startPage dies in its 3-2-1 beep (RingtonePlayer.getPlayState is not a function)
  S.libInit = {
    musicGlobalData: function (ex) {
      if (ex && ex.RingtonePlayer && typeof ex.RingtonePlayer.getPlayState !== 'function') {
        ex.RingtonePlayer = S.require('system.audio', null).create();
      }
    }
  };
  S.loadSnap = function (key) {
    var f = S.snapFiles[key], name = key.replace(/^lib:/, ''), m = { exports: {}, id: name },
        saveM = G.module, saveR = G.require, saveL = S.loading, ret;
    if (f.kind !== 'page' && f.kind !== 'app') {
      if (S.cache.hasOwnProperty(key)) { return S.cache[key]; }
      S.cache[key] = m;                               // before running: a require cycle gets the partial module
    }
    G.module = m;
    G.require = S.makeRequire(f.kind === 'lib' ? null : name);
    S.loading = { name: name, kind: f.kind };
    if (S.cfg.traceSnapshots) { S.log('snapshot', { op: 'run', name: name, kind: f.kind, lazy: true }); }
    try {
      ret = G.simLoadSnapshot(f.path);
    } finally {
      m = G.module;
      G.module = saveM;
      G.require = saveR;
      S.loading = saveL;
    }
    // the firmware's require() rejects a file whose top level does not return an object: the watch logged
    // "TypeError: Module invalid: /modulem/app" for a copy of app.js (its IIFE returns undefined) required as a
    // module [C 2026-12-21 system.log]; every stock module ends `return module.exports` [C, all 260 snapshots]
    if (f.kind === 'module' && (ret === null || (typeof ret !== 'object' && typeof ret !== 'function'))) {
      delete S.cache[key];
      throw new TypeError('Module invalid: /' + name);
    }
    if (f.kind !== 'page' && f.kind !== 'app') { S.cache[key] = m; }
    if (f.kind === 'lib' && S.libInit.hasOwnProperty(name)) { S.guard('libInit ' + name, S.libInit[name], null, [m.exports]); }
    S.log('snapshot', { op: 'loaded', name: name, kind: f.kind, lazy: true,
                        exports: m && m.exports && typeof m.exports === 'object' ? Object.keys(m.exports).length : 0 });
    return m;
  };

  return S;
})(this);
