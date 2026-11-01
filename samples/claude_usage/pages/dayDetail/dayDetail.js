// com.claude.usage pages/dayDetail/dayDetail.js -- one of the last 7 days: big token number, date, share of the week.
// ES5.1 only (JerryScript snapshot v17): var/function, no let/const/arrow/class/template strings.
//
// Opened from pages/days/days with pm.navigateTo({url:'pages/dayDetail/dayDetail', value:{index: i}}).
// onLoad(o): the index is read from o.index (Calculator tip reads `value` fields straight off its onLoad arg
// [C trace GET arg0.res; I that `value` is what arrives]), then o.value.index, then o itself when it is a number /
// numeric string (Timer timing gets value = e.target.id [?]), then app.getInstance().selDay (set by the days page),
// else 6 (today).  Renders from systemStorage 'claude.usage.last' via modules/usageFmt.weekRows(p)[index]:
//   lbl_title 'SUNDAY' / 'DAY -3', Today badge (last row only; hidden when its date is known and differs from the
//   watch date), lbl_big human(tok), lbl_date '2026-11-01', lbl_share '12% of the week' + fill_share bar.
// No daily data -> "no daily data".  Back: btn_back / btn_back2 (bindtap onBackTap) or swipe right -> navigateBack.
(function () {
  var NAMES = ['SUNDAY', 'MONDAY', 'TUESDAY', 'WEDNESDAY', 'THURSDAY', 'FRIDAY', 'SATURDAY'];
  var SH_X = 60, SH_Y = 384, SH_W = 290, SH_H = 12;
  var DATA_IDS = ['badge_bg', 'lbl_badge', 'lbl_big', 'lbl_caption', 'lbl_date', 'lbl_share', 'trk_share', 'fill_share'];

  var touch = null, transitions = null, F = null;
  try { touch = require('touch'); } catch (e) { touch = null; }
  try { transitions = require('transitions'); } catch (e2) { transitions = null; }
  try { F = require('modules/usageFmt'); } catch (e3) { F = null; }

  function asIndex(x) {
    var v;
    if (typeof x === 'number') { v = x; } else if (typeof x === 'string' && /^\s*[0-9]+\s*$/.test(x)) { v = parseInt(x, 10); } else { return -1; }
    return (isFinite(v) && Math.floor(v) === v && v >= 0 && v <= 6) ? v : -1;
  }

  // onLoad argument (+ app instance fallback) -> 0..6
  function pickIndex(o, inst) {
    var i = -1;
    try { if (o && typeof o === 'object') { i = asIndex(o.index); } } catch (e) { i = -1; }
    try { if (i < 0 && o && typeof o === 'object' && o.value && typeof o.value === 'object') { i = asIndex(o.value.index); } } catch (e1) {}
    if (i < 0) { i = asIndex(o); }
    try { if (i < 0 && inst && typeof inst === 'object') { i = asIndex(inst.selDay); } } catch (e2) {}
    return i < 0 ? 6 : i;
  }

  // Pure: (stored record, index 0..6, watch ms) -> {widgetId: props}.  Exported on the page for tests.
  function view(rec, index, nowMs) {
    var out = {}, rows = null, r, i, wd, today, isToday, fw, share;
    if (F && rec) { try { rows = F.weekRows(rec.p); } catch (e) { rows = null; } }
    out.lbl_back = { visible: true };
    out.btn_back = { visible: true };
    out.btn_back2 = { visible: true };
    out.lbl_hint = { visible: true, value: '< back' };
    if (!rows) {
      for (i = 0; i < DATA_IDS.length; i++) { out[DATA_IDS[i]] = { hide: true }; }
      out.lbl_title = { visible: true, value: 'DAY' };
      out.lbl_empty = { visible: true, value: rec ? 'no daily data' : 'no data yet' };
      return out;
    }
    r = rows[index];
    out.lbl_empty = { hide: true };
    wd = -1;
    if (r.day !== null) { for (i = 0; i < 7; i++) { if (F.WD[i] === r.wd) { wd = i; } } }
    out.lbl_title = { visible: true, value: wd >= 0 ? NAMES[wd] : (r.last ? 'TODAY' : 'DAY ' + (r.i - 6)) };
    today = F.localDay(nowMs);
    isToday = r.last && (r.day === null || today === null || r.day === today);
    out.badge_bg = isToday ? { visible: true } : { hide: true };
    out.lbl_badge = isToday ? { visible: true, value: 'Today' } : { hide: true };
    out.lbl_big = { visible: true, value: r.text };
    out.lbl_caption = { visible: true, value: r.tok === 1 ? 'token' : 'tokens' };
    out.lbl_date = r.day !== null ? { visible: true, value: F.isoDate(r.day) } : { hide: true };
    share = r.share;
    out.lbl_share = { visible: true, value: (share === null ? '--' : share + '%') + ' of the week' };
    out.trk_share = { visible: true };
    fw = share === null ? 0 : Math.round(SH_W * share / 100);
    out.fill_share = fw >= 2 ? { visible: true, rect: { x: SH_X, y: SH_Y, width: fw, height: SH_H } } : { hide: true };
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
    index: 6,
    leaving: false,
    storeWatch: null,
    lastView: null,
    view: view,
    pickIndex: pickIndex,
    onLoad: function (o) {
      var inst = null;
      try { inst = app.getInstance(); } catch (e0) { inst = null; }
      this.index = pickIndex(o, inst);
      this.leaving = false;
      try { if (touch) { touch.PageTouchInit(this); } } catch (e) {}
      this.watchStore();
      this.refresh();
    },
    onShow: function () { this.refresh(); },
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
      try { bag = view(F ? F.readStored() : null, this.index, new Date().getTime()); } catch (e) {
        try { console.log('claude.usage: detail view failed ' + e); } catch (e1) {}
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
