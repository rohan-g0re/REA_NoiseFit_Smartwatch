// com.claude.usage modules/usageStore.js -- validation, persistence and reply for PC usage pushes (intent 30001,
// stored with src:'push') and the parser for phone notifications starting with "Claude" (src:'notif'), shared by
// app.js (foreground fallback), pages/main/main.js (notification fallback) and service/usageService.js.
// ES5.1 only (JerryScript snapshot v17): var/function, no let/const/arrow/class/template strings.
//
// Loaded with require('modules/usageStore'): app-root relative, the way Calculator's pages/mainWindow/mainWindow.js
// requires 'modules/calcOperation' [C].  Same script shape as the shipped modules and services (calcOperation.js,
// timerService.js): an IIFE that assigns module.exports and also returns it (snapshot func@0x30 ends with
// PUSH_PROP_LITERAL_LITERAL module.exports; RETURN) [C], so it works whether the loader reads module.exports or
// the script's completion value.
//
// Wire text from the PC: {"intent": 30001, "data": {...payload v1...}, "taskId": N} (one string, see app.js).
// Persisted record (systemStorage key KEY): JSON.stringify({rx: <watch secs>, p: <payload verbatim>}).
// Reply when taskId != -1: MC.sendMsg({packageName:'local.control', sender: APP_ID,
//   message: {intent: 30001, data: {ok:1, v:1, ts, rx, shown, page}, taskId: N}})   (docs/sdk-modules.md 2.4)
// or {ok:0, v:1, err, rx[, ts]} for a rejected 30001 message.
// Phone partial updates (iOS Shortcut "Claude Usage (phone)", docs/ios-usage-shortcut.md 4): a notification whose text
// matches RE_COMPACT ("Today -- | 7d 89% | 5h -- | resets Sun 16:59") updates only week.pct / week.psrc /
// week.resets_txt / week.resets / sess.pct of the stored payload (src:'notif-compact', p.tts = ts of the token data
// kept, partial:1 when there was no stored payload and the token fields are placeholders).
// Raw notification log: every event a listener registered here receives is first appended to systemStorage
// 'claude.notif.raw' (JSON array, newest last, at most RAW_MAX of {sender, title, text (first 120 chars),
// arrived_time}) -- diagnosis of what ANCS/NoiseFit actually delivers (shown on pages/chat).
(function () {
  var APP_ID = 'com.claude.usage';
  var KEY = 'claude.usage.last';
  var INTENT_USAGE_UPDATE = 30001;

  function isInt(x) {
    return typeof x === 'number' && isFinite(x) && Math.floor(x) === x;
  }

  function nowSecs() {
    try { return Math.floor(new Date().getTime() / 1000); } catch (e) { return 0; }
  }

  function log(s) {
    try { console.log('claude.usage: ' + s); } catch (e) {}
  }

  // docs/claude-app-design.md 2 "Reject": v, ts, today.tok, week.tok must be ints and data an object.
  function validPayload(p) {
    if (!p || typeof p !== 'object' || p instanceof Array) { return false; }
    if (!isInt(p.v) || !isInt(p.ts)) { return false; }
    if (!p.today || typeof p.today !== 'object' || !isInt(p.today.tok)) { return false; }
    if (!p.week || typeof p.week !== 'object' || !isInt(p.week.tok)) { return false; }
    return true;
  }

  // ts of the token data in a stored payload: a phone partial update keeps the previous payload's tokens (tts)
  function dataTs(p) {
    if (p && p.src === 'notif-compact') { return isInt(p.tts) ? p.tts : 0; }
    return p ? p.ts : 0;
  }

  // Parsed stored record {rx, p} or null.  A missing key reads as undefined or the string "undefined" [?].
  function loadStored() {
    var raw, obj;
    try { raw = systemStorage.getItem(KEY); } catch (e) { return null; }
    if (raw === undefined || raw === null || raw === '' || raw === 'undefined') { return null; }
    try { obj = typeof raw === 'string' ? JSON.parse(raw) : raw; } catch (e2) { return null; }
    if (!obj || typeof obj !== 'object' || !validPayload(obj.p)) { return null; }
    return obj;
  }

  // Fire-and-forget reply to the phone/PC; never throws.  holder (may be null) gets .lastReply = 205/204/'fail'.
  function sendReply(holder, taskId, data) {
    var MC = null;
    try { MC = require('mobileConnection'); } catch (e) { MC = null; }
    if (!MC || typeof MC.sendMsg !== 'function') { return; }
    try {
      MC.sendMsg({
        packageName: 'local.control',          // [C] launcher reply target (docs/sdk-modules.md 2.4)
        sender: APP_ID,                        // [I] optional "from"; startLocation passes its own app id the same way
        message: { intent: INTENT_USAGE_UPDATE, data: data, taskId: taskId },
        success: function (code) { try { if (holder) { holder.lastReply = code; } } catch (e1) {} },   // 205 / 204
        fail: function (err) {
          try { if (holder) { holder.lastReply = 'fail'; } } catch (e2) {}
          try { log('reply fail ' + JSON.stringify(err)); } catch (e3) {}
        },
        complete: function () {}
      });
    } catch (e4) {
      log('sendMsg threw ' + e4);
    }
  }

  // Handle one message text.  Returns 'ok' or a short reason string; never throws.
  // ctx (optional): {holder: object for lastReply, after: function () -> {shown, page}} -- `after` runs once the
  // payload is persisted (app.js redraws the visible page there); without it the reply has shown:null, page:null.
  function handleMessage(text, ctx) {
    var msg, p, old, rx = nowSecs(), tid = -1, res, r = null, data, holder = null;
    try { if (ctx && typeof ctx === 'object') { holder = ctx.holder || null; } } catch (e0) { holder = null; }
    try { msg = typeof text === 'string' ? JSON.parse(text) : text; } catch (e) { return 'bad json'; }
    if (!msg || typeof msg !== 'object') { return 'not an object'; }
    if (Number(msg.intent) !== INTENT_USAGE_UPDATE) { return 'other intent'; }
    if (typeof msg.taskId === 'number' || typeof msg.taskId === 'string') {
      try { tid = Number(msg.taskId); } catch (e6) { tid = -1; }
    }
    if (!isInt(tid)) { tid = -1; }               // absent / null / garbage taskId = fire-and-forget
    p = msg.data;
    res = 'ok';
    if (typeof p === 'string') {               // tolerate a double-encoded data field
      try { p = JSON.parse(p); } catch (e4) { res = 'bad data'; }
    }
    if (res === 'ok' && !validPayload(p)) { res = 'invalid payload'; }
    if (res === 'ok') {
      old = loadStored();
      // out-of-order: keep the newer state.  A phone partial update ('notif-compact') is compared by the ts of the
      // token data it kept (p.tts; 0 = none), so its watch-clock ts never blocks the next PC push.
      if (old && p.ts < dataTs(old.p)) { res = 'older ts'; }
    }
    if (res === 'ok') {
      if (p.src === undefined) { p.src = 'push'; }   // data source tag; notifications get 'notif'
      try {
        systemStorage.setItem(KEY, JSON.stringify({ rx: rx, p: p }));
      } catch (e5) {
        res = 'store failed';
      }
    }
    if (res === 'ok') {
      try { if (ctx && typeof ctx.after === 'function') { r = ctx.after(); } } catch (e7) { r = null; }
      if (!r || typeof r !== 'object') { r = { shown: null, page: null }; }
      if (tid !== -1) {
        sendReply(holder, tid, { ok: 1, v: 1, ts: p.ts, rx: rx,
          shown: r.shown === undefined ? null : r.shown, page: r.page === undefined ? null : r.page });
      }
    } else if (tid !== -1) {
      data = { ok: 0, v: 1, err: res, rx: rx };
      if (p && typeof p === 'object' && isInt(p.ts)) { data.ts = p.ts; }
      sendReply(holder, tid, data);
    }
    return res;
  }

  // ---------------------------------------------------------------- second source: phone notifications (ANCS)
  // require('system.notification').onNotification({callback}) hands the callback one event object
  // {id, sender, title, text_content, arrived_time (secs), msg_type, ...} (docs/ancs-notifications.md 1b) [C launcher].
  // A notification is ours when title or text_content starts with "Claude" (case-insensitive).  Its text is the gist
  // text of scripts/publish_usage.py build() (lines joined by "\n"; claude_usage.human() numbers: 199M, 1.3B, 847k):
  //   Today 199M tok / 1 sess
  //   7d 1.3B tok / 6 sess
  //   Out 847k today
  //   Active: yes
  //   Days 0 0 500M 558M 14M 38M 199M     (optional: 7 day totals oldest -> today -> week.days)
  // The 7d line may end in " / 42%" (optional: % of the weekly limit used -> week.pct, clamped to 0..100).
  // Searched in title + "\n" + text_content, so the lines may also arrive joined by spaces or with a "Claude" prefix.
  // Required: the Today and 7d token counts (payload v1 needs today.tok and week.tok); the rest is optional.
  var RE_CLAUDE = /^\s*claude/i;
  var RE_TODAY = /\btoday[\s:=-]*([0-9]+(?:\.[0-9]+)?)\s*([kmb])?\s*tok[a-z]*(?:[\s,\/|;-]*([0-9]+)\s*sess)?/i;
  var RE_WEEK = /(?:\b7\s*d(?:ays?)?|\bweek)[\s:=-]*([0-9]+(?:\.[0-9]+)?)\s*([kmb])?\s*tok[a-z]*(?:[\s,\/|;-]*([0-9]+)\s*sess[a-z]*)?(?:[\s,\/|;-]*([0-9]+(?:\.[0-9]+)?)\s*%)?/i;
  // "Days" + exactly 7 numbers (k/M/B suffix optional) separated by spaces/commas: day totals oldest -> today
  var RE_DAYS = /\bdays[\s:=-]*([0-9]+(?:\.[0-9]+)?)\s*([kmb])?[\s,]+([0-9]+(?:\.[0-9]+)?)\s*([kmb])?[\s,]+([0-9]+(?:\.[0-9]+)?)\s*([kmb])?[\s,]+([0-9]+(?:\.[0-9]+)?)\s*([kmb])?[\s,]+([0-9]+(?:\.[0-9]+)?)\s*([kmb])?[\s,]+([0-9]+(?:\.[0-9]+)?)\s*([kmb])?[\s,]+([0-9]+(?:\.[0-9]+)?)\s*([kmb])?(?![0-9.])/i;
  var RE_OUT = /\bout(?:put)?[\s:=-]*([0-9]+(?:\.[0-9]+)?)\s*([kmb])?/i;
  var RE_ACTIVE = /\bactive[\s:=-]*(yes|no|true|false|on|off|1|0)\b/i;
  var NOTIF_OFF_KEY = 'claude.usage.notif';     // set to "0" to keep the listener off (launcher-safety switch)
  // Phone partial update (docs/ios-usage-shortcut.md 4), whitespace-tolerant; the "| 5h .." segment may be absent.
  // Groups: 1 = week '89%' | '--', 2 = 5h '12%' | '--' | undefined, 3 = resets 'Sun 16:59' | '16:59' | '--'.
  var RE_COMPACT = /\bToday\s+--\s*\|\s*7d\s+(\d{1,3}%|--)(?:\s*\|\s*5h\s+(\d{1,3}%|--))?\s*\|\s*resets\s+((?:[A-Z][a-z]{2}\s+)?\d{1,2}:\d{2}|--)(?![0-9])/;
  var WDAYS = ['Sun', 'Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat'];
  var RAW_KEY = 'claude.notif.raw';
  var RAW_MAX = 3;
  var RAW_TEXT = 120;
  // ANCS/NoiseFit may deliver a Shortcuts "Show Notification" with the app name as title and our title as the first
  // text line [?]: such generic titles/senders let the first text line act as the title.
  var GENERIC_TITLES = ['', 'shortcuts', 'show notification', 'com.apple.shortcuts'];
  var SHORTCUT_SENDERS = ['shortcuts', 'com.apple.shortcuts', 'show notification'];

  function str(x) {
    if (x === undefined || x === null) { return ''; }
    try { return String(x); } catch (e) { return ''; }
  }

  // "1.3" + "B" -> 1300000000; "847" + "k" -> 847000; "512" + undefined -> 512.  NaN -> null.
  function expand(num, suf) {
    var v = parseFloat(num), s = str(suf).toLowerCase(), m = 1;
    if (!isFinite(v)) { return null; }
    if (s === 'k') { m = 1e3; } else if (s === 'm') { m = 1e6; } else if (s === 'b') { m = 1e9; }
    return Math.round(v * m);
  }

  // number (or numeric string) -> int 0..100, rounded and clamped; null for anything else (unknown)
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

  function notifEvent(ev) {
    if (typeof ev === 'string') { try { ev = JSON.parse(ev); } catch (e) { return null; } }
    if (!ev || typeof ev !== 'object') { return null; }
    return ev;
  }

  function norm(s) {
    return str(s).replace(/^\s+|\s+$/g, '').replace(/\s+/g, ' ').toLowerCase();
  }

  // true when the event comes from Shortcuts or carries a generic title (app name instead of our title)
  function isGeneric(ev) {
    ev = notifEvent(ev);
    if (!ev) { return false; }
    return GENERIC_TITLES.indexOf(norm(ev.title)) >= 0 || SHORTCUT_SENDERS.indexOf(norm(ev.sender)) >= 0;
  }

  // text lines of the event (leading blank lines dropped); for a generic event a leading line that repeats the
  // generic title / app name ('Show Notification', 'Shortcuts') is dropped too
  function textLines(ev) {
    var lines;
    ev = notifEvent(ev);
    if (!ev) { return []; }
    lines = str(ev.text_content).replace(/\r\n|\r/g, '\n').split('\n');
    while (lines.length && lines[0].replace(/^\s+|\s+$/g, '') === '') { lines.shift(); }
    if (lines.length > 1 && isGeneric(ev) && norm(lines[0]) !== '' && GENERIC_TITLES.indexOf(norm(lines[0])) >= 0) {
      lines.shift();
    }
    return lines;
  }

  function isClaudeNotif(ev) {
    var lines;
    ev = notifEvent(ev);
    if (!ev) { return false; }
    if (RE_CLAUDE.test(str(ev.title)) || RE_CLAUDE.test(str(ev.text_content))) { return true; }
    if (!isGeneric(ev)) { return false; }
    lines = textLines(ev);
    return lines.length > 0 && RE_CLAUDE.test(lines[0]);
  }

  // a title that names a chat message ('You' / exactly 'Claude'): never parsed as a compact usage update
  function isChatTitle(ev) {
    var t = norm(ev.title);
    return t === 'you' || t === 'claude';
  }

  function localDay(secs) {
    var d = new Date(secs * 1000);
    return d.getFullYear() * 10000 + (d.getMonth() + 1) * 100 + d.getDate();
  }

  // Event -> payload v1 {v, ts, day, act, today:{tok[, sess][, out]}, week:{tok[, sess][, pct][, days]}, s,
  // src:'notif'} or null.  week.day0 is not set (the pages derive it as day - 6); no Days line -> no week.days.
  function parseNotification(ev, nowS) {
    var title, body, text, m, p, lines, i, ts, at, v;
    ev = notifEvent(ev);
    if (!ev || !isClaudeNotif(ev)) { return null; }
    title = str(ev.title);
    body = str(ev.text_content);
    text = title + '\n' + body;
    m = RE_TODAY.exec(text);
    if (!m) { return null; }
    p = { v: 1, ts: 0, day: 0, act: 0, today: { tok: expand(m[1], m[2]) }, week: { tok: null }, src: 'notif' };
    if (m[3] !== undefined && m[3] !== '') { p.today.sess = parseInt(m[3], 10); }
    m = RE_WEEK.exec(text);
    if (!m) { return null; }
    p.week.tok = expand(m[1], m[2]);
    if (m[3] !== undefined && m[3] !== '') { p.week.sess = parseInt(m[3], 10); }
    if (m[4] !== undefined && m[4] !== '') { v = clampPct(m[4]); if (v !== null) { p.week.pct = v; } }
    m = RE_DAYS.exec(text);
    if (m) {
      p.week.days = [];
      for (i = 0; i < 7; i++) { p.week.days.push(expand(m[1 + 2 * i], m[2 + 2 * i])); }
      for (i = 0; i < 7; i++) { if (!isInt(p.week.days[i])) { delete p.week.days; break; } }
    }
    m = RE_OUT.exec(text);
    if (m) { v = expand(m[1], m[2]); if (isInt(v)) { p.today.out = v; } }
    m = RE_ACTIVE.exec(text);
    if (m) { v = m[1].toLowerCase(); p.act = (v === 'yes' || v === 'true' || v === 'on' || v === '1') ? 1 : 0; }
    at = Number(ev.arrived_time);
    ts = (isFinite(at) && at > 1000000000) ? Math.floor(at) : (isInt(nowS) ? nowS : nowSecs());
    p.ts = ts;
    try { p.day = localDay(ts); } catch (e) { delete p.day; }
    if (!isInt(p.day)) { delete p.day; }
    lines = (body !== '' ? body : title).split(/\r\n|\r|\n/);
    p.s = '';
    for (i = 0; i < lines.length; i++) {
      if (lines[i].replace(/^\s+|\s+$/g, '') !== '') { p.s = lines[i]; break; }
    }
    if (!validPayload(p)) { return null; }
    return p;
  }

  function pctOrNull(g) {
    if (g === undefined || g === null || g === '' || g === '--') { return null; }
    return clampPct(String(g).replace('%', ''));
  }

  // 'Sun 16:59' / '16:59' -> unix secs of the next occurrence (watch local time) at or after nowS - 60, or null
  function nextResets(txt, nowS) {
    var m = /^(?:([A-Z][a-z]{2})\s+)?(\d{1,2}):(\d{2})$/.exec(str(txt)), d, wd = -1, hh, mm, t, i, base;
    if (!m || !isInt(nowS) || nowS <= 0) { return null; }
    hh = parseInt(m[2], 10); mm = parseInt(m[3], 10);
    if (hh > 23 || mm > 59) { return null; }
    if (m[1] !== undefined && m[1] !== '') { wd = WDAYS.indexOf(m[1]); if (wd < 0) { return null; } }
    base = new Date(nowS * 1000);
    if (!isFinite(base.getTime())) { return null; }
    for (i = 0; i < 9; i++) {
      d = new Date(nowS * 1000);                 // one-argument Date + setters only
      d.setDate(d.getDate() + i);
      d.setHours(hh, mm, 0, 0);
      t = Math.floor(d.getTime() / 1000);
      if (!isFinite(t)) { return null; }
      if ((wd < 0 || d.getDay() === wd) && t >= nowS - 60) { return t; }
    }
    return null;
  }

  // Compact phone line -> {wk: pct|null, s5: pct|null|undefined (segment absent), rt: 'Sun 16:59'|null, ts, s}
  // or null when the text does not match RE_COMPACT (or the title is a chat title).
  function parseCompact(ev, nowS) {
    var m, at, text, lines, i, r;
    ev = notifEvent(ev);
    if (!ev || isChatTitle(ev)) { return null; }
    text = str(ev.title) + '\n' + str(ev.text_content);
    m = RE_COMPACT.exec(text);
    if (!m) { return null; }
    at = Number(ev.arrived_time);
    r = { wk: pctOrNull(m[1]), s5: (m[2] === undefined || m[2] === '') ? undefined : pctOrNull(m[2]),
          rt: m[3] === '--' ? null : m[3].replace(/\s+/g, ' '),
          ts: (isFinite(at) && at > 1000000000) ? Math.floor(at) : (isInt(nowS) ? nowS : nowSecs()), s: '' };
    lines = textLines(ev);
    for (i = 0; i < lines.length; i++) {
      if (lines[i].replace(/^\s+|\s+$/g, '') !== '') { r.s = lines[i].replace(/^\s+|\s+$/g, ''); break; }
    }
    return r;
  }

  // Previous payload (or a minimal one) + compact values -> merged payload.  today.*, week.tok/sess/days/day0, month,
  // day, act, model are kept as they were (day is NOT advanced: the page's new-day rule still sees the token date);
  // tts = ts of that token data.  No previous payload -> today.tok/week.tok 0 placeholders with partial:1 (pages
  // show '--' for them).
  function mergeCompact(oldP, c) {
    var p = null;
    if (oldP && validPayload(oldP)) {
      try { p = JSON.parse(JSON.stringify(oldP)); } catch (e) { p = null; }
    }
    if (p) {
      if (p.src !== 'notif-compact') { p.tts = p.ts; }
    } else {
      p = { v: 1, ts: 0, act: 0, today: { tok: 0 }, week: { tok: 0 }, partial: 1 };
    }
    p.week.pct = c.wk;
    if (c.wk === null) { delete p.week.psrc; } else { p.week.psrc = 'api'; }
    p.week.resets_txt = c.rt;
    p.week.resets = c.rt === null ? null : nextResets(c.rt, c.ts);
    if (!p.sess || typeof p.sess !== 'object' || p.sess instanceof Array) { p.sess = {}; }
    p.sess.pct = c.s5 === undefined ? null : c.s5;
    p.ts = c.ts;
    p.src = 'notif-compact';
    p.s = c.s;
    return p;
  }

  // compact path of handleNotification: 'ok' / 'not newer' / 'store failed'
  function handleCompact(c, rx, ctx) {
    var old = loadStored(), p;
    if (old && c.ts <= old.p.ts) { return 'not newer'; }
    p = mergeCompact(old ? old.p : null, c);
    if (!validPayload(p)) { return 'unparsed'; }
    try { systemStorage.setItem(KEY, JSON.stringify({ rx: rx, p: p })); } catch (e) { return 'store failed'; }
    try { if (ctx && typeof ctx.after === 'function') { ctx.after(); } } catch (e2) {}
    return 'ok';
  }

  // Handle one notification event.  Returns 'ok' or a reason ('not claude', 'unparsed', 'not newer', 'store failed').
  // Persists {rx, p} only when p.ts is strictly newer than the stored payload's ts.  ctx.after() as in handleMessage.
  // The full gist text first; otherwise the compact phone line (partial update, mergeCompact).
  function handleNotification(ev, ctx) {
    var p, old, c, rx = nowSecs();
    try {
      c = parseCompact(ev, rx);
      if (!c && !isClaudeNotif(ev)) { return 'not claude'; }
      p = parseNotification(ev, rx);
      if (!p && c) { return handleCompact(c, rx, ctx); }
      if (!p) { return 'unparsed'; }
      old = loadStored();
      if (old && p.ts <= old.p.ts) { return 'not newer'; }
      try { systemStorage.setItem(KEY, JSON.stringify({ rx: rx, p: p })); } catch (e) { return 'store failed'; }
      try { if (ctx && typeof ctx.after === 'function') { ctx.after(); } } catch (e2) {}
      return 'ok';
    } catch (e3) {
      return 'error';
    }
  }

  function cut(x, n) {
    var s = str(x);
    return s.length > n ? s.slice(0, n) : s;
  }

  // stored raw ring (array, newest last), [] when missing/garbage
  function loadRaw() {
    var raw, arr;
    try { raw = systemStorage.getItem(RAW_KEY); } catch (e) { return []; }
    if (typeof raw !== 'string' || raw === '' || raw === 'undefined') { return []; }
    try { arr = JSON.parse(raw); } catch (e2) { return []; }
    return arr instanceof Array ? arr : [];
  }

  // append one raw event {sender, title, text (first RAW_TEXT chars), arrived_time}, before any matching; never throws
  function recordRaw(ev) {
    var e, arr, at;
    try {
      e = notifEvent(ev);
      if (!e) { e = { text_content: str(ev) }; }
      at = Number(e.arrived_time);
      arr = loadRaw();
      arr.push({ sender: cut(e.sender, 40), title: cut(e.title, 60), text: cut(e.text_content, RAW_TEXT),
                 arrived_time: (e.arrived_time !== undefined && e.arrived_time !== null && isFinite(at)) ? at : null });
      while (arr.length > RAW_MAX) { arr.shift(); }
      systemStorage.setItem(RAW_KEY, JSON.stringify(arr));
    } catch (x) {}
  }

  // false when the owner set systemStorage 'claude.usage.notif' = "0" (or 0)
  function notifAllowed() {
    var v;
    try { v = systemStorage.getItem(NOTIF_OFF_KEY); } catch (e) { return true; }
    return !(v === '0' || v === 0);
  }

  // Guarded onNotification registration.  Returns the handler object (keep it for offNotification) or null.
  function listenNotifications(fn) {
    var N = null, h;
    if (!notifAllowed()) { return null; }
    try { N = require('system.notification'); } catch (e) { N = null; }
    if (!N || typeof N.onNotification !== 'function') { return null; }
    h = { callback: function (ev) { recordRaw(ev); try { fn(ev); } catch (e2) {} } };
    try { N.onNotification(h); } catch (e3) { log('onNotification threw ' + e3); return null; }
    return h;
  }

  function unlistenNotifications(h) {
    var N = null;
    if (!h) { return; }
    try { N = require('system.notification'); N.offNotification(h); } catch (e) { log('offNotification threw ' + e); }
  }

  module.exports = {
    APP_ID: APP_ID,
    KEY: KEY,
    INTENT_USAGE_UPDATE: INTENT_USAGE_UPDATE,
    SERVICE_URI: 'app://' + APP_ID + '#service/usageService.js',   // launcher form app://<id>#service/<f>.js [C]
    HEARTBEAT_KEY: 'claude.usage.svc',
    isInt: isInt,
    nowSecs: nowSecs,
    validPayload: validPayload,
    loadStored: loadStored,
    sendReply: sendReply,
    handleMessage: handleMessage,
    NOTIF_OFF_KEY: NOTIF_OFF_KEY,
    expand: expand,
    clampPct: clampPct,
    isClaudeNotif: isClaudeNotif,
    isGeneric: isGeneric,
    textLines: textLines,
    RE_COMPACT: RE_COMPACT,
    RAW_KEY: RAW_KEY,
    parseCompact: parseCompact,
    mergeCompact: mergeCompact,
    nextResets: nextResets,
    dataTs: dataTs,
    loadRaw: loadRaw,
    recordRaw: recordRaw,
    parseNotification: parseNotification,
    handleNotification: handleNotification,
    notifAllowed: notifAllowed,
    listenNotifications: listenNotifications,
    unlistenNotifications: unlistenNotifications
  };
  return module.exports;
})();
