// com.claude.usage modules/usageStore.js -- validation, persistence and reply for PC usage pushes (intent 30001),
// shared by app.js (foreground fallback) and service/usageService.js (background receiver).
// ES5.1 only (JerryScript snapshot v17): var/function, no let/const/arrow/class/template strings.
//
// Loaded with require('modules/usageStore'): app-root relative, the way Calculator's pages/mainWindow/mainWindow.js
// requires 'modules/calcOperation' [C].  Same script shape as the shipped modules and services (calcOperation.js,
// timerService.js): an IIFE that assigns module.exports and also returns it (snapshot func@0x30 ends with
// PUSH_PROP_LITERAL_LITERAL module.exports; RETURN) [C], so it works whether the loader reads module.exports or
// the script's completion value.
//
// Wire text from the PC: {"intent": 30001, "data": {...payload v1...}, "taskId": N} (one string, see app.js).
// Persisted record (systemStorage key KEY): JSON.stringify({rx: <watch secs>, p: <payload verbatim>}).
// Reply when taskId != -1: MC.sendMsg({packageName:'local.control', sender: APP_ID,
//   message: {intent: 30001, data: {ok:1, v:1, ts, rx, shown, page}, taskId: N}})   (docs/sdk-modules.md 2.4)
// or {ok:0, v:1, err, rx[, ts]} for a rejected 30001 message.
(function () {
  var APP_ID = 'com.claude.usage';
  var KEY = 'claude.usage.last';
  var INTENT_USAGE_UPDATE = 30001;

  function isInt(x) {
    return typeof x === 'number' && isFinite(x) && Math.floor(x) === x;
  }

  function nowSecs() {
    try { return Math.floor(new Date().getTime() / 1000); } catch (e) { return 0; }
  }

  function log(s) {
    try { console.log('claude.usage: ' + s); } catch (e) {}
  }

  // docs/claude-app-design.md 2 "Reject": v, ts, today.tok, week.tok must be ints and data an object.
  function validPayload(p) {
    if (!p || typeof p !== 'object' || p instanceof Array) { return false; }
    if (!isInt(p.v) || !isInt(p.ts)) { return false; }
    if (!p.today || typeof p.today !== 'object' || !isInt(p.today.tok)) { return false; }
    if (!p.week || typeof p.week !== 'object' || !isInt(p.week.tok)) { return false; }
    return true;
  }

  // Parsed stored record {rx, p} or null.  A missing key reads as undefined or the string "undefined" [?].
  function loadStored() {
    var raw, obj;
    try { raw = systemStorage.getItem(KEY); } catch (e) { return null; }
    if (raw === undefined || raw === null || raw === '' || raw === 'undefined') { return null; }
    try { obj = typeof raw === 'string' ? JSON.parse(raw) : raw; } catch (e2) { return null; }
    if (!obj || typeof obj !== 'object' || !validPayload(obj.p)) { return null; }
    return obj;
  }

  // Fire-and-forget reply to the phone/PC; never throws.  holder (may be null) gets .lastReply = 205/204/'fail'.
  function sendReply(holder, taskId, data) {
    var MC = null;
    try { MC = require('mobileConnection'); } catch (e) { MC = null; }
    if (!MC || typeof MC.sendMsg !== 'function') { return; }
    try {
      MC.sendMsg({
        packageName: 'local.control',          // [C] launcher reply target (docs/sdk-modules.md 2.4)
        sender: APP_ID,                        // [I] optional "from"; startLocation passes its own app id the same way
        message: { intent: INTENT_USAGE_UPDATE, data: data, taskId: taskId },
        success: function (code) { try { if (holder) { holder.lastReply = code; } } catch (e1) {} },   // 205 / 204
        fail: function (err) {
          try { if (holder) { holder.lastReply = 'fail'; } } catch (e2) {}
          try { log('reply fail ' + JSON.stringify(err)); } catch (e3) {}
        },
        complete: function () {}
      });
    } catch (e4) {
      log('sendMsg threw ' + e4);
    }
  }

  // Handle one message text.  Returns 'ok' or a short reason string; never throws.
  // ctx (optional): {holder: object for lastReply, after: function () -> {shown, page}} -- `after` runs once the
  // payload is persisted (app.js redraws the visible page there); without it the reply has shown:null, page:null.
  function handleMessage(text, ctx) {
    var msg, p, old, rx = nowSecs(), tid = -1, res, r = null, data, holder = null;
    try { if (ctx && typeof ctx === 'object') { holder = ctx.holder || null; } } catch (e0) { holder = null; }
    try { msg = typeof text === 'string' ? JSON.parse(text) : text; } catch (e) { return 'bad json'; }
    if (!msg || typeof msg !== 'object') { return 'not an object'; }
    if (Number(msg.intent) !== INTENT_USAGE_UPDATE) { return 'other intent'; }
    if (typeof msg.taskId === 'number' || typeof msg.taskId === 'string') {
      try { tid = Number(msg.taskId); } catch (e6) { tid = -1; }
    }
    if (!isInt(tid)) { tid = -1; }               // absent / null / garbage taskId = fire-and-forget
    p = msg.data;
    res = 'ok';
    if (typeof p === 'string') {               // tolerate a double-encoded data field
      try { p = JSON.parse(p); } catch (e4) { res = 'bad data'; }
    }
    if (res === 'ok' && !validPayload(p)) { res = 'invalid payload'; }
    if (res === 'ok') {
      old = loadStored();
      if (old && p.ts < old.p.ts) { res = 'older ts'; }   // out-of-order: keep the newer state
    }
    if (res === 'ok') {
      try {
        systemStorage.setItem(KEY, JSON.stringify({ rx: rx, p: p }));
      } catch (e5) {
        res = 'store failed';
      }
    }
    if (res === 'ok') {
      try { if (ctx && typeof ctx.after === 'function') { r = ctx.after(); } } catch (e7) { r = null; }
      if (!r || typeof r !== 'object') { r = { shown: null, page: null }; }
      if (tid !== -1) {
        sendReply(holder, tid, { ok: 1, v: 1, ts: p.ts, rx: rx,
          shown: r.shown === undefined ? null : r.shown, page: r.page === undefined ? null : r.page });
      }
    } else if (tid !== -1) {
      data = { ok: 0, v: 1, err: res, rx: rx };
      if (p && typeof p === 'object' && isInt(p.ts)) { data.ts = p.ts; }
      sendReply(holder, tid, data);
    }
    return res;
  }

  module.exports = {
    APP_ID: APP_ID,
    KEY: KEY,
    INTENT_USAGE_UPDATE: INTENT_USAGE_UPDATE,
    SERVICE_URI: 'app://' + APP_ID + '#service/usageService.js',   // launcher form app://<id>#service/<f>.js [C]
    HEARTBEAT_KEY: 'claude.usage.svc',
    isInt: isInt,
    nowSecs: nowSecs,
    validPayload: validPayload,
    loadStored: loadStored,
    sendReply: sendReply,
    handleMessage: handleMessage
  };
  return module.exports;
})();
