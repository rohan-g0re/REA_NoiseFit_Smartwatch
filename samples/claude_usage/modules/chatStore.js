// com.claude.usage modules/chatStore.js -- the "Claude Watch" chat thread kept from phone notifications.
// ES5.1 only (JerryScript snapshot v17): var/function, no let/const/arrow/class/template strings.
//
// Source: the owner's iPhone Shortcut "Claude Watch" (Dictate Text -> Ask Claude -> Show Notification title 'Claude',
// body = answer -> Speak Text; optionally first a notification titled 'You' with the dictated question).  NoiseFit
// mirrors both to the watch, where require('system.notification').onNotification hands us
// {id, sender, title, text_content, arrived_time (secs), ...} (docs/ancs-notifications.md 1b).
//
// Storage (systemStorage, global namespace -> 'claude.' prefix):
//   'claude.chat'        JSON array, oldest first, at most MAX_MSGS of {t: secs, who: 'you'|'claude', text}
//                        (text trimmed to MAX_TEXT chars; same who+text within DEDUPE_S seconds is dropped).
//   'claude.chat.state'  JSON {phase: 'idle'|'listening'|'waiting'|'answered', t: secs, busy: 0|1}
//                        listening = ASK tapped (busy 1 while the Bluetooth off/on cycle runs, then busy 0 and t
//                        reset when it ended); waiting = 'You' arrived; answered = 'Claude' arrived.
//
// Routing (handleAny, used by the service's and the pages' notification callbacks):
//   1. usageStore.handleNotification(ev, ctx) first, unchanged (the "Claude usage" numbers path).  Any result other
//      than 'unparsed' / 'not claude' means it was a usage notification (stored or not newer) -> returned as is.
//   2. otherwise by title (trimmed, case-insensitive): exactly 'you' -> who=you; exactly 'claude' -> who=claude;
//      'claude usage' -> not chat.  Generic events -- title empty / 'Shortcuts' / 'Show Notification' /
//      'com.apple.shortcuts', or sender 'Shortcuts' / 'com.apple.shortcuts' (ANCS may carry the app name as title and
//      our title as the first text line [?]) -- use the first text line (after a line repeating the app name) as the
//      title: 'Claude usage...' -> not chat (usage), 'You' / 'You: q' / 'You q' -> you, 'Claude' / 'Claude: a' -> claude,
//      with that marker removed from the text.  Other titles starting with 'claude' ('Claude Watch', ...) -> claude,
//      unless the first text line is exactly a marker line ('You', 'Claude', 'You:'), which then wins.
//   Returns the usage result, or 'chat you' / 'chat claude', 'dup', 'empty', 'store failed', 'not chat'.
(function () {
  var KEY = 'claude.chat';
  var STATE_KEY = 'claude.chat.state';
  var MAX_MSGS = 40;
  var MAX_TEXT = 600;
  var DEDUPE_S = 60;
  var PHASES = ['idle', 'listening', 'waiting', 'answered'];

  function nowSecs() {
    try { return Math.floor(new Date().getTime() / 1000); } catch (e) { return 0; }
  }

  function isInt(x) {
    return typeof x === 'number' && isFinite(x) && Math.floor(x) === x;
  }

  function str(x) {
    if (x === undefined || x === null) { return ''; }
    try { return String(x); } catch (e) { return ''; }
  }

  function trim(s) {
    return str(s).replace(/^\s+|\s+$/g, '');
  }

  function okMsg(m) {
    return !!m && typeof m === 'object' && isInt(m.t) && (m.who === 'you' || m.who === 'claude') &&
      typeof m.text === 'string';
  }

  // Stored thread (array, oldest first), [] when missing/garbage.  Invalid entries are skipped.
  function load() {
    var raw, arr, out = [], i;
    try { raw = systemStorage.getItem(KEY); } catch (e) { return out; }
    if (raw === undefined || raw === null || raw === '' || raw === 'undefined') { return out; }
    try { arr = typeof raw === 'string' ? JSON.parse(raw) : raw; } catch (e2) { return out; }
    if (!(arr instanceof Array)) { return out; }
    for (i = 0; i < arr.length; i++) { if (okMsg(arr[i])) { out.push(arr[i]); } }
    return out;
  }

  function save(arr) {
    try { systemStorage.setItem(KEY, JSON.stringify(arr)); } catch (e) { return false; }
    return true;
  }

  function cleanText(s) {
    s = trim(str(s).replace(/\r\n|\r/g, '\n'));
    if (s.length > MAX_TEXT) { s = s.slice(0, MAX_TEXT); }
    return s;
  }

  // Append one message.  Returns 'ok', 'dup', 'empty', 'bad who' or 'store failed'.
  function push(who, text, t) {
    var arr, i, m;
    if (who !== 'you' && who !== 'claude') { return 'bad who'; }
    text = cleanText(text);
    if (text === '') { return 'empty'; }
    if (!isInt(t) || t <= 0) { t = nowSecs(); }
    arr = load();
    for (i = 0; i < arr.length; i++) {
      m = arr[i];
      if (m.who === who && m.text === text && Math.abs(m.t - t) < DEDUPE_S) { return 'dup'; }
    }
    arr.push({ t: t, who: who, text: text });
    while (arr.length > MAX_MSGS) { arr.shift(); }
    return save(arr) ? 'ok' : 'store failed';
  }

  function getState() {
    var raw, s;
    try { raw = systemStorage.getItem(STATE_KEY); } catch (e) { raw = null; }
    try { s = typeof raw === 'string' ? JSON.parse(raw) : raw; } catch (e2) { s = null; }
    if (!s || typeof s !== 'object' || PHASES.indexOf(s.phase) < 0) { return { phase: 'idle', t: 0, busy: 0 }; }
    return { phase: s.phase, t: isInt(s.t) ? s.t : 0, busy: s.busy === 1 ? 1 : 0 };
  }

  function setState(phase, t, busy) {
    if (PHASES.indexOf(phase) < 0) { return false; }
    if (!isInt(t)) { t = nowSecs(); }
    try {
      systemStorage.setItem(STATE_KEY, JSON.stringify({ phase: phase, t: t, busy: busy ? 1 : 0 }));
    } catch (e) { return false; }
    return true;
  }

  function notifEvent(ev) {
    if (typeof ev === 'string') { try { ev = JSON.parse(ev); } catch (e) { return null; } }
    if (!ev || typeof ev !== 'object') { return null; }
    return ev;
  }

  var GENERIC_TITLES = ['', 'shortcuts', 'show notification', 'com.apple.shortcuts'];
  var SHORTCUT_SENDERS = ['shortcuts', 'com.apple.shortcuts', 'show notification'];

  function norm(s) {
    return trim(s).replace(/\s+/g, ' ').toLowerCase();
  }

  // first text line as a title marker -> {kind: 'usage'|'you'|'claude', rest} or null.  strict: the line must be only
  // the marker (optionally followed by ':'); loose: 'You: q', 'You - q', 'You q' also count.
  function marker(line, strict) {
    var m;
    if (/^\s*claude\s*usage\b/i.test(line)) { return { kind: 'usage', rest: '' }; }
    m = strict ? /^\s*(you|claude)\s*:?\s*$/i.exec(line) : /^\s*(you|claude)(?:\s*[:\-]\s*|\s+|$)/i.exec(line);
    if (!m) { return null; }
    return { kind: m[1].toLowerCase(), rest: line.slice(m[0].length) };
  }

  // Event -> {who, text} or null (title rules above; the usage check is handleAny's job).
  function classify(ev) {
    var title, body, lines, generic, mk, rest;
    ev = notifEvent(ev);
    if (!ev) { return null; }
    title = norm(ev.title);
    body = str(ev.text_content);
    if (title === 'you') { return { who: 'you', text: body }; }
    if (title === 'claude') { return { who: 'claude', text: body }; }
    if (title === 'claude usage') { return null; }
    generic = GENERIC_TITLES.indexOf(title) >= 0 || SHORTCUT_SENDERS.indexOf(norm(ev.sender)) >= 0;
    if (generic || /^claude/.test(title)) {
      lines = body.replace(/\r\n|\r/g, '\n').split('\n');
      while (lines.length && trim(lines[0]) === '') { lines.shift(); }
      if (lines.length > 1 && generic && GENERIC_TITLES.indexOf(norm(lines[0])) >= 0) { lines.shift(); }
      mk = lines.length ? marker(lines[0], !generic) : null;
      if (mk && mk.kind === 'usage') { return null; }
      if (mk) {
        rest = trim(mk.rest);
        lines.shift();
        if (rest !== '') { lines.unshift(rest); }
        return { who: mk.kind, text: lines.join('\n') };
      }
    }
    if (/^claude/.test(title)) { return { who: 'claude', text: body }; }
    return null;
  }

  // Store one chat notification (no usage check).  Returns 'chat you' / 'chat claude' / 'dup' / 'empty' /
  // 'store failed' / 'not chat'.  Phase -> waiting (you) / answered (claude) on a stored message.
  function handleChat(ev) {
    var c, r, at, t;
    try {
      ev = notifEvent(ev);
      c = classify(ev);
      if (!c) { return 'not chat'; }
      at = Number(ev.arrived_time);
      t = (isFinite(at) && at > 1000000000) ? Math.floor(at) : nowSecs();
      r = push(c.who, c.text, t);
      if (r !== 'ok') { return r; }
      setState(c.who === 'you' ? 'waiting' : 'answered', t);
      return 'chat ' + c.who;
    } catch (e) {
      return 'error';
    }
  }

  // Combined notification route: usage first (unchanged), then chat.  S = modules/usageStore (may be null).
  function handleAny(ev, S, ctx) {
    var r = 'unparsed';
    if (S && typeof S.handleNotification === 'function') {
      try { r = S.handleNotification(ev, ctx); } catch (e) { r = 'error'; }
      if (r !== 'unparsed' && r !== 'not claude') { return r; }
    }
    return handleChat(ev);
  }

  // ------------------------------------------------------------------ display helpers (pure, used by the pages)
  // defaultFont glyph coverage beyond ASCII is unverified -> typographic quotes/dashes/ellipsis become ASCII;
  // markdown bold/code markers and heading hashes from Claude's answer are dropped.
  function asciify(s) {
    return str(s)
      .replace(/[‘’‚′´]/g, "'")
      .replace(/[“”„″]/g, '"')
      .replace(/[–—―−]/g, '-')
      .replace(/…/g, '...')
      .replace(/[   ]/g, ' ')
      .replace(/[•·]/g, '*')
      .replace(/\*\*|__|`/g, '')
      .replace(/^#+\s+/gm, '');
  }

  // Word wrap to lines of at most `width` chars (labels are single-line [I]).  Words longer than width are cut.
  // Newlines start a new line; runs of blank lines collapse to one; no trailing blank line.
  function wrap(text, width) {
    var out = [], paras, i, j, words, line, w;
    if (!isInt(width) || width < 4) { width = 26; }
    paras = asciify(text).split('\n');
    for (i = 0; i < paras.length; i++) {
      words = paras[i].split(/\s+/);
      line = '';
      for (j = 0; j < words.length; j++) {
        w = words[j];
        if (w === '') { continue; }
        while (w.length > width) {
          if (line !== '') { out.push(line); line = ''; }
          out.push(w.slice(0, width));
          w = w.slice(width);
        }
        if (w === '') { continue; }
        if (line === '') {
          line = w;
        } else if (line.length + 1 + w.length <= width) {
          line = line + ' ' + w;
        } else {
          out.push(line);
          line = w;
        }
      }
      if (line !== '') { out.push(line); } else if (out.length && out[out.length - 1] !== '') { out.push(''); }
    }
    while (out.length && out[out.length - 1] === '') { out.pop(); }
    return out;
  }

  function dd(n) { return n < 10 ? '0' + n : String(n); }

  // secs -> 'HH:MM' in watch local time ('' for 0 / garbage)
  function hhmm(t) {
    var d;
    if (!isInt(t) || t <= 0) { return ''; }
    try { d = new Date(t * 1000); return dd(d.getHours()) + ':' + dd(d.getMinutes()); } catch (e) { return ''; }
  }

  // Thread -> flat display lines [{s, kind: 'tag'|'text', who, idx}], oldest first.  Each message = one tag line
  // ('YOU  09:41') + its wrapped text, at most perMsg text lines (the last one then reads '... tap for more').
  function flatten(msgs, width, perMsg) {
    var out = [], i, m, lines, j, n, tm;
    if (!(msgs instanceof Array)) { return out; }
    if (!isInt(perMsg) || perMsg < 1) { perMsg = 8; }
    for (i = 0; i < msgs.length; i++) {
      m = msgs[i];
      if (!okMsg(m)) { continue; }
      tm = hhmm(m.t);
      out.push({ s: (m.who === 'you' ? 'YOU' : 'CLAUDE') + (tm ? '  ' + tm : ''), kind: 'tag', who: m.who, idx: i });
      lines = wrap(m.text, width);
      n = lines.length;
      if (n > perMsg) { lines = lines.slice(0, perMsg - 1); lines.push('... tap for more'); n = perMsg; }
      for (j = 0; j < n; j++) { out.push({ s: lines[j], kind: 'text', who: m.who, idx: i }); }
    }
    return out;
  }

  module.exports = {
    KEY: KEY,
    STATE_KEY: STATE_KEY,
    MAX_MSGS: MAX_MSGS,
    MAX_TEXT: MAX_TEXT,
    DEDUPE_S: DEDUPE_S,
    load: load,
    push: push,
    getState: getState,
    setState: setState,
    classify: classify,
    marker: marker,
    handleChat: handleChat,
    handleAny: handleAny,
    asciify: asciify,
    wrap: wrap,
    hhmm: hhmm,
    flatten: flatten
  };
  return module.exports;
})();
