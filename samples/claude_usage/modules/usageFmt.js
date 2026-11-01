// com.claude.usage modules/usageFmt.js -- pure formatting helpers for the week/day pages (pages/days, pages/dayDetail).
// ES5.1 only (JerryScript snapshot v17): var/function, no let/const/arrow/class/template strings.
// No native calls except systemStorage.getItem in readStored(); everything else is pure and unit-tested by
// test_harness.py.  Same module shape as modules/usageStore.js (IIFE assigning and returning module.exports).
//
// Payload fields read (scripts/usage_payload.py, payload v1): ts, day (YYYYMMDD of "today"), today.tok, week.tok,
// week.days (7 ints oldest -> today), week.day0 (YYYYMMDD of days[0]; absent -> day - 6), week.pct (0..100 or
// null = unknown), week.psrc ('api' | 'budget' = estimate, shown as '~42%'), week.resets (unix secs or null),
// sess.pct (5-hour session %, int or null).
(function () {
  var KEY = 'claude.usage.last';
  var DASH = '--';
  var WD = ['Sun', 'Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat'];

  function isInt(x) {
    return typeof x === 'number' && isFinite(x) && Math.floor(x) === x;
  }

  function isObj(x) {
    return !!x && typeof x === 'object' && !(x instanceof Array);
  }

  // same rules as claude_usage.human (docs/claude-app-design.md 2.1) and pages/main/main.js human()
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

  // number / numeric string -> int 0..100 (rounded, clamped); null (unknown) for null/undefined/garbage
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

  // clamped pct -> "42%" / "--"
  function pctText(x) {
    var v = clampPct(x);
    return v === null ? DASH : String(v) + '%';
  }

  // YYYYMMDD int sanity check (month 1-12, day 1-31, year 2000-2099)
  function validDay(d) {
    var y, m, dd;
    if (!isInt(d)) { return false; }
    y = Math.floor(d / 10000); m = Math.floor(d / 100) % 100; dd = d % 100;
    return y >= 2000 && y <= 2099 && m >= 1 && m <= 12 && dd >= 1 && dd <= 31;
  }

  // calendar arithmetic in UTC (no time zone involved): addDays(20261101, -6) -> 20261026; invalid -> null
  function addDays(d, n) {
    var y, m, dd, t;
    if (!validDay(d) || !isInt(n)) { return null; }
    y = Math.floor(d / 10000); m = Math.floor(d / 100) % 100; dd = d % 100;
    t = new Date(Date.UTC(y, m - 1, dd + n));
    if (!isFinite(t.getTime())) { return null; }
    return t.getUTCFullYear() * 10000 + (t.getUTCMonth() + 1) * 100 + t.getUTCDate();
  }

  // YYYYMMDD -> 'Mon' ('' when invalid)
  function weekdayName(d) {
    var y, m, dd, wd;
    if (!validDay(d)) { return ''; }
    y = Math.floor(d / 10000); m = Math.floor(d / 100) % 100; dd = d % 100;
    wd = new Date(Date.UTC(y, m - 1, dd)).getUTCDay();
    return isFinite(wd) ? WD[wd] : '';
  }

  // YYYYMMDD -> '07' ('' when invalid)
  function dd2(d) {
    var dd;
    if (!validDay(d)) { return ''; }
    dd = d % 100;
    return dd < 10 ? '0' + dd : String(dd);
  }

  // YYYYMMDD -> '2026-11-01' ('' when invalid)
  function isoDate(d) {
    var m;
    if (!validDay(d)) { return ''; }
    m = Math.floor(d / 100) % 100;
    return Math.floor(d / 10000) + '-' + (m < 10 ? '0' + m : String(m)) + '-' + dd2(d);
  }

  // payload -> 7 rows oldest -> today, or null when week.days is absent/invalid ("no daily data").
  // row = {i, day: YYYYMMDD|null, wd: 'Mon'|'', dd: '07'|'', label: 'Mon 07' | 'Day -6' | 'Today',
  //        tok, text: human(tok), frac: tok / max (0..1), share: % of the 7-day sum (int) | null, last: i === 6}
  function weekRows(p) {
    var days, day0 = null, i, max = 0, sum = 0, rows = [], d, r;
    if (!isObj(p) || !isObj(p.week)) { return null; }
    days = p.week.days;
    if (!(days instanceof Array) || days.length !== 7) { return null; }
    for (i = 0; i < 7; i++) {
      if (typeof days[i] !== 'number' || !isFinite(days[i]) || days[i] < 0) { return null; }
      if (days[i] > max) { max = days[i]; }
      sum += days[i];
    }
    if (validDay(p.week.day0)) { day0 = p.week.day0; } else if (validDay(p.day)) { day0 = addDays(p.day, -6); }
    for (i = 0; i < 7; i++) {
      d = day0 === null ? null : addDays(day0, i);
      r = { i: i, day: d, wd: weekdayName(d), dd: dd2(d), tok: days[i], text: human(days[i]),
            frac: max > 0 ? days[i] / max : 0, share: sum > 0 ? Math.round(100 * days[i] / sum) : null,
            last: i === 6 };
      if (d !== null && r.wd !== '') { r.label = r.wd + ' ' + r.dd; } else { r.label = i === 6 ? 'Today' : 'Day ' + (i - 6); }
      rows.push(r);
    }
    return rows;
  }

  // stored record {rx, p} (systemStorage KEY, written by modules/usageStore.js) or null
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

  // watch-local YYYYMMDD of a ms timestamp, null when the clock looks unset (year < 2025)
  function localDay(ms) {
    var d = new Date(ms);
    if (!(d.getFullYear() >= 2025)) { return null; }
    return d.getFullYear() * 10000 + (d.getMonth() + 1) * 100 + d.getDate();
  }

  module.exports = {
    KEY: KEY,
    DASH: DASH,
    WD: WD,
    isInt: isInt,
    isObj: isObj,
    human: human,
    clampPct: clampPct,
    pctText: pctText,
    validDay: validDay,
    addDays: addDays,
    weekdayName: weekdayName,
    dd2: dd2,
    isoDate: isoDate,
    weekRows: weekRows,
    readStored: readStored,
    localDay: localDay
  };
  return module.exports;
})();
