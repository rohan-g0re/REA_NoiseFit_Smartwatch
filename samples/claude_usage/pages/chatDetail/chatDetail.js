// com.claude.usage pages/chatDetail/chatDetail.js -- one chat message in full, 8 lines at a time.
// Look: round3 mockup v5_phase/05_message (white Claude spark + 'Claude' + time; no icon after the name).
// ES5.1 only (JerryScript snapshot v17): var/function, no let/const/arrow/class/template strings.
//
// Opened from pages/chat/chat (tap on a thread line): pm.navigateTo({url:'pages/chatDetail/chatDetail',
// value:{index: i}}); i = index into systemStorage 'claude.chat' (modules/chatStore.load()).  pickIndex reads
// o.index, o.value.index, a bare number / numeric string, then app.getInstance().selMsg, else the newest message.
// Header: img_spark + lbl_title 'Claude' (Claude messages) or lbl_you 'You', lbl_time 'HH:MM'.  Text =
// chatStore.wrap(text, WRAP) on ln_0..ln_7; btn_up / btn_dn or a vertical swipe move STEP lines; scr_thumb (white
// thumb on the right edge) shows the position when the text does not fit.  Back: btn_back or swipe right ->
// pm.navigateBack().
(function () {
  var N_LINES = 8;
  var WRAP = 24;                          // chars per 330 px line at 25 px Gilroy (p95 width 295 px)
  var STEP = 6;
  var THUMB_X = 377, THUMB_Y = 125, THUMB_H = 295, THUMB_W = 5, THUMB_MIN = 24;
  var C_YOU = 0xffdcdad6;
  var C_CLAUDE = 0xfff0ede8;

  var touch = null, transitions = null, C = null;
  try { touch = require('touch'); } catch (e) { touch = null; }
  try { transitions = require('transitions'); } catch (e2) { transitions = null; }
  try { C = require('modules/chatStore'); } catch (e3) { C = null; }

  function isInt(x) {
    return typeof x === 'number' && isFinite(x) && Math.floor(x) === x;
  }

  function asIndex(x) {
    if (isInt(x) && x >= 0) { return x; }
    if (typeof x === 'string' && /^[0-9]+$/.test(x)) { return parseInt(x, 10); }
    return -1;
  }

  // onLoad argument (+ app instance) -> message index, -1 = newest
  function pickIndex(o, inst) {
    var i = -1;
    try {
      if (o && typeof o === 'object') {
        i = asIndex(o.index);
        if (i < 0 && o.value && typeof o.value === 'object') { i = asIndex(o.value.index); }
      } else {
        i = asIndex(o);
      }
    } catch (e) { i = -1; }
    if (i < 0) {
      try { if (inst && typeof inst === 'object') { i = asIndex(inst.selMsg); } } catch (e2) { i = -1; }
    }
    return i;
  }

  function hide() { return { hide: true }; }

  // Pure: thread + index + first line -> {bag, top}.  Exported for tests.
  function view(msgs, idx, top) {
    var out = {}, m = null, lines = [], i, n, maxTop, t, th, claude;
    if (msgs instanceof Array && msgs.length) {
      if (!isInt(idx) || idx < 0 || idx >= msgs.length) { idx = msgs.length - 1; }
      m = msgs[idx];
    }
    out.btn_back = { visible: true };
    out.div_top = { visible: true };
    if (!m || !C) {
      out.img_spark = { visible: true };
      out.lbl_title = { visible: true, value: 'Claude' };
      out.lbl_you = hide();
      out.lbl_time = hide();
      out.lbl_empty = { visible: true, value: 'no message' };
      for (i = 0; i < N_LINES; i++) { out['ln_' + i] = hide(); }
      out.btn_up = hide(); out.btn_dn = hide(); out.scr_thumb = hide();
      return { bag: out, top: 0 };
    }
    lines = C.wrap(m.text, WRAP);
    n = lines.length;
    maxTop = n > N_LINES ? n - N_LINES : 0;
    t = isInt(top) ? top : 0;
    if (t > maxTop) { t = maxTop; }
    if (t < 0) { t = 0; }
    claude = m.who !== 'you';
    out.lbl_empty = hide();
    out.img_spark = claude ? { visible: true } : hide();
    out.lbl_title = claude ? { visible: true, value: 'Claude' } : hide();
    out.lbl_you = claude ? hide() : { visible: true, value: 'You' };
    out.lbl_time = C.hhmm(m.t) ? { visible: true, value: C.hhmm(m.t) } : hide();
    for (i = 0; i < N_LINES; i++) {
      out['ln_' + i] = (t + i < n) ? { visible: true, value: lines[t + i], foreground: claude ? C_CLAUDE : C_YOU }
                                   : hide();
    }
    out.btn_up = t > 0 ? { visible: true } : hide();
    out.btn_dn = t < maxTop ? { visible: true } : hide();
    if (n > N_LINES) {
      th = Math.max(THUMB_MIN, Math.round(THUMB_H * N_LINES / n));
      out.scr_thumb = { visible: true, rect: { x: THUMB_X, y: THUMB_Y + Math.round((THUMB_H - th) * t / maxTop),
                                               width: THUMB_W, height: th } };
    } else {
      out.scr_thumb = hide();
    }
    return { bag: out, top: t };
  }

  function isTap(e) {
    try { if (e && e.type !== undefined && e.type !== 'tap') { return false; } } catch (x) {}
    return true;
  }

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
    index: -1,
    top: 0,
    leaving: false,
    lastView: null,
    view: view,
    pickIndex: pickIndex,
    onLoad: function (o) {
      var inst = null;
      this.leaving = false;
      this.top = 0;
      try { inst = app.getInstance(); } catch (e) { inst = null; }
      this.index = pickIndex(o, inst);
      try { if (touch) { touch.PageTouchInit(this); } } catch (e2) {}
      this.refresh();
    },
    onShow: function () { this.leaving = false; this.refresh(); },
    onResume: function () { this.refresh(); },
    onHide: function () {},
    onExit: function () {
      try { if (touch) { touch.PageTouchUninit(this); } } catch (e) {}
    },
    refresh: function () {
      var r, bag, id, one;
      try { r = view(C ? C.load() : [], this.index, this.top); } catch (e) {
        try { console.log('claude.usage: chatDetail view failed ' + e); } catch (e1) {}
        return;
      }
      this.top = r.top;
      bag = r.bag;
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
    scrollBy: function (n) {
      this.top = (isInt(this.top) ? this.top : 0) + n;
      if (this.top < 0) { this.top = 0; }
      this.refresh();
    },
    onUpTap: function (e) { if (isTap(e)) { this.scrollBy(-STEP); } },
    onDnTap: function (e) { if (isTap(e)) { this.scrollBy(STEP); } },
    onBackTap: function (e) { if (isTap(e)) { goBack(this); } },
    // swipe up = further down the text, swipe down = back up [?] direction naming (SDK touch.js func@0x120)
    onPageTouch: function (e) {
      var that = this;
      try {
        touch.PageTouchEvent(this, e, 0, 0, function () { goBack(that); },
          function () { that.scrollBy(-STEP); }, function () { that.scrollBy(STEP); });
      } catch (err) {}
    }
  });
})();
