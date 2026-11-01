// com.claude.usage service/usageService.js -- background receiver for PC usage pushes (intent 30001).
// ES5.1 only (JerryScript snapshot v17): var/function, no let/const/arrow/class/template strings.
//
// Why: the firmware refuses an app message (sendMsg code 204) for an app that is not running and does not wake it.
// A service outlives the app's pages: the launcher starts system services by URI without opening their apps
// (launcher pages/startUpAnima/startUpAnima.js openserviehandler func@0x950 +40..48:
// app.serviceStart(serverarray[i]) with {uri:'app://com.realthread.Timer#service/timerService.js'}) [C].
// Ours is not in that hard-coded list, so app.js starts it: app.serviceStart({uri:'app://com.claude.usage#service/
// usageService.js', arg, success, fail}) (call shape of launcher app.js func@0x3a98 for FindPhone) [C shape].
//
// Shape = Timer's service/timerService.js (func@0x30): module.exports = {onCreate, onStartCommand(arg), onDestory}
// (sic, the firmware's spelling) [C]; we add onDestroy as an alias in case a newer firmware spells it right.
// Lifecycle semantics [I]: onCreate once when the service is instantiated, onStartCommand(arg) on every serviceStart
// (FindPhone sends arg:'stop' to a running service), onDestory on app.serviceStop / shutdown.
//
// What it does: subscribes with require('mobileConnection').subscribeMsg({reciver:'com.claude.usage', callback,
// fail}) -- a plain JS wrapper over require('system.epush').subscribe({topic:['message'], provider:'PersimWear',
// reciver, callback, fail}) (lib/mobileConnection.js func@0x6c8) [C] -- and hands each message to
// modules/usageStore.handleMessage, which validates, persists {rx, p} to systemStorage 'claude.usage.last' and
// replies {ok, v, ts, rx, shown:null, page:'service'} when taskId != -1.  The page redraws itself through
// systemStorage.onChange on that key.  Heartbeat: systemStorage 'claude.usage.svc' = {"t": secs, "sub": 1|0, "why"}
// written on each (re)subscribe so app.js can tell the service is up.
// Second source: require('system.notification').onNotification({callback}) -> usageStore.handleNotification (iOS
// Shortcut notification starting with "Claude", parsed into payload v1 with src:'notif'); heartbeat field
// "n": 1 when that listener is registered (the page registers its own only when it is not).
// Chat: every notification goes through modules/chatStore.handleAny(ev, store, ctx), which runs the usage handler
// above first, unchanged, and only when that says 'unparsed' / 'not claude' stores 'You' / 'Claude' notifications
// in the chat thread (systemStorage 'claude.chat').  Without chatStore the usage handler is called directly.
// Radio guard: onDestory/onDestroy load modules/btlink lazily and call ensureOn('svc') -- open() when the Bluetooth
// Classic radio reads off, so a service stop in the middle of an ASK cycle cannot leave it off.
(function () {
  var store = null;
  var chat = null;             // modules/chatStore (optional)
  var sub = null;              // the exact object given to subscribeMsg; unsubscribeMsg needs it (reads .protype) [C]
  var notif = null;            // the exact object given to system.notification.onNotification (offNotification needs it)
  var state = { lastResult: '', lastReply: null, count: 0, notifResult: '', notifCount: 0, radio: '' };

  function log(s) {
    try { console.log('claude.usage.svc: ' + s); } catch (e) {}
  }

  function loadStore() {
    var m = null, names = ['modules/usageStore', '../modules/usageStore'], i;
    for (i = 0; i < names.length; i++) {
      try { m = require(names[i]); } catch (e) { m = null; }
      if (m && typeof m.handleMessage === 'function') { return m; }
    }
    return null;
  }

  function loadChat() {
    var m = null, names = ['modules/chatStore', '../modules/chatStore'], i;
    for (i = 0; i < names.length; i++) {
      try { m = require(names[i]); } catch (e) { m = null; }
      if (m && typeof m.handleAny === 'function') { return m; }
    }
    return null;
  }

  function heartbeat(ok, why) {
    var t = 0;
    try { t = Math.floor(new Date().getTime() / 1000); } catch (e0) { t = 0; }
    try {
      systemStorage.setItem(store ? store.HEARTBEAT_KEY : 'claude.usage.svc',
        JSON.stringify({ t: t, sub: ok ? 1 : 0, n: notif ? 1 : 0, why: String(why) }));
    } catch (e) {}
  }

  // Second source: phone notifications (docs/ancs-notifications.md).  Re-registered on every start, dropped on destroy.
  // Unknown [?]: whether a user app may load system.notification, and whether a second listener replaces the
  // launcher's -- the owner can switch it off with systemStorage 'claude.usage.notif' = "0".
  function unlistenNotif() {
    if (!notif) { return; }
    try { if (store) { store.unlistenNotifications(notif); } } catch (e) {}
    notif = null;
  }

  function listenNotif() {
    unlistenNotif();
    if (!store || typeof store.listenNotifications !== 'function') { return; }
    if (!chat) { chat = loadChat(); }
    try {
      notif = store.listenNotifications(function (ev) {
        state.notifCount++;
        if (chat) {
          state.notifResult = chat.handleAny(ev, store, { holder: state });
        } else {
          state.notifResult = store.handleNotification(ev, { holder: state });
        }
      });
    } catch (e) { notif = null; }
  }

  function unsubscribe() {
    var MC = null;
    if (!sub) { return; }
    try { MC = require('mobileConnection'); MC.unsubscribeMsg(sub); } catch (e) { log('unsubscribe threw ' + e); }
    sub = null;
  }

  // (Re)subscribe: drop our previous subscription first, so a call after the app's own fallback subscription
  // (which may have replaced ours if the firmware keys subscribers by reciver [?]) leaves exactly one live: ours.
  function subscribe(why) {
    var MC = null, mine;
    if (!store) { store = loadStore(); }
    if (!store) { log('usageStore not loadable'); heartbeat(false, 'nostore'); return; }
    try { listenNotif(); } catch (e0) { notif = null; }
    try { MC = require('mobileConnection'); } catch (e) { MC = null; }
    if (!MC || typeof MC.subscribeMsg !== 'function') { heartbeat(false, 'nomc'); return; }
    unsubscribe();
    mine = {
      reciver: store.APP_ID,
      callback: function (text) {
        try {
          state.count++;
          state.lastResult = store.handleMessage(text, {
            holder: state,
            after: function () { return { shown: null, page: 'service' }; }
          });
        } catch (e2) { state.lastResult = 'error'; }
      },
      fail: function (err) {
        try { log('subscribe fail ' + JSON.stringify(err)); } catch (e3) {}
        if (sub === mine) { sub = null; heartbeat(false, 'fail'); }
      }
    };
    try {
      sub = mine;
      MC.subscribeMsg(mine);
      heartbeat(true, why);
    } catch (e4) {
      sub = null;
      log('subscribeMsg threw ' + e4);
      heartbeat(false, 'threw');
    }
  }

  function radioGuard() {
    var m = null, names = ['modules/btlink', '../modules/btlink'], i;
    for (i = 0; i < names.length; i++) {
      try { m = require(names[i]); } catch (e) { m = null; }
      if (m && typeof m.ensureOn === 'function') {
        try { state.radio = m.ensureOn('svc'); } catch (e2) { state.radio = 'failed'; }
        return;
      }
    }
  }

  function argOf(a) {
    try { if (a && typeof a === 'object' && a.arg !== undefined) { return a.arg; } } catch (e) {}
    return a;
  }

  module.exports = {
    state: state,
    isSubscribed: function () { return !!sub; },
    isListening: function () { return !!notif; },
    onCreate: function () {
      try { subscribe('create'); } catch (e) {}
    },
    onStartCommand: function (arg) {
      try { subscribe(argOf(arg) === undefined ? 'start' : argOf(arg)); } catch (e) {}
    },
    onDestory: function () {
      try { unsubscribe(); unlistenNotif(); heartbeat(false, 'destroy'); } catch (e) {}
      try { radioGuard(); } catch (e1) {}
    },
    onDestroy: function () {
      try { unsubscribe(); unlistenNotif(); heartbeat(false, 'destroy'); } catch (e) {}
      try { radioGuard(); } catch (e1) {}
    }
  };
  return module.exports;
})();
