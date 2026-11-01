// com.claude.usage pages/days/days.js -- the last 7 days, one tappable row each (oldest at the top, today last).
// ES5.1 only (JerryScript snapshot v17): var/function, no let/const/arrow/class/template strings.
//
// Opened from pages/main/main (tap on the weekly-limit row / bars: pm.navigateTo({url:'pages/days/days'})).
// Renders from systemStorage 'claude.usage.last' ({rx, p}, same record as the main page) through
// modules/usageFmt.weekRows(p): row i = {label 'Mon 26', text '558M', frac (bar), share, day}.  week.days absent or
// invalid -> rows hidden and "no daily data".  Redraws on systemStorage.onChange of that key while loaded.
//
// Taps: transparent buttons row_0..row_6 (bindtap onRowTap; e.target.id = 'row_<i>' [C Timer onTimeBtnClick uses
// e.target.id]) -> pm.navigateTo({url:'pages/dayDetail/dayDetail', value:{index: i}}) (Calculator tipPress shape,
// target onLoad(o) reads o.index; the index is also left in app.getInstance().selDay for the detail page in case the
// firmware wraps or drops `value` [?]).  Back: btn_back (bindtap onBackTap) or swipe right (touch.PageTouchEvent cb)
// -> transitions.appOrPageEnterAnim(); pm.navigateBack() (non-first page pattern, docs/watch-app-api.md 3).
(function () {
  var DETAIL_URL = 'pages/dayDetail/dayDetail';
  var BAR_X = 156, BAR_MAXW = 96, BAR_H = 10, BAR_MINW = 2;
  var Y0 = 84, PITCH = 52, RH = 48;
  var NAV_GAP_MS = 800;                   // ignore a second row tap this soon after a navigation (double push) [I]
  var C_PRIMARY = 0xffffffff;
  var C_SECONDARY = 0xff9a9a9a;
  var C_ACCENT = 0xffd97757;
  var C_AMBER = 0xffe0a040;

  var touch = null, transitions = null, F = null;
  try { touch = require('touch'); } catch (e) { touch = null; }
  try { transitions = require('transitions'); } catch (e2) { transitions = null; }
  try { F = require('modules/usageFmt'); } catch (e3) { F = null; }

  function rowIndex(e) {
    var id = null, m;
    try { id = e.target.id; } catch (x) { id = null; }
    if (typeof id !== 'string') { return -1; }
    m = /^row_([0-6])$/.exec(id);
    return m ? parseInt(m[1], 10) : -1;
  }

  // Pure: stored record -> {widgetId: props}.  Exported on the page for tests.
  function view(rec) {
    var out = {}, rows = null, i, r, w, ok, pct, foot, p;
    if (F && rec) { try { rows = F.weekRows(rec.p); } catch (e) { rows = null; } }
    ok = !!rows;
    out.lbl_title = { visible: true, value: 'LAST 7 DAYS' };
    out.lbl_back = { visible: true };
    out.btn_back = { visible: true };
    out.lbl_empty = ok ? { hide: true } : { visible: true, value: rec ? 'no daily data' : 'no data yet' };
    for (i = 0; i < 7; i++) {
      if (!ok) {
        out['rowbg_' + i] = { hide: true };
        out['lbl_day_' + i] = { hide: true };
        out['bar_' + i] = { hide: true };
        out['lbl_tok_' + i] = { hide: true };
        out['row_' + i] = { hide: true };
        continue;
      }
      r = rows[i];
      w = r.tok > 0 ? Math.round(BAR_MAXW * r.frac) : 0;
      if (w < BAR_MINW) { w = BAR_MINW; }
      out['rowbg_' + i] = { visible: true };
      out['lbl_day_' + i] = { visible: true, value: r.last ? r.label + ' *' : r.label,
                              foreground: r.last ? C_ACCENT : C_SECONDARY };
      // bar colour comes from the layout (bar_6 = accent): no setData prop for a panel's bg colour is known
      out['bar_' + i] = { visible: true,
                          rect: { x: BAR_X, y: Y0 + PITCH * i + Math.floor((RH - BAR_H) / 2), width: w, height: BAR_H } };
      out['lbl_tok_' + i] = { visible: true, value: r.text, foreground: C_PRIMARY };
      out['row_' + i] = { visible: true };
    }
    foot = '';
    if (rec) {
      p = rec.p;
      pct = F ? F.clampPct(p.week.pct) : null;
      foot = '7d ' + ((F && p.partial !== 1) ? F.human(p.week.tok) : '--') + ' - WEEK ' +
             (pct === null ? '--' : (p.week.psrc === 'budget' ? '~' : '') + pct + '%');
    }
    out.lbl_week = rec ? { visible: true, value: foot, foreground: (pct !== null && pct >= 90) ? C_AMBER : C_SECONDARY }
                       : { hide: true };
    return out;
  }

  // Back = the sub-page swipe callback of Calculator tip.js func@0x340/0x368 [C]: appOrPageEnterAnim() (no arg = exit
  // animation, SDK transitions.js func@0x400) then pm.navigateBack().  `pg.leaving` stops a second pop when a swipe
  // delivers both a dragExit and a touchend, or the back button is tapped twice [I]; cleared again on failure.
  function goBack(pg) {
    if (pg && pg.leaving) { return; }
    if (pg) { pg.leaving = true; }
    try { if (transitions) { transitions.appOrPageEnterAnim(); } } catch (x) {}
    try { pm.navigateBack(); } catch (x2) {
      if (pg) { pg.leaving = false; }
      try { console.log('claude.usage: navigateBack failed ' + x2); } catch (x3) {}
    }
  }

  Page({
    storeWatch: null,
    lastView: null,
    lastNav: null,
    navT: 0,
    leaving: false,
    view: view,
    onLoad: function (o) {
      this.leaving = false;
      try { if (touch) { touch.PageTouchInit(this); } } catch (e) {}
      this.watchStore();
      this.refresh();
    },
    onShow: function () { this.leaving = false; this.refresh(); },
    onResume: function () { this.refresh(); },
    onHide: function () {},
    onExit: function () {
      this.unwatchStore();
      try { if (touch) { touch.PageTouchUninit(this); } } catch (e) {}
    },
    watchStore: function () {
      var that = this, w;
      if (this.storeWatch || !F) { return; }
      w = { key: F.KEY, callback: function (e) { try { that.refresh(); } catch (x) {} } };
      try {
        if (typeof systemStorage.onChange === 'function') { systemStorage.onChange(w); this.storeWatch = w; }
      } catch (e2) { this.storeWatch = null; }
    },
    unwatchStore: function () {
      if (!this.storeWatch) { return; }
      try { systemStorage.offChange(this.storeWatch); } catch (e) {}
      this.storeWatch = null;
    },
    refresh: function () {
      var bag, id, one;
      try { bag = view(F ? F.readStored() : null); } catch (e) {
        try { console.log('claude.usage: days view failed ' + e); } catch (e1) {}
        return;
      }
      this.lastView = bag;
      try {
        this.setData(bag);
      } catch (e2) {
        for (id in bag) {
          if (bag.hasOwnProperty(id)) {
            one = {};
            one[id] = bag[id];
            try { this.setData(one); } catch (e3) {}
          }
        }
      }
    },
    onRowTap: function (e) {
      var i = rowIndex(e), inst = null, t = 0;
      try { if (e && e.type !== undefined && e.type !== 'tap') { return; } } catch (x0) {}
      if (i < 0) { return; }
      try { t = new Date().getTime(); } catch (xt) { t = 0; }
      if (this.navT && t && t - this.navT >= 0 && t - this.navT < NAV_GAP_MS) { return; }
      this.navT = t;
      try { inst = app.getInstance(); if (inst && typeof inst === 'object') { inst.selDay = i; } } catch (x1) {}
      this.lastNav = i;
      try { if (transitions) { transitions.appOrPageEnterAnim(true); } } catch (x2) {}
      try { pm.navigateTo({ url: DETAIL_URL, value: { index: i } }); } catch (x3) {
        try { console.log('claude.usage: navigateTo failed ' + x3); } catch (x4) {}
      }
    },
    onBackTap: function (e) {
      try { if (e && e.type !== undefined && e.type !== 'tap') { return; } } catch (x0) {}
      goBack(this);
    },
    onPageTouch: function (e) {
      var that = this;
      // PageTouchEvent(page, e, onLongPress, onSwipeLeft, onSwipeRight, onSwipeDown, onSwipeUp) (SDK touch.js func@0x120)
      try { touch.PageTouchEvent(this, e, 0, 0, function () { goBack(that); }, 0, 0); } catch (err) {}
    }
  });
})();
