// watch_sim runtime: step driver.  ES5.1, host-agnostic.  Runs last; watch_sim.py has already set
// __sim.cfg (config), __sim.layouts, __sim.api and registered the app files with __sim.define.
// S.main(steps) launches the app and runs the steps; after every step it settles (runs due timers for cfg.settleMs
// of virtual time) and emits one {k:'frame'} line with the top page's override map (rendered by watch_sim.py).
(function (S) {
  'use strict';
  var W = 410, H = 502;

  function words(s) {
    // 'chatBtn' / 'btn_chat' / 'BTN-CHAT' -> sorted lower-case word list 'btn chat'
    return String(s).replace(/([a-z0-9])([A-Z])/g, '$1 $2').toLowerCase().split(/[^a-z0-9]+/)
      .filter(function (x) { return x.length > 0; }).sort().join(' ');
  }
  // a step target -> {x, y, id, how} on the top page, or null
  S.resolve = function (target) {
    var pg = S.top(), m, o, i, w, a, t = String(target), lw = t.toLowerCase(), cands = [], k, txt;
    if (!pg) { return null; }
    m = /^\s*(-?\d+)\s*[, ]\s*(-?\d+)\s*$/.exec(t);
    if (m) { return { x: +m[1], y: +m[2], how: 'xy' }; }
    o = pg.tree.order;
    function centre(w2, how) {
      var b = S.absOf(pg, w2);
      return { x: Math.floor(b.x + b.w / 2), y: Math.floor(b.y + b.h / 2), id: w2.id, how: how, visible: b.visible };
    }
    if (pg.tree.ws.hasOwnProperty(t)) { return centre(pg.tree.ws[t], 'id'); }
    for (i = 0; i < o.length; i++) { if (String(o[i].id).toLowerCase() === lw) { return centre(o[i], 'id (case)'); } }
    for (i = 0; i < o.length; i++) { if (o[i].id !== undefined && words(o[i].id) === words(t)) { cands.push(o[i]); } }
    if (cands.length) { return centre(cands[cands.length - 1], 'id (words)'); }
    // handler name: 'onChatTap' or 'chat' -> the widget whose bindtap handler matches
    for (i = o.length - 1; i >= 0; i--) {
      w = o[i];
      if (w.attrs && w.attrs.bindtap) {
        k = String(w.attrs.bindtap).toLowerCase();
        if (k === lw || k === 'on' + lw + 'tap' || k === 'on' + lw) { return centre(w, 'handler'); }
      }
    }
    // visible text (current value or layout text), exact then substring, topmost visible first
    for (k = 0; k < 2; k++) {
      for (i = o.length - 1; i >= 0; i--) {
        w = o[i];
        txt = pg.ov[w.id] && pg.ov[w.id].value !== undefined ? pg.ov[w.id].value : w.text;
        if (txt === undefined || txt === null || txt === '') { continue; }
        txt = String(S.tr(txt)).toLowerCase();
        a = S.absOf(pg, w);
        if (!a.visible) { continue; }
        if ((k === 0 && txt === lw) || (k === 1 && txt.indexOf(lw) >= 0)) { return centre(w, 'text'); }
      }
    }
    // id substring
    for (i = o.length - 1; i >= 0; i--) {
      if (o[i].id !== undefined && String(o[i].id).toLowerCase().indexOf(lw) >= 0) { return centre(o[i], 'id (substring)'); }
    }
    return null;
  };

  function swipePts(dir, from) {
    var x0 = from ? from[0] : 205, y0 = from ? from[1] : 251, d = 240, n = 6, pts = [], i, dx = 0, dy = 0;
    if (dir === 'right') { x0 = from ? x0 : 60; dx = d; }
    else if (dir === 'left') { x0 = from ? x0 : 350; dx = -d; }
    else if (dir === 'down') { y0 = from ? y0 : 120; dy = d; }
    else if (dir === 'up') { y0 = from ? y0 : 400; dy = -d; }
    else { return null; }
    for (i = 0; i <= n; i++) { pts.push([Math.round(x0 + dx * i / n), Math.round(y0 + dy * i / n)]); }
    return pts;
  }

  function frame(i, st, mark) {
    var pg = S.top(), stack = [], j;
    for (j = 0; j < S.stack.length; j++) { stack.push(S.stack[j].name); }
    S.out({ k: 'frame', i: i, cmd: st.label || st.text || st.cmd, t: S.now - S.t0, now: S.now, running: S.running,
            page: pg ? pg.name : null, root: pg ? pg.tree.root : null, stack: stack,
            ov: pg ? pg.ov : {}, dyn: pg && pg.dyn ? pg.dyn : null, mark: mark || null });
  }

  S.frame = frame;

  // one step; returns a mark for the frame (tap point / swipe path) or null
  S.doStep = function (st) {
    var r, pts, ms;
    switch (st.cmd) {
      case 'show':
        return null;
      case 'launch':
        if (!S.running) { S.launch(st.arg || {}); }
        return null;
      case 'tap':
      case 'longpress':
        r = S.resolve(st.target);
        if (!r) { S.log('input', { what: st.cmd, target: st.target, result: 'no such widget/text on ' + (S.top() ? S.top().name : 'no page') }); return null; }
        if (r.visible === false) { S.log('input', { what: st.cmd, target: st.target, id: r.id, note: 'target is hidden' }); }
        if (st.cmd === 'tap') { S.tapAt(r.x, r.y, st.target); }
        else { S.touchPath([[r.x, r.y]], st.ms || 1200, 'long press'); }
        return { type: st.cmd, x: r.x, y: r.y };
      case 'swipe':
        pts = swipePts(st.dir, st.from);
        if (!pts) { S.log('error', { where: 'step', error: 'swipe left|right|up|down' }); return null; }
        S.touchPath(pts, st.ms || 150, 'swipe ' + st.dir);
        return { type: 'swipe', path: [pts[0], pts[pts.length - 1]] };
      case 'back':                                    // the user's back gesture = swipe right on the page
        pts = swipePts('right', null);
        S.touchPath(pts, 150, 'swipe right');
        return { type: 'swipe', path: [pts[0], pts[pts.length - 1]] };
      case 'key':                                     // physical button: the firmware leaves the app [I]
        S.log('input', { what: 'key', note: 'apps do not handle the key; firmware returns to the watch face [I]' });
        S.exitApp('key');
        return null;
      case 'exit':
        S.exitApp('step exit');
        return null;
      case 'wait':
        S.advance(st.ms || 0);
        return null;
      case 'time':
        ms = st.ms - S.now;
        if (ms >= 0) { S.advance(ms); } else { S.now = st.ms; }
        return null;
      case 'msg':
        S.deliverMsg(st.text, st.reciver);
        return null;
      case 'notify':
        S.deliverNotif(st.ev || {});
        return null;
      case 'storage':
        if (st.remove) { S.G.systemStorage.removeItem(st.key); } else { S.G.systemStorage.setItem(st.key, st.value); }
        S.flush();
        return null;
      case 'bt':
        S.btSet(st.power === undefined ? null : st.power, st.link === undefined ? null : st.link);
        S.flush();
        return null;
      case 'crown':                                   // e.duration read by vibratorModule [C]; other fields [I]
        (function () {
          var L = S.encoderSubs.slice(), j;
          S.log('input', { what: 'crown', n: st.n, listeners: L.length });
          for (j = 0; j < L.length; j++) { S.guard('encoder callback', L[j].fn, null, [{ duration: st.n, value: st.n }]); }
        })();
        S.flush();
        return null;
      case 'fire':                                    // event to callbacks registered through an auto stub
        S.fire(st.sub, st.key, st.ev === undefined ? {} : st.ev);
        S.flush();
        return null;
      case 'dcm':                                     // a native writer (sport engine, GPS) updates system.dcm
        S.sys['system.dcm']().setItemSync({ pool: st.pool, key: st.key, data: st.value });
        S.flush();
        return null;
      case 'native':                                  // change what a native getter returns from now on
        if (!S.cfg.native) { S.cfg.native = {}; }
        S.cfg.native[st.name] = st.value;
        return null;
      case 'eval':
        S.guard('eval', function () {
          var v = (new Function('page', 'app', st.code))(S.top() ? S.top().inst : null, S.appInst);
          S.log('eval', { result: S.brief(v) });
        }, null, []);
        S.flush();
        return null;
      default:
        S.log('error', { where: 'step', error: 'unknown step ' + st.cmd });
        return null;
    }
  };

  // clock, storage seed, pm/app stubs, radio state; run by the config script (so snapshot top-level code that runs
  // before the driver already sees them) and again harmlessly by main()
  S.inited = false;
  S.init = function () {
    var c = S.cfg;
    if (S.inited) { return; }
    S.inited = true;
    S.now = S.t0 = c.now;
    S.seedStorage(c.storage || {});
    S.fillGlobals();
    if (c.snapFiles) {                    // lazy snapshot run: files execute later, at require()/launch/navigation
      S.snapFiles = c.snapFiles;
      S.G.module = { exports: {}, id: '(global)' };
      S.G.require = S.makeRequire(null);  // what code that runs after its file finished loading sees [I]
    }
    if (c.bt) { S.bt.power = c.bt.power !== false; S.bt.link = c.bt.link === undefined ? 1 : c.bt.link; }
  };

  S.main = function (steps) {
    var i, mark, c = S.cfg;
    S.init();
    if (S.loading) { S.glue(); }                   // close the last snapshot if the bundle did not
    S.out({ k: 'start', host: __host.name, now: S.now, tzOffsetMin: -new S.RealDate(S.now).getTimezoneOffset(),
            pages: Object.keys(S.layouts), files: Object.keys(S.defs) });
    if (c.launch !== false) {
      S.step = 0;
      S.guard('launch', S.launch, S, [c.launchArg || {}]);
      S.flush();
      S.advance(c.launchSettleMs === undefined ? (c.settleMs || 0) : c.launchSettleMs);
    }
    for (i = 0; i < steps.length; i++) {
      S.step = i;
      S.log('step', { cmd: steps[i].label || steps[i].text || steps[i].cmd });
      mark = S.guard('step ' + steps[i].cmd, S.doStep, S, [steps[i]]);
      S.flush();
      S.advance(steps[i].settle === undefined ? (c.settleMs || 0) : steps[i].settle);
      frame(i, steps[i], mark);
    }
    S.step = steps.length;
    S.out({ k: 'end', now: S.now, running: S.running, storage: S.store,
            pendingTimers: S.timers.filter(function (t) { return !t.sys; }).length,
            msgSubs: S.msgSubs.length, notifSubs: S.notifSubs.length, services: Object.keys(S.services), sent: S.sent });
  };
})(__sim);
