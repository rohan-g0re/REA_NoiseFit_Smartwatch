// com.claude.usage pages/main/main.js -- the single dark screen of docs/claude-app-design.md 5.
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
(function () {
  var KEY = 'claude.usage.last';
  var HEARTBEAT_KEY = 'claude.usage.svc';
  var NOTIF_CHECK_MS = 1500;
  var TICK_MS = 60000;                    // age text is minute-granular; timer runs only while shown (design 3)
  var DASH = '--';                        // ASCII stand-ins for the design's em dash / middle dot: defaultFont
  var SEP = ' - ';                        // glyph coverage for U+2014 / U+00B7 is unverified
  var C_PRIMARY = 0xffffffff;
  var C_SECONDARY = 0xff9a9a9a;
  var C_DIM = 0xff5a5a5a;
  var C_ACCENT = 0xffd97757;
  var C_AMBER = 0xffe0a040;
  var FRESH_S = 20 * 60;
  var STALE_S = 2 * 3600;
  var BAR_X0 = 43, BAR_PITCH = 48, BAR_W = 36, BAR_BOTTOM = 410, BAR_MAX = 70, BAR_MIN = 2;
  var DAY_LETTERS = 'SMTWTFS';
  var DATA_IDS = ['lbl_header', 'dot_live', 'lbl_big', 'lbl_caption', 'tile_1', 'tile_2', 'tile_3',
    'lbl_t1_label', 'lbl_t1_value', 'lbl_t2_label', 'lbl_t2_value', 'lbl_t3_label', 'lbl_t3_value',
    'bar_0', 'bar_1', 'bar_2', 'bar_3', 'bar_4', 'bar_5', 'bar_6',
    'lbl_d0', 'lbl_d1', 'lbl_d2', 'lbl_d3', 'lbl_d4', 'lbl_d5', 'lbl_d6', 'lbl_footer'];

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

  function money(cents) {
    if (cents < 10000) { return '$' + (cents / 100).toFixed(2); }
    return '$' + String(Math.floor(cents / 100));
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

  // weekday letter of payload day YYYYMMDD minus `back` days (calendar arithmetic in UTC: no tz involved)
  function dayLetter(day, back) {
    var y = Math.floor(day / 10000), m = Math.floor(day / 100) % 100, d = day % 100;
    var wd = new Date(Date.UTC(y, m - 1, d - back)).getUTCDay();
    return isFinite(wd) ? DAY_LETTERS.charAt(wd) : '';
  }

  function show(bag) { bag.visible = true; return bag; }

  // Pure function: stored record + watch clock -> {widgetId: props}.  Exported on the page for tests.
  function view(rec, nowMs) {
    var out = {}, i, p, t, w, age, now, clockOk, d, watchDay, fresh, stale, late, newDay, numCol, cap, foot;
    var days, max, h, ok, v3, l3;
    if (!rec) {
      for (i = 0; i < DATA_IDS.length; i++) { out[DATA_IDS[i]] = { hide: true }; }
      out.lbl_wait = { visible: true, value: 'Waiting for PC' };
      out.lbl_wait2 = { visible: true, value: 'run push_usage_watch.py' };
      return out;
    }
    p = rec.p; t = p.today; w = p.week;
    now = Math.floor(nowMs / 1000);
    d = new Date(nowMs);
    age = now - p.ts;
    clockOk = d.getFullYear() >= 2025 && age >= -300;
    if (!clockOk) { age = 0; }
    if (age < 0) { age = 0; }
    fresh = age < FRESH_S;
    late = clockOk && age >= FRESH_S && age < STALE_S;
    stale = clockOk && age >= STALE_S;
    watchDay = d.getFullYear() * 10000 + (d.getMonth() + 1) * 100 + d.getDate();
    newDay = clockOk && isInt(p.day) && watchDay !== p.day;
    numCol = stale ? C_SECONDARY : C_PRIMARY;

    out.lbl_wait = { hide: true };
    out.lbl_wait2 = { hide: true };
    out.lbl_header = show({ value: 'CLAUDE' + SEP + 'TODAY' });
    out.dot_live = (fresh && p.act === 1) ? { visible: true } : { hide: true };

    cap = newDay ? 'no data today' + SEP + 'last ' + human(t.tok) : 'tokens today';
    if (isInt(p.v) && p.v > 1) { cap = cap + SEP + 'update app'; }
    out.lbl_big = show({ value: newDay ? DASH : human(t.tok), foreground: numCol });
    out.lbl_caption = show({ value: cap });

    out.tile_1 = show({}); out.tile_2 = show({}); out.tile_3 = show({});
    out.lbl_t1_label = show({ value: 'SESS' });
    out.lbl_t1_value = show({ value: isInt(t.sess) ? String(t.sess) : DASH, foreground: numCol });
    out.lbl_t2_label = show({ value: '7 DAYS' });
    out.lbl_t2_value = show({ value: human(w.tok), foreground: numCol });
    if (isInt(t.cost_cents)) {
      l3 = 'COST'; v3 = money(t.cost_cents);
    } else {
      l3 = 'MONTH'; v3 = (isObj(p.month) && isInt(p.month.tok)) ? human(p.month.tok) : DASH;
    }
    out.lbl_t3_label = show({ value: l3 });
    out.lbl_t3_value = show({ value: v3, foreground: numCol });

    days = w.days;
    ok = days instanceof Array && days.length === 7;
    max = 0;
    for (i = 0; ok && i < 7; i++) {
      if (typeof days[i] !== 'number' || !isFinite(days[i]) || days[i] < 0) { ok = false; } else if (days[i] > max) { max = days[i]; }
    }
    for (i = 0; i < 7; i++) {
      if (ok) {
        h = max > 0 ? Math.round(BAR_MAX * days[i] / max) : 0;
        if (h < BAR_MIN) { h = BAR_MIN; }
        out['bar_' + i] = show({ rect: { x: BAR_X0 + i * BAR_PITCH, y: BAR_BOTTOM - h, width: BAR_W, height: h } });
      } else {
        out['bar_' + i] = { hide: true };
      }
      out['lbl_d' + i] = (ok && isInt(p.day)) ? show({ value: dayLetter(p.day, 6 - i) }) : { hide: true };
    }

    if (!clockOk) {
      foot = 'updated ' + DASH;
    } else if (stale) {
      foot = 'PC offline' + SEP + ageText(age);
    } else {
      foot = 'updated ' + ageText(age);
    }
    if (clockOk && !stale && typeof p.model === 'string' && p.model.length > 0) { foot = foot + SEP + p.model.slice(0, 16); }
    out.lbl_footer = show({ value: foot, foreground: (late || stale) ? C_AMBER : C_SECONDARY });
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
    view: view,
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
      var that = this, S = null;
      if (this.notifH) { return; }
      try { S = require('modules/usageStore'); } catch (e) { S = null; }
      if (!S || typeof S.listenNotifications !== 'function') { return; }
      try {
        this.notifH = S.listenNotifications(function (ev) {
          that.notifResult = S.handleNotification(ev, {
            after: function () { if (!that.storeWatch) { that.refresh(); } }   // onChange redraws otherwise
          });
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
    // Remember the big-number string just handed to setData (null while lbl_big is hidden) so app.js can put it
    // in its reply as proof of rendering: app.js reads pm.getPageObject().lastShown; the app instance copy
    // (app.getInstance(), [I] = the App object) is a fallback in case getPageObject() returns a wrapper.
    publishShown: function (bag) {
      var s = null, inst = null;
      try {
        if (bag && bag.lbl_big && !bag.lbl_big.hide && bag.lbl_big.value !== undefined) { s = String(bag.lbl_big.value); }
      } catch (e) { s = null; }
      this.lastShown = s;
      try { inst = app.getInstance(); } catch (e1) { inst = null; }
      try { if (inst && typeof inst === 'object') { inst.lastShown = s; } } catch (e2) {}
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
