// com.claude.usage app.js -- receiver side of the PC -> watch usage push.  ES5.1 only (JerryScript snapshot v17):
// var/function, no let/const/arrow/class/template strings.
//
// Transport (docs/claude-app-design.md 1, docs/sdk-modules.md 2.3): the PC sends app message text
//   {"intent": 30001, "data": {...payload v1...}, "taskId": -1}
// to app id 'com.claude.usage'.  require('mobileConnection').subscribeMsg({reciver, callback, fail}) hands the
// callback that text as ONE string; we JSON.parse it and dispatch on intent ourselves.
// Valid payloads are persisted (systemStorage, key KEY) as {"rx": <watch secs>, "p": <payload verbatim>} and the
// visible page is asked to redraw (pm.getPageObject() returns the current page object [C Timer app.js]).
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

  function notifyPage() {
    var pg = null;
    try { pg = pm.getPageObject(); } catch (e) { pg = null; }
    if (pg && typeof pg.refresh === 'function') {
      try { pg.refresh(); } catch (e2) { try { console.log('claude.usage: refresh failed ' + e2); } catch (e3) {} }
    }
  }

  // Returns 'ok', or a short reason string when the message is ignored.
  function handleMessage(text) {
    var msg, p, old;
    try { msg = typeof text === 'string' ? JSON.parse(text) : text; } catch (e) { return 'bad json'; }
    if (!msg || typeof msg !== 'object') { return 'not an object'; }
    if (Number(msg.intent) !== INTENT_USAGE_UPDATE) { return 'other intent'; }
    p = msg.data;
    if (typeof p === 'string') {               // tolerate a double-encoded data field
      try { p = JSON.parse(p); } catch (e4) { return 'bad data'; }
    }
    if (!validPayload(p)) { return 'invalid payload'; }
    old = loadStored();
    if (old && p.ts < old.p.ts) { return 'older ts'; }   // out-of-order: keep the newer state
    try {
      systemStorage.setItem(KEY, JSON.stringify({ rx: nowSecs(), p: p }));
    } catch (e5) {
      return 'store failed';
    }
    notifyPage();
    return 'ok';
  }

  App({
    data: { canAppQuit: 1 },
    page: 'pages/main/main',
    usageSub: null,
    lastResult: '',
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
          try { that.lastResult = handleMessage(text); } catch (e2) { that.lastResult = 'error'; }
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
