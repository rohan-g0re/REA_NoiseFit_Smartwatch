// com.claude.usage app.js -- starts the background receiver, falls back to receiving in the foreground.
// ES5.1 only (JerryScript snapshot v17): var/function, no let/const/arrow/class/template strings.
//
// Transport (docs/claude-app-design.md 1, docs/sdk-modules.md 2.3): the PC sends app message text
//   {"intent": 30001, "data": {...payload v1...}, "taskId": -1}
// to app id 'com.claude.usage'.  The firmware refuses it (sendMsg code 204) unless something subscribed for that
// reciver is alive, and it does not wake the app.  So the receiver lives in service/usageService.js, which stays up
// after the app's pages close; validation/persistence/reply are in modules/usageStore.js (shared).
//
// onLaunch:
//   1. app.serviceStart({uri:'app://com.claude.usage#service/usageService.js', arg:'launch', success, fail})
//      (launcher call shape, launcher app.js func@0x3a98 [C]; app.json declares the service with when:"manual").
//   2. The app does NOT subscribe itself while the service is up (one subscriber per reciver; the firmware may
//      deliver to both or let the newer subscription replace the older [?]).  It subscribes itself only as a
//      fallback: app.serviceStart missing or throwing, its fail callback, or no fresh service heartbeat
//      (systemStorage 'claude.usage.svc' {t, sub:1} with t >= launch - 5 s) 1.5 s after the start call.
//   The page redraws on systemStorage.onChange('claude.usage.last'), so a push the service stored while the page is
//   open still shows up at once.
// onExit: drop the fallback subscription (if any), then app.serviceStart({uri, arg:'resubscribe'}) so the service
//   re-subscribes and ends up as the only live receiver.  The app never stops the service.
//
// Foreground fallback reply (taskId != -1): {ok:1, v:1, ts, rx, shown, page} after the visible page's refresh()
// returned (shown = the lbl_big string it set), see modules/usageStore.js and README "Reply".
(function () {
  var APP_ID = 'com.claude.usage';
  var SERVICE_URI = 'app://' + APP_ID + '#service/usageService.js';
  var HEARTBEAT_KEY = 'claude.usage.svc';
  var CHECK_MS = 1500;
  var store = null;

  function log(s) {
    try { console.log('claude.usage: ' + s); } catch (e) {}
  }

  function loadStore() {
    var m = null;
    try { m = require('modules/usageStore'); } catch (e) { m = null; }
    if (!m || typeof m.handleMessage !== 'function') { log('usageStore not loadable'); return null; }
    return m;
  }

  function nowSecs() {
    try { return Math.floor(new Date().getTime() / 1000); } catch (e) { return 0; }
  }

  // Service heartbeat written by usageService.js on every (re)subscribe; true when it is from this launch.
  function serviceAlive(since) {
    var raw, hb;
    try { raw = systemStorage.getItem(HEARTBEAT_KEY); } catch (e) { return false; }
    if (typeof raw !== 'string' || raw === '' || raw === 'undefined') { return false; }
    try { hb = JSON.parse(raw); } catch (e2) { return false; }
    return !!hb && typeof hb === 'object' && hb.sub === 1 && typeof hb.t === 'number' && hb.t >= since - 5;
  }

  // Redraw the visible page; returns {shown, page} for the reply.  shown = the big-number string the page just put
  // into lbl_big (page.lastShown, set in its refresh() right after setData), null when no page object is reachable.
  function notifyPage(inst) {
    var pg = null, out = { shown: null, page: null }, nm = null;
    try { if (inst) { inst.lastShown = null; } } catch (e0) {}
    try { pg = pm.getPageObject(); } catch (e) { pg = null; }
    if (pg && typeof pg.refresh === 'function') {
      try { pg.lastShown = null; } catch (e1) {}
      try { pg.refresh(); } catch (e2) { log('refresh failed ' + e2); }
      try {
        if (typeof pg.lastShown === 'string') { out.shown = pg.lastShown; }
        else if (inst && typeof inst.lastShown === 'string') { out.shown = inst.lastShown; }   // [I] app.getInstance()
      } catch (e4) {}
    }
    try { nm = pm.getPageName(); } catch (e5) { nm = null; }
    if (typeof nm === 'string' || typeof nm === 'number') { out.page = nm; }
    return out;
  }

  // Foreground handler (fallback subscription).  Returns 'ok' or a short reason string.
  function handleMessage(text, inst) {
    if (!store) { store = loadStore(); }
    if (!store) { return 'no store'; }
    return store.handleMessage(text, { holder: inst, after: function () { return notifyPage(inst); } });
  }

  // app.serviceStart with the launcher's option shape; returns false when the call is unavailable or throws.
  function startService(arg, onFail) {
    try {
      if (typeof app === 'undefined' || !app || typeof app.serviceStart !== 'function') { return false; }
      app.serviceStart({
        uri: SERVICE_URI,
        arg: arg,
        success: function () {},
        fail: function (err) {
          try { log('serviceStart fail ' + JSON.stringify(err)); } catch (e1) {}
          if (typeof onFail === 'function') { try { onFail(); } catch (e2) {} }
        }
      });
    } catch (e) {
      log('serviceStart threw ' + e);
      return false;
    }
    return true;
  }

  App({
    data: { canAppQuit: 1 },
    page: 'pages/main/main',
    usageSub: null,                          // our own (fallback) subscription object, null while the service receives
    serviceStarted: false,
    svcCheck: null,
    launchT: 0,
    lastResult: '',
    lastShown: null,                         // also set by the page via app.getInstance() [I], read as a fallback
    lastReply: null,                         // sendMsg result code of the last reply (205 ok / 204 failed)
    handleMessage: handleMessage,
    onLaunch: function (o) {
      var that = this;
      store = loadStore();
      this.launchT = nowSecs();
      this.serviceStarted = startService('launch', function () { that.subscribeSelf('serviceStart fail'); });
      if (!this.serviceStarted) { this.subscribeSelf('no serviceStart'); return; }
      try {
        this.svcCheck = setTimeout(function () {
          that.svcCheck = null;
          if (!serviceAlive(that.launchT)) { that.subscribeSelf('no heartbeat'); }
        }, CHECK_MS);
      } catch (e) {
        this.svcCheck = null;
        if (!serviceAlive(this.launchT)) { this.subscribeSelf('no timer'); }
      }
    },
    // Idempotent foreground subscription (fallback when the service is not receiving).
    subscribeSelf: function (why) {
      var that = this, MC = null;
      if (this.usageSub) { return; }
      try { MC = require('mobileConnection'); } catch (e) { MC = null; }
      if (!MC || typeof MC.subscribeMsg !== 'function') { return; }
      log('foreground subscribe (' + why + ')');
      // keep this object: unsubscribeMsg needs the same one (it reads s.protype) [C lib/mobileConnection.js@1968]
      this.usageSub = {
        reciver: APP_ID,
        callback: function (text) {
          try { that.lastResult = handleMessage(text, that); } catch (e2) { that.lastResult = 'error'; }
        },
        fail: function (err) {
          try { log('subscribe fail ' + JSON.stringify(err)); } catch (e3) {}
        }
      };
      try { MC.subscribeMsg(this.usageSub); } catch (e4) { this.usageSub = null; }
    },
    onShow: function (o) {},
    onHide: function (o) {},
    onExit: function (o) {
      var MC = null;
      if (this.svcCheck !== null && this.svcCheck !== undefined) {
        try { clearTimeout(this.svcCheck); } catch (e0) {}
        this.svcCheck = null;
      }
      if (this.usageSub) {
        try { MC = require('mobileConnection'); MC.unsubscribeMsg(this.usageSub); } catch (e) {}
        this.usageSub = null;
      }
      // hand the reciver back to the service (it re-subscribes in onStartCommand); harmless when it never left
      if (this.serviceStarted) { startService('resubscribe', null); }
    }
  });
})();
