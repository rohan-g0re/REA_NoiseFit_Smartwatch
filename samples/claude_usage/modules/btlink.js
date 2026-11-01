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
//                   cb({ok: up.connected, down, up, err}).  SAFETY: right after close() a hard FALLBACK_MS (4 s)
//                   timer calls open() unless open() already succeeded -- regardless of callbacks or errors, so the
//                   radio is never left off; if setTimeout throws, open() is called at once.  A second cycle while
//                   one is running answers {ok: false, err: 'busy'} without touching the radio.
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
  var FALLBACK_MS = 4000;          // hard re-open after close(), whatever happens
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
    setFlag(0);                                  // mirror btnBtClick
    r = safeCall('close');
    if (!r.ok) { s = readState(); s.error = r.error; call(cb, s); return; }
    waitFor(function (st) { return !st.connected || st.power === false; }, DISCONNECT_WAIT_MS, cb);
  }

  function connect(cb) {
    var r, s;
    setFlag(1);                                  // mirror btnBtClick / mainWindow onLoad
    r = safeCall('open');
    if (!r.ok) { s = readState(); s.error = r.error; call(cb, s); return; }
    waitFor(function (st) { return st.connected; }, CONNECT_WAIT_MS, cb);
  }

  function isBusy() {
    return busySince !== 0 && nowMs() - busySince < BUSY_MAX_MS;
  }

  // disconnect -> wait until link is down (or 3 s) -> 0.5 s -> connect -> wait for link up (or 15 s)
  function cycle(cb) {
    var openOk = false, finished = false, down = null;

    if (isBusy()) { call(cb, { ok: false, err: 'busy' }); return; }
    busySince = nowMs() || 1;

    function doOpen() {                          // open() unless it already succeeded
      var r;
      if (openOk) { return; }
      setFlag(1);
      r = safeCall('open');
      openOk = r.ok;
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
    // hard fallback: whatever happened above, the radio is switched back on within FALLBACK_MS
    try { setTimeout(function () { doOpen(); }, FALLBACK_MS); } catch (e2) { doOpen(); }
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
