// com.claude.usage pages/dayDetail/dayDetail.js -- one of the last 7 days: big token number on a starburst dial.
// ES5.1 only (JerryScript snapshot v17): var/function, no let/const/arrow/class/template strings.
//
// Opened from pages/days/days with pm.navigateTo({url:'pages/dayDetail/dayDetail', value:{index: i}}).
// onLoad(o): the index is read from o.index (Calculator tip reads `value` fields straight off its onLoad arg
// [C trace GET arg0.res; I that `value` is what arrives]), then o.value.index, then o itself when it is a number /
// numeric string (Timer timing gets value = e.target.id [?]), then app.getInstance().selDay (set by the days page),
// else 6 (today).  Renders from systemStorage 'claude.usage.last' via modules/usageFmt.weekRows(p)[index].
// Look: round3 mockup g4_starburst/03_day.  dial_base = 48 dim ticks; the day's share of the week lights
// k = round(48 * share / 100) of them clockwise from 12 o'clock: tkw_0..tkw_(k-2) white, tko_(k-1) orange (static
// images, only visible/hide change).  lbl_big = the number part of human(tok) ('558', Gilroy-Bold, centred at x 200),
// lbl_unit = its suffix ('M' / 'B' / 'k', orange superscript; its x follows the number's width, estimated from the
// font's advance widths).  Footer: lbl_date 'Wed 28   $817.85' (or 'Today ...'; the day's T3 cost from week.cdays when present), centred.
// No daily data -> "no daily data".  Back: btn_back / btn_back2 (bindtap onBackTap) or swipe right -> navigateBack.
(function () {
  var N_TICKS = 48;
  var BIG_CX = 200, BIG_SIZE = 54, UNIT_Y = 231, UNIT_W = 40, UNIT_H = 22, UNIT_GAP = 5;
  // Gilroy advance widths per 100 px (Gilroy-Medium.ttf of the watch; Bold is ~4 % wider)
  var ADV = { '0': 63, '1': 36, '2': 53, '3': 54, '4': 58, '5': 54, '6': 54, '7': 49, '8': 56, '9': 54, '.': 24, '-': 52 };
  var DATA_IDS = ['lbl_big', 'lbl_unit', 'lbl_date'];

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

  // cents -> '$817.85' (< $1,000) or '$1,234'; '' when absent (payloads without week.cdays)
  function money(c) {
    var d, s, out;
    if (typeof c !== 'number' || !isFinite(c) || Math.floor(c) !== c || c < 0) { return ''; }
    if (c < 100000) { return '$' + Math.floor(c / 100) + '.' + (c % 100 < 10 ? '0' : '') + (c % 100); }
    d = Math.round(c / 100); s = String(d); out = '';
    while (s.length > 3) { out = ',' + s.slice(-3) + out; s = s.slice(0, -3); }
    return '$' + s + out;
  }

  // week.cdays[i] of the stored payload, or undefined
  function dayCents(rec, i) {
    try { return rec.p.week.cdays instanceof Array ? rec.p.week.cdays[i] : undefined; } catch (e) { return undefined; }
  }

  // '558M' -> ['558', 'M'], '742' -> ['742', '']
  function splitUnit(t) {
    var m = /^([0-9.\-]+)([kMB]?)$/.exec(String(t));
    return m ? [m[1], m[2]] : [String(t), ''];
  }

  // estimated rendered width of the number at BIG_SIZE (Gilroy-Bold)
  function numWidth(s) {
    var w = 0, i, c;
    for (i = 0; i < s.length; i++) { c = s.charAt(i); w += ADV.hasOwnProperty(c) ? ADV[c] : 56; }
    return Math.round(w * BIG_SIZE / 100 * 1.04);
  }

  // Pure: (stored record, index 0..6, watch ms) -> {widgetId: props}.  Exported on the page for tests.
  function view(rec, index, nowMs) {
    var out = {}, rows = null, r, i, today, isToday, share, k, parts, x;
    if (F && rec) { try { rows = F.weekRows(rec.p); } catch (e) { rows = null; } }
    out.dial_base = { visible: true };
    out.btn_back = { visible: true };
    out.btn_back2 = { visible: true };
    share = null;
    if (rows) { r = rows[index]; share = r.share; }
    k = share === null ? 0 : Math.round(N_TICKS * share / 100);
    for (i = 0; i < N_TICKS; i++) {
      out['tkw_' + i] = i < k - 1 ? { visible: true } : { hide: true };
      out['tko_' + i] = i === k - 1 ? { visible: true } : { hide: true };
    }
    if (!rows) {
      for (i = 0; i < DATA_IDS.length; i++) { out[DATA_IDS[i]] = { hide: true }; }
      out.lbl_empty = { visible: true, value: rec ? 'no daily data' : 'no data yet' };
      return out;
    }
    out.lbl_empty = { hide: true };
    today = F.localDay(nowMs);
    isToday = r.last && (r.day === null || today === null || r.day === today);
    parts = splitUnit(r.text);
    out.lbl_big = { visible: true, value: parts[0] };
    x = BIG_CX + Math.round(numWidth(parts[0]) / 2) + UNIT_GAP;
    out.lbl_unit = parts[1] ? { visible: true, value: parts[1], rect: { x: x, y: UNIT_Y, width: UNIT_W, height: UNIT_H } }
                            : { hide: true };
    x = money(dayCents(rec, index));
    out.lbl_date = { visible: true, value: (isToday ? 'Today' : (r.wd !== '' ? r.wd + ' ' + r.dd : 'Day ' + (r.i - 6))) +
                                           (x !== '' ? '   ' + x : '') };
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
    splitUnit: splitUnit,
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
