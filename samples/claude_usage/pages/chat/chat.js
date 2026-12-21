// com.claude.usage pages/chat/chat.js -- the "Claude Watch" thread (You / Claude notifications) + ASK button.
// ES5.1 only (JerryScript snapshot v17): var/function, no let/const/arrow/class/template strings.
//
// Opened from pages/main/main (CHAT pill: pm.navigateTo({url:'pages/chat/chat'})).  Renders systemStorage
// 'claude.chat' (modules/chatStore: array of {t, who, text}, oldest first) and 'claude.chat.state' ({phase, t, busy}).
// Look: round3 mockup v4_reserve/04_chat with the smaller starburst mic ring of g4_starburst/04_chat.
// Labels are single-line [I], so the thread is flattened by rowsOf(): per message a gap line (1 px divider, not before
// the first), one tag line ('You' / orange spark + 'Claude') and the text word-wrapped to WRAP chars (blank lines
// dropped; at most PER_MSG lines, the last one ending in '...' with a chevron on the middle line when cut; the whole
// text is on the detail page).  The last N_LINES of that list fill the 8 line slots (newest at the bottom; slot i =
// div_i / tgy_i / spk_i + tgc_i / ln_i + chev_i); `offset` = lines scrolled back from the bottom, changed by btn_up /
// btn_dn (transparent, right edge) or a vertical swipe (STEP lines), reset to 0 when a new message arrives; scr_thumb
// shows the position when the thread is longer than the slots.  tap_i (transparent button over line i) opens
// pages/chatDetail/chatDetail with value {index: <message index>} (also left in app.getInstance().selMsg).
//
// ASK (btn_ask): modules/btlink.cycle(cb) switches the watch's Bluetooth Classic radio off and on again
// (require('bluetooth').close()/open(), the launcher's own BT toggle); the HFP link reconnecting fires the owner's
// iPhone automation "Bluetooth connected -> run Shortcut Claude Watch".  Safety: (1) btlink calls open() 1.5 s after
// close() whatever happens, then retries open() up to 3x at 2 s while isPowerOn() is not true, and onHide/onExit call
// btlink.ensureOn() (open() when isPowerOn() reads false); (2) if require('bluetooth') is missing or getState()
// reports an error, the tap shows "BT API unavailable" and does nothing else; (3) a tap while a cycle runs (state phase 'listening' with
// busy 1 and younger than BUSY_S, or btlink.busy()) is ignored.  btn_ask = the mic ring (img_ring; img_ring_on,
// orange, while the overlay is up); lbl_phase under it says 'Tap to ask' or the phase.  Phase: 'listening' busy 1 at the tap (overlay
// "Reconnecting..."), then 'listening' busy 0 with t = cycle end (overlay "Listening... / speak now" for LISTEN_S);
// a 'You' notification (phase 'waiting') or 'Claude' ('answered') closes it, and so does a tap on it once the cycle
// has ended.  lbl_link = live link state: btlink.getState() on load, every LINK_EVERY ticks and after a cycle, plus
// btlink.watch() (bt.onStatusChange) registered in onShow and removed in onHide/onExit; shown (top of the screen) only
// when the link is not connected or the API is unavailable.
// Redraws on systemStorage.onChange of both keys while loaded, and every TICK_MS while shown (overlay timeout).
// Notifications: the service routes them (chatStore.handleAny); while this page is shown and the service heartbeat
// says it is not listening, the page registers its own listener after NOTIF_CHECK_MS (same rule as the main page)
// and drops it in onHide/onExit.  Back: btn_back or swipe right -> pm.navigateBack().
// Debug footer: lbl_dbg1 'last: <title> | <sender>' and lbl_dbg2 '<text head>' (newlines shown as ' / ') of the newest
// entry of systemStorage 'claude.notif.raw' (written by modules/usageStore's listener wrapper before any matching), so
// the owner can read on the wrist what ANCS actually delivered.
(function () {
  var DETAIL_URL = 'pages/chatDetail/chatDetail';
  var HEARTBEAT_KEY = 'claude.usage.svc';
  var N_LINES = 8;
  var WRAP = 23;                          // chars per 290 px line at 23 px Gilroy (p95 width 262 px, max 288)
  var PER_MSG = 3;
  var STEP = 4;
  var THUMB_Y = 46, THUMB_H = 240, THUMB_MIN = 16, THUMB_X = 396, THUMB_W = 3;
  var LISTEN_S = 20;                      // overlay after the cycle ended
  var BUSY_S = 30;                        // a 'busy' state older than this no longer blocks ASK
  var WAIT_S = 180;
  var TICK_MS = 5000;
  var LINK_EVERY = 6;
  var NOTIF_CHECK_MS = 1500;
  var NAV_GAP_MS = 800;
  var C_YOU = 0xffdcdad6;
  var C_CLAUDE = 0xfff0ede8;
  var OV_IDS = ['ov_bg', 'lbl_ov1', 'lbl_ov2', 'lbl_ov3', 'lbl_ov4', 'lbl_ov5', 'btn_ov'];
  var RAW_KEY = 'claude.notif.raw';
  var DBG_W = 38;                         // chars per 330 px line at 16 px [?]

  var touch = null, transitions = null, C = null, BT = null;
  try { touch = require('touch'); } catch (e) { touch = null; }
  try { transitions = require('transitions'); } catch (e2) { transitions = null; }
  try { C = require('modules/chatStore'); } catch (e3) { C = null; }
  try { BT = require('modules/btlink'); } catch (e4) { BT = null; }

  function isInt(x) {
    return typeof x === 'number' && isFinite(x) && Math.floor(x) === x;
  }

  function nowSecs() {
    try { return Math.floor(new Date().getTime() / 1000); } catch (e) { return 0; }
  }

  // btlink.getState result -> status line
  function linkText(r) {
    if (!r || typeof r !== 'object') { return 'link: --'; }
    if (!r.ok) { return 'BT API unavailable'; }
    if (r.connected === true) { return 'link: connected'; }
    return 'link: disconnected' + (r.power === false ? ' (BT off)' : '');
  }

  // btlink.cycle result (null = still running) -> the overlay's two small lines
  function cycleText(r) {
    if (!r || typeof r !== 'object') { return ['Bluetooth off, then on', 'Shortcut starts on reconnect']; }
    if (r.ok) { return ['link back: connected', 'Shortcut starting on phone']; }
    return ['link: ' + String(r.err || 'not back').slice(0, 24), 'run the Shortcut on the phone'];
  }

  // state + clock -> {phase, age, busy (a cycle runs), listening (overlay shown)}
  function phaseInfo(st, nowS) {
    var phase = st && st.phase ? st.phase : 'idle';
    var age = (st && isInt(st.t) && isInt(nowS)) ? nowS - st.t : 0;
    var busy = phase === 'listening' && st.busy === 1 && age >= -5 && age < BUSY_S;
    return { phase: phase, age: age, busy: busy,
             listening: busy || (phase === 'listening' && st.busy !== 1 && age >= -5 && age < LISTEN_S) };
  }

  function hide() { return { hide: true }; }

  function s1(x) {
    if (x === undefined || x === null) { return ''; }
    try { return String(x); } catch (e) { return ''; }
  }

  function ascii(s) {
    try { if (C && typeof C.asciify === 'function') { return C.asciify(s); } } catch (e) {}
    return s;
  }

  // newest raw notification {sender, title, text, arrived_time} from RAW_KEY, or null
  function lastRaw() {
    var raw, arr;
    try { raw = systemStorage.getItem(RAW_KEY); } catch (e) { return null; }
    if (typeof raw !== 'string' || raw === '' || raw === 'undefined') { return null; }
    try { arr = JSON.parse(raw); } catch (e2) { return null; }
    if (!(arr instanceof Array) || !arr.length || !arr[arr.length - 1] || typeof arr[arr.length - 1] !== 'object') {
      return null;
    }
    return arr[arr.length - 1];
  }

  // raw entry -> the two debug footer lines
  function dbgText(r) {
    var a, b;
    if (!r || typeof r !== 'object') { return ['last notif: none', '']; }
    a = 'last: ' + ascii(s1(r.title)).replace(/\s+/g, ' ') + ' | ' + ascii(s1(r.sender)).replace(/\s+/g, ' ');
    b = ascii(s1(r.text)).replace(/^\s+|\s+$/g, '').replace(/\s*(\r\n|\r|\n)\s*/g, ' / ').replace(/[ \t]+/g, ' ');
    return [a.slice(0, DBG_W).replace(/\s+$/, ''), b.slice(0, DBG_W).replace(/\s+$/, '')];
  }

  // last kept line of a cut message + '...' within WRAP chars
  function ellip(t) {
    var s = t, k;
    if (s.length + 3 > WRAP) {
      s = s.slice(0, WRAP - 3);
      k = s.lastIndexOf(' ');
      if (k > WRAP / 2) { s = s.slice(0, k); }
    }
    return s.replace(/[\s.,;:]+$/, '') + '...';
  }

  // thread -> display lines {kind: 'gap'|'tag'|'text', who, idx (message index, -1 for gaps), s, chev}
  function rowsOf(msgs) {
    var out = [], i, j, m, lines, all, cut, first = true;
    if (!(msgs instanceof Array) || !C) { return out; }
    for (i = 0; i < msgs.length; i++) {
      m = msgs[i];
      if (!m || typeof m !== 'object' || (m.who !== 'you' && m.who !== 'claude') || typeof m.text !== 'string') { continue; }
      if (!first) { out.push({ kind: 'gap', who: m.who, idx: -1, s: '' }); }
      first = false;
      out.push({ kind: 'tag', who: m.who, idx: i, s: m.who === 'you' ? 'You' : 'Claude' });
      all = C.wrap(m.text, WRAP);
      lines = [];
      for (j = 0; j < all.length; j++) { if (all[j] !== '') { lines.push(all[j]); } }
      cut = lines.length > PER_MSG;
      if (cut) { lines = lines.slice(0, PER_MSG); lines[PER_MSG - 1] = ellip(lines[PER_MSG - 1]); }
      for (j = 0; j < lines.length; j++) {
        out.push({ kind: 'text', who: m.who, idx: i, s: lines[j], chev: cut && j === 1 });
      }
    }
    return out;
  }

  // Pure: thread + state + scroll offset + link/cycle results + clock -> {bag, lineMsg, offset}.
  // lineMsg[i] = index (in msgs) of the message shown on line i, -1 for an empty or gap line.  Exported for tests.
  function view(msgs, st, offset, link, cyc, nowS, raw) {
    var out = {}, flat = [], total, maxOff, off, start, i, k, ln, lineMsg = [], pi, ct, ph, dt, th, linkOk;
    try { flat = rowsOf(msgs); } catch (e) { flat = []; }
    total = flat.length;
    maxOff = total > N_LINES ? total - N_LINES : 0;
    off = isInt(offset) ? offset : 0;
    if (off > maxOff) { off = maxOff; }
    if (off < 0) { off = 0; }
    start = total > N_LINES ? total - N_LINES - off : 0;
    for (i = 0; i < N_LINES; i++) {
      k = start + i;
      ln = k < total ? flat[k] : null;
      out['div_' + i] = (ln && ln.kind === 'gap') ? { visible: true } : hide();
      out['tgy_' + i] = (ln && ln.kind === 'tag' && ln.who === 'you') ? { visible: true, value: ln.s } : hide();
      out['spk_' + i] = (ln && ln.kind === 'tag' && ln.who === 'claude') ? { visible: true } : hide();
      out['tgc_' + i] = (ln && ln.kind === 'tag' && ln.who === 'claude') ? { visible: true, value: ln.s } : hide();
      out['ln_' + i] = (ln && ln.kind === 'text') ? { visible: true, value: ln.s, foreground: ln.who === 'you' ? C_YOU : C_CLAUDE }
                                                  : hide();
      out['chev_' + i] = (ln && ln.chev) ? { visible: true } : hide();
      out['tap_' + i] = (ln && ln.idx >= 0) ? { visible: true } : hide();
      lineMsg.push(ln ? ln.idx : -1);
    }
    out.btn_up = start > 0 ? { visible: true } : hide();
    out.btn_dn = off > 0 ? { visible: true } : hide();
    if (total > N_LINES) {
      th = Math.max(THUMB_MIN, Math.round(THUMB_H * N_LINES / total));
      out.scr_thumb = { visible: true, rect: { x: THUMB_X, y: THUMB_Y + Math.round((THUMB_H - th) * start / maxOff),
                                               width: THUMB_W, height: th } };
    } else {
      out.scr_thumb = hide();
    }
    out.lbl_empty = total === 0 ? { visible: true, value: 'No messages yet' } : hide();
    out.lbl_empty2 = total === 0 ? { visible: true, value: 'tap the mic and speak' } : hide();
    out.btn_back = { visible: true };
    out.btn_ask = { visible: true };
    linkOk = !!link && typeof link === 'object' && !!link.ok && link.connected === true;
    out.lbl_link = (link && typeof link === 'object' && !linkOk) ? { visible: true, value: linkText(link) }
                                                                  : { hide: true, value: linkText(link) };

    pi = phaseInfo(st, nowS);
    ph = '';
    if (pi.busy) {
      ph = 'reconnecting...';
    } else if (pi.listening) {
      ph = 'listening...';
    } else if (pi.phase === 'waiting' && pi.age >= -5 && pi.age < WAIT_S) {
      ph = 'Claude is thinking...';
    } else if (pi.phase === 'answered' && C) {
      ph = 'answered ' + C.hhmm(st.t);
    }
    out.lbl_phase = { visible: true, value: ph ? ph : 'Tap to ask' };
    out.img_ring = pi.listening ? hide() : { visible: true };
    out.img_ring_on = pi.listening ? { visible: true } : hide();
    dt = dbgText(raw);
    out.lbl_dbg1 = { visible: true, value: dt[0] };
    out.lbl_dbg2 = dt[1] ? { visible: true, value: dt[1] } : hide();
    if (pi.listening) {
      ct = cycleText(pi.busy ? null : cyc);
      out.ov_bg = { visible: true };
      out.lbl_ov1 = { visible: true, value: pi.busy ? 'Reconnecting...' : 'Listening...' };
      out.lbl_ov2 = { visible: true, value: pi.busy ? 'phone link off/on' : 'speak now' };
      out.lbl_ov3 = { visible: true, value: ct[0] };
      out.lbl_ov4 = { visible: true, value: ct[1] };
      out.lbl_ov5 = pi.busy ? hide() : { visible: true, value: 'tap here to close' };
      out.btn_ov = { visible: true };
    } else {
      for (i = 0; i < OV_IDS.length; i++) { out[OV_IDS[i]] = hide(); }
    }
    return { bag: out, lineMsg: lineMsg, offset: off };
  }

  function lineIndex(e) {
    var id = null, m;
    try { id = e.target.id; } catch (x) { id = null; }
    if (typeof id !== 'string') { return -1; }
    m = /^tap_([0-9]+)$/.exec(id);
    return m ? parseInt(m[1], 10) : -1;
  }

  function isTap(e) {
    try { if (e && e.type !== undefined && e.type !== 'tap') { return false; } } catch (x) {}
    return true;
  }

  // same back pattern as pages/days (Calculator tip.js func@0x340/0x368 [C]); `leaving` stops a double pop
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
    offset: 0,
    lineMsg: [],
    link: null,
    cyc: null,
    loaded: false,
    leaving: false,
    ticker: null,
    ticks: 0,
    watches: null,
    linkWatch: null,
    notifH: null,
    notifCheck: null,
    notifResult: '',
    lastView: null,
    lastNav: null,
    navT: 0,
    askT: 0,
    guardResult: '',
    view: view,
    dbgText: dbgText,
    linkText: linkText,
    phaseInfo: phaseInfo,
    rowsOf: rowsOf,
    onLoad: function (o) {
      this.leaving = false;
      this.offset = 0;
      try { if (touch) { touch.PageTouchInit(this); } } catch (e) {}
      this.watchStore();
      this.pollLink();
      this.loaded = true;
      this.refresh();
    },
    onShow: function () {
      var that = this;
      this.leaving = false;
      this.refresh();
      this.stopTicker();
      try { this.ticker = setInterval(function () { that.tick(); }, TICK_MS); } catch (e) { this.ticker = null; }
      this.watchLink();
      this.stopNotifCheck();
      try {
        this.notifCheck = setTimeout(function () {
          that.notifCheck = null;
          if (!that.serviceListening()) { that.listenNotif(); }
        }, NOTIF_CHECK_MS);
      } catch (e2) { this.notifCheck = null; }
    },
    onResume: function () { this.refresh(); },
    onHide: function () {
      this.stopTicker(); this.stopNotifCheck(); this.unlistenNotif(); this.unwatchLink(); this.radioGuard('hide');
    },
    onExit: function () {
      this.stopTicker();
      this.stopNotifCheck();
      this.unlistenNotif();
      this.unwatchLink();
      this.unwatchStore();
      this.loaded = false;
      this.radioGuard('exit');
      try { if (touch) { touch.PageTouchUninit(this); } } catch (e) {}
    },
    // leaving the page: switch the Classic radio back on if it reads off (an ASK cycle cut short, a lost timer)
    radioGuard: function (why) {
      var r = '';
      try { if (BT && typeof BT.ensureOn === 'function') { r = BT.ensureOn(why); } } catch (e) { r = 'failed'; }
      this.guardResult = r;
      return r;
    },
    tick: function () {
      this.ticks++;
      if (this.ticks % LINK_EVERY === 0) { this.pollLink(); }
      this.refresh();
    },
    stopTicker: function () {
      if (this.ticker !== null && this.ticker !== undefined) {
        try { clearInterval(this.ticker); } catch (e) {}
      }
      this.ticker = null;
    },
    // systemStorage.onChange({key, callback}) per key; a new message jumps back to the newest lines; a new raw
    // notification redraws the debug footer
    watchStore: function () {
      var that = this, ws = [], w1, w2, w3;
      if (this.watches || !C) { return; }
      w1 = { key: C.KEY, callback: function (e) { try { that.offset = 0; that.refresh(); } catch (x) {} } };
      w2 = { key: C.STATE_KEY, callback: function (e) { try { that.refresh(); } catch (x) {} } };
      w3 = { key: RAW_KEY, callback: function (e) { try { that.refresh(); } catch (x) {} } };
      try {
        if (typeof systemStorage.onChange === 'function') {
          systemStorage.onChange(w1); ws.push(w1);
          systemStorage.onChange(w2); ws.push(w2);
          systemStorage.onChange(w3); ws.push(w3);
        }
      } catch (e2) {}
      this.watches = ws.length ? ws : null;
    },
    unwatchStore: function () {
      var i;
      if (!this.watches) { return; }
      for (i = 0; i < this.watches.length; i++) {
        try { systemStorage.offChange(this.watches[i]); } catch (e) {}
      }
      this.watches = null;
    },
    // live link state: bt.onStatusChange through btlink.watch, only while shown
    watchLink: function () {
      var that = this;
      if (this.linkWatch || !BT || typeof BT.watch !== 'function') { return; }
      try {
        this.linkWatch = BT.watch(function (s) {
          that.link = s;
          if (that.loaded) { try { that.refresh(); } catch (x) {} }
        });
      } catch (e) { this.linkWatch = null; }
    },
    unwatchLink: function () {
      if (!this.linkWatch) { return; }
      try { if (BT) { BT.unwatch(this.linkWatch); } } catch (e) {}
      this.linkWatch = null;
    },
    pollLink: function () {
      var that = this;
      if (!BT || typeof BT.getState !== 'function') { this.link = { ok: false, error: 'no btlink' }; return; }
      try {
        BT.getState(function (r) {
          that.link = r;
          if (that.loaded) { try { that.refresh(); } catch (x) {} }
        });
      } catch (e) { this.link = { ok: false, error: 'threw' }; }
    },
    refresh: function () {
      var msgs = [], st = { phase: 'idle', t: 0, busy: 0 }, r, bag, id, one;
      try {
        if (C) { msgs = C.load(); st = C.getState(); }
        r = view(msgs, st, this.offset, this.link, this.cyc, nowSecs(), lastRaw());
      } catch (e) {
        try { console.log('claude.usage: chat view failed ' + e); } catch (e1) {}
        return;
      }
      this.offset = r.offset;
      this.lineMsg = r.lineMsg;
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
    // bindtap of btn_ask.  Returns what it did (for tests): 'ignored' / 'busy' / 'unavailable' / 'cycling'.
    onAskTap: function (e) {
      var that = this, t = 0, st = null, s = null;
      if (!isTap(e)) { return 'ignored'; }
      try { t = new Date().getTime(); } catch (xt) { t = 0; }
      if (this.askT && t && t - this.askT >= 0 && t - this.askT < NAV_GAP_MS) { return 'ignored'; }
      this.askT = t;
      try { st = C ? C.getState() : null; } catch (x0) { st = null; }
      if ((st && phaseInfo(st, nowSecs()).busy) || (BT && typeof BT.busy === 'function' && BT.busy())) { return 'busy'; }
      // no Bluetooth API, or getState reports an error -> say so and touch nothing
      try { if (BT && typeof BT.getState === 'function') { s = BT.getState(); } } catch (x1) { s = null; }
      if (!BT || typeof BT.cycle !== 'function' || !s || !s.ok) {
        this.link = { ok: false, error: 'BT API unavailable' };
        this.refresh();
        return 'unavailable';
      }
      this.link = s;
      this.cyc = null;
      this.offset = 0;
      try { if (C) { C.setState('listening', nowSecs(), 1); } } catch (x2) {}
      this.refresh();
      try {
        BT.cycle(function (r) {
          that.cyc = (r && typeof r === 'object') ? r : { ok: false, err: 'no result' };
          // the 20 s listening window starts when the link is back (unless a message already moved the phase on)
          try { if (C && C.getState().phase === 'listening') { C.setState('listening', nowSecs(), 0); } } catch (x3) {}
          that.pollLink();
          try { that.refresh(); } catch (x4) {}
        });
      } catch (x5) {
        this.cyc = { ok: false, err: 'cycle threw' };
        try { if (C) { C.setState('listening', nowSecs(), 0); } } catch (x6) {}
        this.refresh();
      }
      return 'cycling';
    },
    // closes the overlay once the cycle has ended (ignored while it runs)
    onOverlayTap: function (e) {
      var st = null;
      if (!isTap(e)) { return; }
      try { st = C ? C.getState() : null; } catch (x0) { st = null; }
      if (st && phaseInfo(st, nowSecs()).busy) { return; }
      try { if (C) { C.setState('idle'); } } catch (x) {}
      this.refresh();
    },
    scrollBy: function (n) {
      this.offset = (isInt(this.offset) ? this.offset : 0) + n;
      if (this.offset < 0) { this.offset = 0; }
      this.refresh();                     // view() clamps the upper end
    },
    onUpTap: function (e) { if (isTap(e)) { this.scrollBy(STEP); } },
    onDnTap: function (e) { if (isTap(e)) { this.scrollBy(-STEP); } },
    onLineTap: function (e) {
      var i = lineIndex(e), idx, inst = null, t = 0;
      if (!isTap(e) || i < 0 || i >= this.lineMsg.length) { return; }
      idx = this.lineMsg[i];
      if (!isInt(idx) || idx < 0) { return; }
      try { t = new Date().getTime(); } catch (xt) { t = 0; }
      if (this.navT && t && t - this.navT >= 0 && t - this.navT < NAV_GAP_MS) { return; }
      this.navT = t;
      try { inst = app.getInstance(); if (inst && typeof inst === 'object') { inst.selMsg = idx; } } catch (x1) {}
      this.lastNav = idx;
      try { if (transitions) { transitions.appOrPageEnterAnim(true); } } catch (x2) {}
      try { pm.navigateTo({ url: DETAIL_URL, value: { index: idx } }); } catch (x3) {
        try { console.log('claude.usage: navigateTo failed ' + x3); } catch (x4) {}
      }
    },
    onBackTap: function (e) { if (isTap(e)) { goBack(this); } },
    // PageTouchEvent(page, e, onLongPress, onSwipeLeft, onSwipeRight, onSwipeDown, onSwipeUp) (SDK touch.js func@0x120);
    // swipe down = older lines (content follows the finger), swipe up = newer [?] direction naming
    onPageTouch: function (e) {
      var that = this;
      try {
        touch.PageTouchEvent(this, e, 0, 0, function () { goBack(that); },
          function () { that.scrollBy(STEP); }, function () { that.scrollBy(-STEP); });
      } catch (err) {}
    },
    // --- fallback notification listener (same rule as pages/main): only when the service's heartbeat lacks n:1
    serviceListening: function () {
      var raw, hb, since = 0, inst = null;
      try { inst = app.getInstance(); if (inst && typeof inst.launchT === 'number') { since = inst.launchT; } } catch (e) {}
      try { raw = systemStorage.getItem(HEARTBEAT_KEY); } catch (e1) { return false; }
      if (typeof raw !== 'string' || raw === '' || raw === 'undefined') { return false; }
      try { hb = JSON.parse(raw); } catch (e2) { return false; }
      return !!hb && typeof hb === 'object' && hb.n === 1 && typeof hb.t === 'number' && hb.t >= since - 5;
    },
    listenNotif: function () {
      var that = this, S = null;
      if (this.notifH || !C) { return; }
      try { S = require('modules/usageStore'); } catch (e) { S = null; }
      if (!S || typeof S.listenNotifications !== 'function') { return; }
      try {
        this.notifH = S.listenNotifications(function (ev) {
          that.notifResult = C.handleAny(ev, S, {});
          if (!that.watches) { try { that.offset = 0; that.refresh(); } catch (x) {} }   // onChange redraws otherwise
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
    }
  });
})();
