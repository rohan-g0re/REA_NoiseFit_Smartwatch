// com.claude.usage pages/days/days.js -- the last 7 days, one tappable row each (oldest at the top, today last).
// Look: round3 mockup v4_reserve/02_week ('Week' title + total, weekday/date, comb bar of 42 ticks, tokens).
// ES5.1 only (JerryScript snapshot v17): var/function, no let/const/arrow/class/template strings.
//
// Opened from pages/main/main (tap on the weekly-limit row / bars: pm.navigateTo({url:'pages/days/days'})).
// Renders from systemStorage 'claude.usage.last' ({rx, p}, same record as the main page) through
// modules/usageFmt.weekRows(p): row i = {wd 'Mon', dd '26', label, text '558M', frac (bar), share, day}.  week.days
// absent or invalid -> rows hidden and "no daily data".  Redraws on systemStorage.onChange of that key while loaded.
// Bar: bar_i is a fill panel under a static tick mask (mask_i); its width is snapped to whole ticks, n = round(42 *
// frac) (at least 1 when tok > 0) -> width 4 n - 2, hidden at n = 0.  lbl_total = week.tok ('--' for a phone partial).
//
// Taps: transparent buttons row_0..row_6 (bindtap onRowTap; e.target.id = 'row_<i>' [C Timer onTimeBtnClick uses
// e.target.id]) -> pm.navigateTo({url:'pages/dayDetail/dayDetail', value:{index: i}}) (Calculator tipPress shape,
// target onLoad(o) reads o.index; the index is also left in app.getInstance().selDay for the detail page in case the
// firmware wraps or drops `value` [?]).  Back: btn_back (bindtap onBackTap) or swipe right (touch.PageTouchEvent cb)
// -> transitions.appOrPageEnterAnim(); pm.navigateBack() (non-first page pattern, docs/watch-app-api.md 3).
(function () {
  var DETAIL_URL = 'pages/dayDetail/dayDetail';
  var BAR_X = 125, BAR_H = 20, TICKS = 42, TICK_PITCH = 4, TICK_W = 2;
  var YC0 = 170, PITCH = 45;
  var NAV_GAP_MS = 800;                   // ignore a second row tap this soon after a navigation (double push) [I]
  var C_PRIMARY = 0xfff0ede8;
  var C_SECONDARY = 0xff8a8a8a;
  var C_ACCENT = 0xffda7353;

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
    var out = {}, rows = null, i, r, n, ok, yc, wd, dd;
    if (F && rec) { try { rows = F.weekRows(rec.p); } catch (e) { rows = null; } }
    ok = !!rows;
    out.img_spark = { visible: true };
    out.img_title = { visible: true };
    out.btn_back = { visible: true };
    out.lbl_empty = ok ? { hide: true } : { visible: true, value: rec ? 'no daily data' : 'no data yet' };
    out.dot_today = (ok && rows[6].last) ? { visible: true } : { hide: true };
    for (i = 0; i < 7; i++) {
      if (!ok) {
        out['lbl_wd_' + i] = { hide: true };
        out['lbl_dd_' + i] = { hide: true };
        out['trk_' + i] = { hide: true };
        out['bar_' + i] = { hide: true };
        out['mask_' + i] = { hide: true };
        out['lbl_tok_' + i] = { hide: true };
        out['row_' + i] = { hide: true };
        continue;
      }
      r = rows[i];
      yc = YC0 + PITCH * i;
      if (r.wd !== '') { wd = r.wd; dd = r.dd; } else { wd = r.label; dd = ''; }
      out['lbl_wd_' + i] = { visible: true, value: wd, foreground: r.last ? C_ACCENT : C_SECONDARY };
      out['lbl_dd_' + i] = { visible: true, value: dd, foreground: r.last ? C_ACCENT : C_PRIMARY };
      n = r.tok > 0 ? Math.round(TICKS * r.frac) : 0;
      if (r.tok > 0 && n < 1) { n = 1; }
      out['trk_' + i] = { visible: true };
      // fill colour comes from the layout (bar_6 = accent): no setData prop for a panel's bg colour is known
      out['bar_' + i] = n > 0 ? { visible: true, rect: { x: BAR_X, y: yc - BAR_H / 2, width: TICK_PITCH * n - (TICK_PITCH - TICK_W),
                                                       height: BAR_H } } : { hide: true };
      out['mask_' + i] = { visible: true };
      out['lbl_tok_' + i] = { visible: true, value: r.text, foreground: r.last ? C_ACCENT : C_PRIMARY };
      out['row_' + i] = { visible: true };
    }
    out.lbl_total = rec ? { visible: true, value: (F && rec.p.partial !== 1) ? F.human(rec.p.week.tok) : '--' }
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
