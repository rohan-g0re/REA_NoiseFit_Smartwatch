// com.claude.usage pages/main/main.js -- home: the weekly-limit % as one big number (C5 "ledger" restyle).
// ES5.1 only (JerryScript snapshot v17): var/function, no let/const/arrow/class/template strings.
//
// Renders from systemStorage key KEY ({"rx": secs, "p": payload v1}, written on intent 30001 by
// service/usageService.js, or by app.js's foreground fallback; both through modules/usageStore.js).
// Redraws on systemStorage.onChange({key: KEY, callback}) (native form, docs/sdk-modules.md 3.1) so a push the
// background service stored while this page is open shows up at once; offChange(same object) in onExit.
// Phone notifications (second source, modules/usageStore.js): the service listens; while this page is shown and the
// service's heartbeat (systemStorage 'claude.usage.svc' .n) says it is not listening, the page registers its own
// require('system.notification').onNotification listener after NOTIF_CHECK_MS and always drops it in onHide/onExit.
// Widget ids are those of main.layout.json; every update goes through this.setData({<id>: {props}}).
// Look (round3 mockup c5_ledger/01_home, chat bubble from v5_phase/01_home): lbl_big = week.pct ('87', '--' when
// null, '~83' for psrc 'budget'; 3+ chars go to the smaller lbl_big3) with the orange superscript '%' (lbl_pct /
// lbl_pct3, hidden for '--'); white, amber >= 90 %, grey when the payload is stale.  Ledger rows: 'Resets' |
// lbl_v1 = week.resets_txt ('Sun 16:59', phone line) or week.resets (unix) as watch-local 'Thu 09:00', else '--';
// '7-day cost' | lbl_v3 = week.cost_cents as '$2,188' ('--' without it); '7-day tokens' | lbl_v4 = week.tok ('6.5B');
// 'Last 7 days >' opens pages/days/days (btn_week covers the number and both rows, bindtap onWeekTap,
// pm.navigateTo({url}) = Timer onClickCustomBtn / Calculator tipPress shape, watch-app-api.md 3.1).  Row 3: the chat
// bubble (img_chat; btn_chat, bindtap onChatTap -> pages/chat/chat, shown in every state) and lbl_footer, the dim
// freshness line ('updated 3m ago', 'phone 5m ago', 'PC offline - 5h ago', amber when late/stale).
// Phone partial update (src 'notif-compact', modules/usageStore mergeCompact): p.ts = when the phone line arrived; the
// % and the resets text come from it, so the number's staleness follows p.ts.
(function () {
  var KEY = 'claude.usage.last';
  var HEARTBEAT_KEY = 'claude.usage.svc';
  var NOTIF_CHECK_MS = 1500;
  var TICK_MS = 60000;                    // age text is minute-granular; timer runs only while shown (design 3)
  var DASH = '--';                        // ASCII stand-ins for the design's em dash / middle dot: defaultFont
  var SEP = ' - ';                        // glyph coverage for U+2014 / U+00B7 is unverified
  var C_PRIMARY = 0xfff0ede8;             // warm off-white of the mockups
  var C_SECONDARY = 0xff8e8e8e;
  var C_DIM = 0xff6a6a6a;
  var C_AMBER = 0xffe0a040;
  var C_EMPTY = 0xff4a4a4a;               // the empty state's '--'
  var EMPTY_1 = 'No usage yet';
  var EMPTY_2 = 'iPhone: run Claude Usage (phone)';
  var FRESH_S = 20 * 60;
  var STALE_S = 2 * 3600;
  var DAYS_URL = 'pages/days/days';
  var CHAT_URL = 'pages/chat/chat';
  var NAV_GAP_MS = 800;                   // ignore a second tap this soon after a navigation (double push) [I]
  var WD = ['Sun', 'Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat'];
  var DATA_IDS = ['lbl_big', 'lbl_big3', 'lbl_pct', 'lbl_pct3', 'lbl_k1', 'lbl_v1', 'lbl_k3', 'lbl_v3', 'lbl_k4',
    'lbl_v4', 'lbl_k2', 'lbl_v2', 'img_go', 'lbl_footer', 'btn_week'];

  var touch = null;
  var transitions = null;
  try { touch = require('touch'); } catch (e) { touch = null; }
  try { transitions = require('transitions'); } catch (e2) { transitions = null; }

  function isInt(x) {
    return typeof x === 'number' && isFinite(x) && Math.floor(x) === x;
  }

  function isObj(x) {
    return !!x && typeof x === 'object' && !(x instanceof Array);
  }

  // same rules as claude_usage.human (docs/claude-app-design.md 2.1)
  function human(n) {
    var divs = [1e9, 1e6, 1e3], sufs = ['B', 'M', 'k'], i, v, s;
    if (typeof n !== 'number' || !isFinite(n)) { return DASH; }
    for (i = 0; i < 3; i++) {
      if (n >= divs[i]) {
        v = n / divs[i];
        if (v >= 100) { return String(Math.floor(v)) + sufs[i]; }
        s = v.toFixed(1);
        if (s.slice(-2) === '.0') { s = s.slice(0, -2); }
        return s + sufs[i];
      }
    }
    return String(Math.floor(n));
  }

  // payload % (int 0..100, or null = unknown) -> clamped int or null; same rule as modules/usageFmt.clampPct
  function clampPct(x) {
    var v;
    if (typeof x === 'number') {
      v = x;
    } else if (typeof x === 'string' && /^\s*-?[0-9]+(?:\.[0-9]+)?\s*$/.test(x)) {
      v = parseFloat(x);
    } else {
      return null;
    }
    if (!isFinite(v)) { return null; }
    v = Math.round(v);
    return v < 0 ? 0 : (v > 100 ? 100 : v);
  }

  function ageText(age) {
    if (age < 60) { return 'just now'; }
    if (age < 3600) { return Math.floor(age / 60) + 'm ago'; }
    if (age < 48 * 3600) { return Math.floor(age / 3600) + 'h ago'; }
    return Math.floor(age / 86400) + 'd ago';
  }

  function readStored() {
    var raw, obj;
    try { raw = systemStorage.getItem(KEY); } catch (e) { return null; }
    if (raw === undefined || raw === null || raw === '' || raw === 'undefined') { return null; }
    try { obj = typeof raw === 'string' ? JSON.parse(raw) : raw; } catch (e2) { return null; }
    if (!isObj(obj) || !isObj(obj.p)) { return null; }
    if (!isInt(obj.p.ts) || !isObj(obj.p.today) || !isInt(obj.p.today.tok) ||
        !isObj(obj.p.week) || !isInt(obj.p.week.tok)) { return null; }
    return obj;
  }

  function two(n) { return n < 10 ? '0' + n : String(n); }

  // cents -> '$2,188' (>= $100, whole dollars with thousands commas) or '$12.34'; '--' when absent
  function money(c) {
    var d, s, out;
    if (!isInt(c) || c < 0) { return DASH; }
    if (c < 10000) { return '$' + Math.floor(c / 100) + '.' + two(c % 100); }
    d = Math.round(c / 100); s = String(d); out = '';
    while (s.length > 3) { out = ',' + s.slice(-3) + out; s = s.slice(0, -3); }
    return '$' + s + out;
  }

  // week.resets (unix secs) -> watch-local 'Thu 09:00'; '' when absent / invalid
  function resetsText(w) {
    var d;
    if (typeof w.resets_txt === 'string' && w.resets_txt.length > 0) { return w.resets_txt.slice(0, 12); }
    if (!isInt(w.resets) || w.resets <= 0) { return ''; }
    d = new Date(w.resets * 1000);
    if (!isFinite(d.getTime())) { return ''; }
    return WD[d.getDay()] + ' ' + two(d.getHours()) + ':' + two(d.getMinutes());
  }

  function show(bag) { bag.visible = true; return bag; }

  // Pure function: stored record + watch clock -> {widgetId: props}.  Exported on the page for tests.
  function view(rec, nowMs) {
    var out = {}, i, p, w, age, now, clockOk, d, late, stale, compact, pct, big, col, rt, foot;
    out.img_chat = show({}); out.btn_chat = show({});    // chat entry: always available
    if (!rec) {
      // empty state (fresh install / after a factory reset): the big number as a dim '--', the ledger rows replaced
      // by two hint lines naming the phone feed (docs/ios-usage-shortcut.md: the iPhone shortcut 'Claude Usage
      // (phone)' posts the line this app parses from the mirrored notification; the PC push still works too)
      for (i = 0; i < DATA_IDS.length; i++) { out[DATA_IDS[i]] = { hide: true }; }
      out.lbl_big = show({ value: DASH, foreground: C_EMPTY });
      out.lbl_wait = { visible: true, value: EMPTY_1 };
      out.lbl_wait2 = { visible: true, value: EMPTY_2 };
      return out;
    }
    p = rec.p; w = p.week;
    now = Math.floor(nowMs / 1000);
    d = new Date(nowMs);
    age = now - p.ts;
    clockOk = d.getFullYear() >= 2025 && age >= -300;
    if (!clockOk) { age = 0; }
    if (age < 0) { age = 0; }
    late = clockOk && age >= FRESH_S && age < STALE_S;
    stale = clockOk && age >= STALE_S;
    compact = p.src === 'notif-compact';

    out.lbl_wait = { hide: true };
    out.lbl_wait2 = { hide: true };
    // weekly limit (week.pct): the big number; week.psrc 'budget' = estimate -> '~83' (docs/claude-app-design.md 2)
    pct = clampPct(w.pct);
    big = pct === null ? DASH : (w.psrc === 'budget' ? '~' : '') + pct;
    col = stale ? C_SECONDARY : (pct !== null && pct >= 90 ? C_AMBER : C_PRIMARY);
    if (big.length <= 2) {
      out.lbl_big = show({ value: big, foreground: col });
      out.lbl_big3 = { hide: true };
      out.lbl_pct = pct === null ? { hide: true } : show({});
      out.lbl_pct3 = { hide: true };
    } else {
      out.lbl_big = { hide: true };
      out.lbl_big3 = show({ value: big, foreground: col });
      out.lbl_pct = { hide: true };
      out.lbl_pct3 = show({});
    }
    rt = resetsText(w);
    out.lbl_k1 = show({});
    out.lbl_v1 = show({ value: rt === '' ? DASH : rt });
    out.lbl_k3 = show({});
    out.lbl_v3 = show({ value: money(w.cost_cents) });
    out.lbl_k4 = show({});
    out.lbl_v4 = show({ value: human(w.tok) });
    out.lbl_k2 = show({});
    out.lbl_v2 = { hide: true };
    out.img_go = show({});
    out.btn_week = show({});

    if (!clockOk) {
      foot = 'updated ' + DASH;
    } else if (compact) {
      foot = 'phone ' + ageText(age);
    } else if (stale) {
      foot = 'PC offline' + SEP + ageText(age);
    } else {
      foot = 'updated ' + ageText(age);
    }
    if (isInt(p.v) && p.v > 1) { foot = foot + SEP + 'update app'; }
    out.lbl_footer = show({ value: foot, foreground: (late || stale) ? C_AMBER : C_DIM });
    return out;
  }

  Page({
    ticker: null,
    storeWatch: null,
    notifH: null,
    notifCheck: null,
    notifResult: '',
    lastView: null,
    lastShown: null,
    lastNav: null,
    navT: 0,
    view: view,
    clampPct: clampPct,
    human: human,
    onLoad: function (o) {
      try { if (touch) { touch.PageTouchInit(this); } } catch (e) {}
      this.watchStore();
      this.refresh();
    },
    onShow: function () {
      var that = this;
      this.refresh();
      this.stopTicker();
      try { this.ticker = setInterval(function () { that.refresh(); }, TICK_MS); } catch (e) { this.ticker = null; }
      this.stopNotifCheck();
      try {
        this.notifCheck = setTimeout(function () {
          that.notifCheck = null;
          if (!that.serviceListening()) { that.listenNotif(); }
        }, NOTIF_CHECK_MS);
      } catch (e2) { this.notifCheck = null; }
    },
    onResume: function () { this.refresh(); },
    onHide: function () { this.stopTicker(); this.stopNotifCheck(); this.unlistenNotif(); },
    onExit: function () {
      this.stopTicker();
      this.unwatchStore();
      this.stopNotifCheck();
      this.unlistenNotif();
      try { if (touch) { touch.PageTouchUninit(this); } } catch (e) {}
    },
    // systemStorage.onChange({key, callback}) / offChange(sameObj) [C Timer timing.js +63..75]; e.new_value unused,
    // refresh() re-reads and re-validates the key itself.
    watchStore: function () {
      var that = this, w;
      if (this.storeWatch) { return; }
      w = { key: KEY, callback: function (e) { try { that.refresh(); } catch (x) {} } };
      try {
        if (typeof systemStorage.onChange === 'function') { systemStorage.onChange(w); this.storeWatch = w; }
      } catch (e2) { this.storeWatch = null; }
    },
    unwatchStore: function () {
      if (!this.storeWatch) { return; }
      try { systemStorage.offChange(this.storeWatch); } catch (e) {}
      this.storeWatch = null;
    },
    // true when the service's heartbeat from this app launch says its notification listener is registered
    serviceListening: function () {
      var raw, hb, since = 0, inst = null;
      try { inst = app.getInstance(); if (inst && typeof inst.launchT === 'number') { since = inst.launchT; } } catch (e) {}
      try { raw = systemStorage.getItem(HEARTBEAT_KEY); } catch (e1) { return false; }
      if (typeof raw !== 'string' || raw === '' || raw === 'undefined') { return false; }
      try { hb = JSON.parse(raw); } catch (e2) { return false; }
      return isObj(hb) && hb.n === 1 && typeof hb.t === 'number' && hb.t >= since - 5;
    },
    listenNotif: function () {
      var that = this, S = null, C = null;
      if (this.notifH) { return; }
      try { S = require('modules/usageStore'); } catch (e) { S = null; }
      if (!S || typeof S.listenNotifications !== 'function') { return; }
      try { C = require('modules/chatStore'); } catch (e1) { C = null; }
      if (C && typeof C.handleAny !== 'function') { C = null; }
      try {
        this.notifH = S.listenNotifications(function (ev) {
          var ctx = { after: function () { if (!that.storeWatch) { that.refresh(); } } };   // onChange redraws otherwise
          that.notifResult = C ? C.handleAny(ev, S, ctx) : S.handleNotification(ev, ctx);
        });
      } catch (e2) { this.notifH = null; }
    },
    unlistenNotif: function () {
      var S = null;
      if (!this.notifH) { return; }
      try { S = require('modules/usageStore'); S.unlistenNotifications(this.notifH); } catch (e) {}
      this.notifH = null;
    },
    stopNotifCheck: function () {
      if (this.notifCheck !== null && this.notifCheck !== undefined) {
        try { clearTimeout(this.notifCheck); } catch (e) {}
      }
      this.notifCheck = null;
    },
    stopTicker: function () {
      if (this.ticker !== null && this.ticker !== undefined) {
        try { clearInterval(this.ticker); } catch (e) {}
      }
      this.ticker = null;
    },
    // called by onLoad/onShow/the ticker, the storage watcher, and by app.js after it persisted a payload itself
    refresh: function () {
      var bag, id, one;
      try { bag = view(readStored(), new Date().getTime()); } catch (e) {
        try { console.log('claude.usage: view failed ' + e); } catch (e1) {}
        return;
      }
      this.lastView = bag;
      try {
        this.setData(bag);
      } catch (e2) {
        for (id in bag) {                 // one bad widget/prop must not blank the whole screen
          if (bag.hasOwnProperty(id)) {
            one = {};
            one[id] = bag[id];
            try { this.setData(one); } catch (e3) {}
          }
        }
      }
      try { this.publishShown(bag); } catch (e4) {}
    },
    // Remember the big-number string just handed to setData (lbl_big or lbl_big3; null while both are hidden) so app.js can put it
    // in its reply as proof of rendering: app.js reads pm.getPageObject().lastShown; the app instance copy
    // (app.getInstance(), [I] = the App object) is a fallback in case getPageObject() returns a wrapper.
    publishShown: function (bag) {
      var s = null, inst = null;
      try {
        if (bag && bag.lbl_big && !bag.lbl_big.hide && bag.lbl_big.value !== undefined) { s = String(bag.lbl_big.value); }
        else if (bag && bag.lbl_big3 && !bag.lbl_big3.hide && bag.lbl_big3.value !== undefined) { s = String(bag.lbl_big3.value); }
      } catch (e) { s = null; }
      this.lastShown = s;
      try { inst = app.getInstance(); } catch (e1) { inst = null; }
      try { if (inst && typeof inst === 'object') { inst.lastShown = s; } } catch (e2) {}
    },
    // bindtap of btn_week (transparent button over the big number and the Resets / Week rows)
    // [C] Timer mainWindow onTimeBtnClick func@0x370: transitions.appOrPageEnterAnim(true); pm.navigateTo({url, value})
    onWeekTap: function (e) { this.goTo(e, DAYS_URL); },
    // bindtap of btn_chat (transparent button over the chat bubble) -> pages/chat/chat
    onChatTap: function (e) { this.goTo(e, CHAT_URL); },
    goTo: function (e, url) {
      var t = 0;
      try { if (e && e.type !== undefined && e.type !== 'tap') { return; } } catch (x0) {}
      try { t = new Date().getTime(); } catch (xt) { t = 0; }
      if (this.navT && t && t - this.navT >= 0 && t - this.navT < NAV_GAP_MS) { return; }
      this.navT = t;
      this.lastNav = url;
      try { if (transitions) { transitions.appOrPageEnterAnim(true); } } catch (x1) {}
      try { pm.navigateTo({ url: url }); } catch (x2) {
        try { console.log('claude.usage: navigateTo failed ' + x2); } catch (x3) {}
      }
    },
    onPageTouch: function (e) {
      try {
        touch.PageTouchEvent(this, e, 0, 0, function () {
          try { if (transitions) { transitions.applist2App(); } } catch (x) {}
          app.exit();
        }, 0, 0);
      } catch (err) {}
    }
  });
})();
