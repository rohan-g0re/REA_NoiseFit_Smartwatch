// com.claude.usage modules/btlink.js -- drop the watch's Bluetooth Classic (HFP "calling") link to the phone and bring
// it back, so the owner's iPhone automation "When <watch> connects -> run Shortcut 'Claude Watch'" fires.
// ES5.1 only (JerryScript snapshot v17; compiled with --strict).
//
// Uses exactly the calls the launcher uses (modules/shortcutBar.js, pages/mainWindow.js) [C bytecode]:
//   var bt = require('bluetooth');
//   bt.close()            -> BT Classic off (drops HFP)         [shortcutBar.js@0x1ba8 +18]
//   bt.open()             -> BT Classic on (firmware reconnects) [shortcutBar.js@0x1ba8 +73, mainWindow.js@0x7d8 +79]
//   bt.getLinkState()     -> number, 1 == phone link up         [shortcutBar.js@0x818 +31..38]
//   bt.isPowerOn()        -> truthy when the BT radio is on      [mainWindow.js@0x3970 +38]
//   bt.onStatusChange(fn) / bt.offStatusChange(fn), fn({power, link}) [shortcutBar.js@0x1898 +26, @0x498 +89]
//   systemStorage 'btFlag' 0/1 is the launcher's persisted "BT on" flag [shortcutBar.js@0x1ba8 +11/+65]
// NOTE: close()/open() toggle the WHOLE Classic radio, not one link.
//
// Interface (callbacks are called once, sync or later; nothing here throws):
//   getState(cb)    -> also returns it: {ok, power: bool|null, link: raw|null, connected: bool, error: str|null}
//                      ok = no error (require('bluetooth') loaded and isPowerOn/getLinkState did not fail)
//   disconnect(cb)  close(), wait until the link is down (<= 3 s); cb(state + timedOut)   (leaves the radio OFF)
//   connect(cb)     open(), wait until the link is up (<= 15 s); cb(state + timedOut)
//   cycle(cb)       close -> link down (<= 3 s) -> 0.5 s -> open -> link up (<= 15 s);
//                   cb({ok: up.connected, down, up, err}).  SAFETY (the radio must never stay off):
//                   (1) FORCE_OPEN_MS (1.5 s) after close() -- attempted or thrown -- open() is called
//                       UNCONDITIONALLY, whatever the callbacks, waits or the cycle's own open() did.  (A redundant
//                       open() on a radio that is already on is what the launcher itself does: mainWindow.js@0x7d8 +79
//                       calls open() on every launcher load [C].)
//                   (2) then every RETRY_MS (2 s), up to OPEN_RETRIES (3) more open() calls while isPowerOn() is not
//                       true; one last check 2 s after the third retry only records the result.
//                   (3) if setTimeout throws, the forced open() (and the checks) run at once.
//                   A second cycle while one is running answers {ok: false, err: 'busy'} without touching the radio.
//   ensureOn(why)   open() when isPowerOn() reads false (pages/chat onHide/onExit, service onDestory); returns
//                   'opened' | 'on' | 'unknown' (power not readable: nothing done) | 'failed'
//   Diagnosis: systemStorage DIAG_KEY 'claude.chat.bt' = JSON {t, close: {t, ok, err}, open: {t, ok, err, why, n},
//                   check: {t, n, power}, ensure: {t, why, power, did}} -- last close()/open() results with watch
//                   secs; open.n = open() calls since the last close(); why = cycle|force|retry1..3|ensure-<why>.
//   busy()          true while a cycle runs
//   available()     true when require('bluetooth') loaded and exposes close/open/getLinkState
//   watch(fn)       bt.onStatusChange wrapper: fn(getState()) on every status event; returns a handle or null
//   unwatch(h)      bt.offStatusChange(same function)
(function () {
  var bt = null;
  try { bt = require('bluetooth'); } catch (e) { bt = null; }

  var POLL_MS = 250;
  var DISCONNECT_WAIT_MS = 3000;   // cycle(): max wait for the link to drop
  var CONNECT_WAIT_MS = 15000;     // connect(): max wait for the link to come back
  var SETTLE_MS = 500;             // gap so the phone sees a real drop
  var FORCE_OPEN_MS = 1500;        // unconditional open() this long after close(), whatever happens
  var RETRY_MS = 2000;             // then re-check isPowerOn() at this interval ...
  var OPEN_RETRIES = 3;            // ... and call open() again up to this many times while it is not true
  var DIAG_KEY = 'claude.chat.bt';
  var opensSinceClose = 0;
  var BUSY_MAX_MS = 30000;         // a cycle older than this no longer blocks a new one
  var busySince = 0;

  function nowMs() {
    try { return Date.now(); } catch (e) { return 0; }
  }

  function safeCall(fnName, arg) {
    // Returns {ok:bool, value:any, error:string|null}
    var v;
    if (!bt) { return { ok: false, value: null, error: 'require(bluetooth) failed' }; }
    try {
      if (typeof bt[fnName] !== 'function') {
        return { ok: false, value: null, error: 'bt.' + fnName + ' missing' };
      }
      v = (arguments.length > 1) ? bt[fnName](arg) : bt[fnName]();
      return { ok: true, value: v, error: null };
    } catch (e) {
      return { ok: false, value: null, error: 'bt.' + fnName + ': ' + e };
    }
  }

  function readState() {
    var p = safeCall('isPowerOn');
    var l = safeCall('getLinkState');
    var link = l.ok ? l.value : null;
    var err = p.error || l.error || null;
    return {
      ok: !err,
      power: p.ok ? !!p.value : null,
      link: link,                       // raw value; launcher only ever tests == 1
      connected: (link == 1 || link === true),
      error: err
    };
  }

  function nowSecs() {
    try { return Math.floor(new Date().getTime() / 1000); } catch (e) { return 0; }
  }

  // merge one field into the diagnosis record (read back first: the service and the pages share the key)
  function diag(field, val) {
    var raw, d = null;
    try { raw = systemStorage.getItem(DIAG_KEY); } catch (e) { raw = null; }
    try { if (typeof raw === 'string' && raw !== '' && raw !== 'undefined') { d = JSON.parse(raw); } } catch (e2) { d = null; }
    if (!d || typeof d !== 'object' || d instanceof Array) { d = {}; }
    d[field] = val;
    d.t = val.t;
    try { systemStorage.setItem(DIAG_KEY, JSON.stringify(d)); } catch (e3) { /* ignore */ }
  }

  // bt.close() with btFlag 0 + diagnosis; returns the safeCall result
  function closeNow() {
    var r;
    setFlag(0);                                  // mirror btnBtClick
    r = safeCall('close');
    opensSinceClose = 0;
    diag('close', { t: nowSecs(), ok: r.ok ? 1 : 0, err: r.error });
    return r;
  }

  // bt.open() with btFlag 1 + diagnosis; returns the safeCall result
  function openNow(why) {
    var r;
    setFlag(1);                                  // mirror btnBtClick / mainWindow onLoad
    r = safeCall('open');
    opensSinceClose++;
    diag('open', { t: nowSecs(), ok: r.ok ? 1 : 0, err: r.error, why: String(why), n: opensSinceClose });
    return r;
  }

  function setFlag(v) {
    try { systemStorage.setItem('btFlag', v); } catch (e) { /* ignore */ }
  }

  function call(cb, r) {
    if (typeof cb !== 'function') { return; }
    try { cb(r); } catch (e) {}
  }

  // Wait until test(state) is true or ms elapse. Uses bt.onStatusChange when available plus polling.
  function waitFor(test, ms, cb) {
    var done = false;
    var timer = null;
    var deadline = nowMs() + ms;
    var listener = null;
    var r;

    function finish(timedOut) {
      var s;
      if (done) { return; }
      done = true;
      if (timer) { try { clearTimeout(timer); } catch (e) { } }
      if (listener) { safeCall('offStatusChange', listener); }
      s = readState();
      s.timedOut = !!timedOut;
      call(cb, s);
    }

    listener = function (ev) {
      try {
        // launcher logic: if ev.power, link = ev.link if present else getLinkState()  [@0x1aa0 +7..32]
        if (ev && test(readState())) { finish(false); }
      } catch (e) { }
    };
    r = safeCall('onStatusChange', listener);
    if (!r.ok) { listener = null; }

    function tick() {
      if (done) { return; }
      if (test(readState())) { finish(false); return; }
      if (nowMs() >= deadline) { finish(true); return; }
      timer = setTimeout(tick, POLL_MS);
    }
    tick();
  }

  function getState(cb) {
    var s = readState();
    call(cb, s);
    return s;
  }

  function disconnect(cb) {
    var r, s;
    r = closeNow();
    if (!r.ok) { s = readState(); s.error = r.error; call(cb, s); return; }
    waitFor(function (st) { return !st.connected || st.power === false; }, DISCONNECT_WAIT_MS, cb);
  }

  function connect(cb) {
    var r, s;
    r = openNow('connect');
    if (!r.ok) { s = readState(); s.error = r.error; call(cb, s); return; }
    waitFor(function (st) { return st.connected; }, CONNECT_WAIT_MS, cb);
  }

  function isBusy() {
    return busySince !== 0 && nowMs() - busySince < BUSY_MAX_MS;
  }

  // disconnect -> wait until link is down (or 3 s) -> 0.5 s -> connect -> wait for link up (or 15 s)
  function cycle(cb) {
    var openOk = false, finished = false, down = null, forced = false;

    if (isBusy()) { call(cb, { ok: false, err: 'busy' }); return; }
    busySince = nowMs() || 1;

    function doOpen() {                          // the cycle's own open(), unless an open() already succeeded
      var r;
      if (openOk) { return; }
      r = openNow('cycle');
      openOk = r.ok;
    }

    function later(fn, ms) {                     // setTimeout, or at once when timers are unusable
      try { setTimeout(fn, ms); } catch (e) { fn(); }
    }

    // n = 1..OPEN_RETRIES: open() again while isPowerOn() is not true; n = OPEN_RETRIES + 1: record only
    function check(n) {
      var s, r;
      try {
        s = readState();
        diag('check', { t: nowSecs(), n: n, power: s.power });
        if (s.power === true || n > OPEN_RETRIES) { return; }
        r = openNow('retry' + n);
        if (r.ok) { openOk = true; }
      } catch (e) {}
      later(function () { check(n + 1); }, RETRY_MS);
    }

    // FORCE_OPEN_MS after close(): open() unconditionally, then the isPowerOn() checks
    function forceOpen() {
      var r;
      if (forced) { return; }
      forced = true;
      try { r = openNow('force'); if (r.ok) { openOk = true; } } catch (e) {}
      later(function () { check(1); }, RETRY_MS);
    }

    function done(up, err) {
      if (finished) { return; }
      finished = true;
      busySince = 0;
      call(cb, { ok: !!(up && up.connected), down: down, up: up,
                 err: err || (up && up.error) || (up && up.timedOut ? 'link timeout' : null) });
    }

    function startConnect() {
      try {
        doOpen();
        if (!openOk) { done(readState(), 'open failed'); return; }
        waitFor(function (st) { return st.connected; }, CONNECT_WAIT_MS, function (up) { done(up, null); });
      } catch (e) {
        doOpen();
        done(readState(), 'connect threw');
      }
    }

    try {
      disconnect(function (d) {
        down = d;
        try { setTimeout(startConnect, SETTLE_MS); } catch (e) { startConnect(); }
      });
    } catch (e1) {
      doOpen();
      done(readState(), 'cycle threw');
    }
    // whatever happened above: open() again FORCE_OPEN_MS after close(), then retries until isPowerOn()
    later(forceOpen, FORCE_OPEN_MS);
  }

  // open() when the radio reads off (a page leaving, the service stopping); never throws
  function ensureOn(why) {
    var s, r;
    try {
      s = readState();
      if (s.power !== false) { return s.power === true ? 'on' : 'unknown'; }
      r = openNow('ensure-' + String(why));
      diag('ensure', { t: nowSecs(), why: String(why), power: false, did: r.ok ? 1 : 0 });
      return r.ok ? 'opened' : 'failed';
    } catch (e) {
      return 'failed';
    }
  }

  function watch(fn) {
    var h, r;
    if (typeof fn !== 'function') { return null; }
    h = function (ev) { try { fn(readState()); } catch (e) {} };
    r = safeCall('onStatusChange', h);
    return r.ok ? h : null;
  }

  function unwatch(h) {
    if (h) { safeCall('offStatusChange', h); }
  }

  module.exports = {
    getState: getState,
    disconnect: disconnect,
    connect: connect,
    cycle: cycle,
    ensureOn: ensureOn,
    DIAG_KEY: DIAG_KEY,
    busy: isBusy,
    available: function () {
      return !!bt && typeof bt.close === 'function' && typeof bt.open === 'function' &&
        typeof bt.getLinkState === 'function';
    },
    watch: watch,
    unwatch: unwatch
  };
  return module.exports;
})();
