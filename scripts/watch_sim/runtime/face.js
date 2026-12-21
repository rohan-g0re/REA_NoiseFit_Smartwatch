// watch_sim runtime: watch-face driver.  ES5.1, host-agnostic; runs after driver.js.
// A face is not an app: the launcher require()s the face's modules/main.js (or the AOD modules/mainoff.js), calls
// exports.onLoad({page, uri}) and applies the returned bag (widget id -> props) to the face panel, then calls
// onShow and onReady [C research C, launcher widgetMgmt/widgetShowMgmt].  The face redraws itself on every
// system.emq message on hub 'emqDialTime' (channel 0; 1 for AOD), whose payload it ignores: it re-reads new Date(),
// timeFormat, battery, health and systemStorage [C bolt01 @0x6f0].  Updates arrive as
// page.setData({<id>p: {data: {...}}}) [C setDataHandler].
(function (S) {
  'use strict';
  var G = S.G;

  // data keys of the face command -> where the face reads them [C face disassemblies, sys_api.json]
  var NATIVE = {
    battery: ['system.battery.getLevelSync', 'system.battery.onLevelChange', null, function (v) { return { level: v }; }],
    steps: ['service.health.getValueSync:target.steps', 'service.health.subscribeValueChange', 'target.steps'],
    kcal: ['service.health.getValueSync:target.calorie', 'service.health.subscribeValueChange', 'target.calorie'],
    hr: ['service.health.getValueSync:heartrateRealValue', 'service.health.subscribeValueChange', 'heartrateRealValue'],
    pressure: ['service.health.getValueSync:pressureRealValue', 'service.health.subscribeValueChange', 'pressureRealValue']
  };
  var STORE = { distance: 'TodayDistance', stand: 'ActiveRecord.current_stand_num', unit: 'unitLength',
                weather: 'todayWeather', tunit: 'unitTemperature', locked: 'screen.isScreenLocked',
                goal: 'activityGoal', timeformat: 'timeFormat' };

  S.faceData = function (d) {
    var k, n, v;
    if (!S.cfg.native) { S.cfg.native = {}; }
    for (k in d) {
      if (!d.hasOwnProperty(k)) { continue; }
      v = d[k];
      if (NATIVE.hasOwnProperty(k)) {
        n = NATIVE[k];
        S.cfg.native[n[0]] = v;
        S.fire(n[1], n[2], n[3] ? n[3](v) : { changevalue: v });
      } else if (k === 'wear') {
        S.cfg.native['system.wear.getStatusSync'] = { status: v ? 'on' : 'off' };
        S.fire('system.wear.onStatusChange', null, { status: v ? 'on' : 'off' });
      } else if (STORE.hasOwnProperty(k)) {
        G.systemStorage.setItem(STORE[k], v);
      } else if (k.indexOf('native:') === 0) {
        S.cfg.native[k.substring(7)] = v;
      } else {
        G.systemStorage.setItem(k, v);              // anything else: a raw systemStorage key
      }
    }
    S.flush();
  };

  function call(mod, name, args) {
    if (mod && typeof mod[name] === 'function') {
      S.log('life', { what: 'face.' + name });
      return S.guard('face.' + name, mod[name], mod, args || []);
    }
    return undefined;
  }

  // spec: {module, layout (page name in S.layouts), uri, dialId, jsonVersion, channel, steps:[...]}
  // steps: {cmd:'at', ms, data, label} = set the clock (no timers run across the jump), apply data, tick, frame;
  //        any S.doStep step (tap ..., fire ..., wait ...) followed by a frame.
  S.faceMain = function (spec) {
    var mod, pg, bag, i, st, mark, c = S.cfg;
    S.init();
    if (S.loading) { S.glue(); }
    S.out({ k: 'start', host: __host.name, now: S.now, tzOffsetMin: -new S.RealDate(S.now).getTimezoneOffset(),
            pages: Object.keys(S.layouts), files: Object.keys(S.cache) });
    G.dial = {
      parse: function (u) { S.call('dial.parse', arguments); return { id: spec.dialId, jsonVersion: spec.jsonVersion }; },
      onEvent: function () { S.call('dial.onEvent', arguments); },
      userInstall: function () { S.call('dial.userInstall', arguments); },
      userUninstall: function () { S.call('dial.userUninstall', arguments); }
    };
    if (c.faceData) { S.faceData(c.faceData); }
    mod = S.cache.hasOwnProperty(spec.module) ? S.cache[spec.module].exports :
          (S.defs.hasOwnProperty(spec.module) ? S.exec(spec.module, true).exports : null);
    if (!mod) { S.log('error', { where: 'face', error: 'face module ' + spec.module + ' did not load' }); }
    pg = S.openPanel(spec.layout, S.layouts[spec.layout] || null);
    pg.alias = {};
    pg.alias[spec.dialId + 'p'] = pg.tree.root;       // the launcher's wrapper panel id [C widgetShowMgmt]
    S.step = 0;
    bag = call(mod, 'onLoad', [{ page: pg.inst, uri: spec.uri }]);
    if (bag && typeof bag === 'object') {
      // the launcher wraps the bag as {<id>p: {panel: {items: [{xml, items: bag}]}}} [C widgetShowMgmt]
      S.log('setData', { page: pg.name, from: 'onLoad items', ids: Object.keys(bag) });
      for (i in bag) { if (bag.hasOwnProperty(i)) { S.applyProps(pg, i, bag[i]); } }
    } else {
      S.log('warn', { what: 'face onLoad returned no items', got: S.brief(bag) });
    }
    call(mod, 'onShow', []);
    call(mod, 'onReady', []);
    S.flush();
    S.advance(c.settleMs || 0);
    for (i = 0; i < spec.steps.length; i++) {
      st = spec.steps[i];
      S.step = i;
      S.log('step', { cmd: st.label || st.cmd });
      mark = null;
      if (st.cmd === 'at') {
        if (st.ms > S.now && st.ms - S.now <= 5000) { S.advance(st.ms - S.now); } else { S.now = st.ms; }
        if (st.data) { S.faceData(st.data); }
        S.fire('system.emq.onMessage', spec.hub + '.' + spec.channel, {});
        S.flush();
        S.advance(st.settle === undefined ? 50 : st.settle);
      } else {
        mark = S.guard('step ' + st.cmd, S.doStep, S, [st]);
        S.flush();
        S.advance(st.settle === undefined ? (c.settleMs || 0) : st.settle);
      }
      S.frame(i, st, mark);
    }
    S.step = spec.steps.length;
    call(mod, 'onHide', []);
    call(mod, 'onExit', []);
    S.out({ k: 'end', now: S.now, running: true, storage: S.store, subs: Object.keys(S.subs), sent: S.sent,
            pendingTimers: S.timers.filter(function (t) { return !t.sys; }).length });
  };
})(__sim);
