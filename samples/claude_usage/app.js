// com.claude.usage app.js -- receiver side of the PC -> watch usage push.  ES5.1 only (JerryScript snapshot v17):
// var/function, no let/const/arrow/class/template strings.
//
// Transport (docs/claude-app-design.md 1, docs/sdk-modules.md 2.3): the PC sends app message text
//   {"intent": 30001, "data": {...payload v1...}, "taskId": -1}
// to app id 'com.claude.usage'.  require('mobileConnection').subscribeMsg({reciver, callback, fail}) hands the
// callback that text as ONE string; we JSON.parse it and dispatch on intent ourselves.
// Valid payloads are persisted (systemStorage, key KEY) as {"rx": <watch secs>, "p": <payload verbatim>} and the
// visible page is asked to redraw (pm.getPageObject() returns the current page object [C Timer app.js]).
//
// Reply (docs/claude-app-design.md 4.4): when the message carries taskId != -1 the PC waits for an answer with the
// same taskId (scripts/dfuture_client.py Session.app_message / _serve_app_msg match on taskId only).  We answer with
//   MC.sendMsg({packageName: 'local.control', sender: APP_ID, message: {"intent": 30001, "data": {...}, "taskId": N}})
// which is the launcher's own reply call (docs/sdk-modules.md 2.4, launcher/app.js@12104); the SDK JSON.stringifies
// `message` and the firmware wraps it as {from, to:'local.control', body:{tag:'message', content:{app:'local.control',
// msg: <text>, ...}}} -> phone service msg_send_ubjson.  data = {ok:1, v:1, ts, rx, shown, page} after the payload was
// persisted and the page's refresh() (setData) returned; {ok:0, v:1, err, rx[, ts]} when a 30001 message is rejected.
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

  // docs/claude-app-design.md 2 "Reject": v, ts, today.tok, week.tok must be ints and data an object.
  function validPayload(p) {
    if (!p || typeof p !== 'object' || p instanceof Array) { return false; }
    if (!isInt(p.v) || !isInt(p.ts)) { return false; }
    if (!p.today || typeof p.today !== 'object' || !isInt(p.today.tok)) { return false; }
    if (!p.week || typeof p.week !== 'object' || !isInt(p.week.tok)) { return false; }
    return true;
  }

  function loadStored() {
    var raw, obj;
    try { raw = systemStorage.getItem(KEY); } catch (e) { return null; }
    if (raw === undefined || raw === null || raw === '' || raw === 'undefined') { return null; }
    try { obj = typeof raw === 'string' ? JSON.parse(raw) : raw; } catch (e2) { return null; }
    if (!obj || typeof obj !== 'object' || !validPayload(obj.p)) { return null; }
    return obj;
  }

  // Redraw the visible page; returns {shown, page} for the reply.  shown = the big-number string the page just put
  // into lbl_big (page.lastShown, set in its refresh() right after setData), null when no page object is reachable.
  function notifyPage(inst) {
    var pg = null, out = { shown: null, page: null }, nm = null;
    try { if (inst) { inst.lastShown = null; } } catch (e0) {}
    try { pg = pm.getPageObject(); } catch (e) { pg = null; }
    if (pg && typeof pg.refresh === 'function') {
      try { pg.lastShown = null; } catch (e1) {}
      try { pg.refresh(); } catch (e2) { try { console.log('claude.usage: refresh failed ' + e2); } catch (e3) {} }
      try {
        if (typeof pg.lastShown === 'string') { out.shown = pg.lastShown; }
        else if (inst && typeof inst.lastShown === 'string') { out.shown = inst.lastShown; }   // [I] app.getInstance()
      } catch (e4) {}
    }
    try { nm = pm.getPageName(); } catch (e5) { nm = null; }
    if (typeof nm === 'string' || typeof nm === 'number') { out.page = nm; }
    return out;
  }

  // Fire-and-forget reply to the phone/PC; never throws.
  function sendReply(inst, taskId, data) {
    var MC = null;
    try { MC = require('mobileConnection'); } catch (e) { MC = null; }
    if (!MC || typeof MC.sendMsg !== 'function') { return; }
    try {
      MC.sendMsg({
        packageName: 'local.control',          // [C] launcher reply target (docs/sdk-modules.md 2.4)
        sender: APP_ID,                        // [I] optional "from"; startLocation passes its own app id the same way
        message: { intent: INTENT_USAGE_UPDATE, data: data, taskId: taskId },
        success: function (code) { try { if (inst) { inst.lastReply = code; } } catch (e1) {} },   // 205 / 204
        fail: function (err) {
          try { if (inst) { inst.lastReply = 'fail'; } console.log('claude.usage: reply fail ' + JSON.stringify(err)); } catch (e2) {}
        },
        complete: function () {}
      });
    } catch (e3) {
      try { console.log('claude.usage: sendMsg threw ' + e3); } catch (e4) {}
    }
  }

  // Returns 'ok', or a short reason string when the message is ignored.  inst = the App object (may be null).
  function handleMessage(text, inst) {
    var msg, p, old, rx = nowSecs(), tid = -1, res, r, data;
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
      r = notifyPage(inst);
      if (tid !== -1) {
        sendReply(inst, tid, { ok: 1, v: 1, ts: p.ts, rx: rx, shown: r.shown, page: r.page });
      }
    } else if (tid !== -1) {
      data = { ok: 0, v: 1, err: res, rx: rx };
      if (p && typeof p === 'object' && isInt(p.ts)) { data.ts = p.ts; }
      sendReply(inst, tid, data);
    }
    return res;
  }

  App({
    data: { canAppQuit: 1 },
    page: 'pages/main/main',
    usageSub: null,
    lastResult: '',
    lastShown: null,                         // also set by the page via app.getInstance() [I], read as a fallback
    lastReply: null,                         // sendMsg result code of the last reply (205 ok / 204 failed)
    handleMessage: handleMessage,
    onLaunch: function (o) {
      var that = this;
      var MC = null;
      try { MC = require('mobileConnection'); } catch (e) { MC = null; }
      if (!MC || typeof MC.subscribeMsg !== 'function') { return; }
      // keep this object: unsubscribeMsg needs the same one (it reads s.protype) [C lib/mobileConnection.js@1968]
      this.usageSub = {
        reciver: APP_ID,
        callback: function (text) {
          try { that.lastResult = handleMessage(text, that); } catch (e2) { that.lastResult = 'error'; }
        },
        fail: function (err) {
          try { console.log('claude.usage: subscribe fail ' + JSON.stringify(err)); } catch (e3) {}
        }
      };
      try { MC.subscribeMsg(this.usageSub); } catch (e4) { this.usageSub = null; }
    },
    onShow: function (o) {},
    onHide: function (o) {},
    onExit: function (o) {
      var MC = null;
      if (!this.usageSub) { return; }
      try { MC = require('mobileConnection'); MC.unsubscribeMsg(this.usageSub); } catch (e) {}
      this.usageSub = null;
    }
  });
})();
