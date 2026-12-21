// watch_sim runtime: systemStorage (global and require('systemStorage')).  ES5.1, host-agnostic.
// Native shape [C docs/sdk-modules.md 3.1, Timer timing.js]: getItem(key) sync, setItem(key, value),
// removeItem(key), onChange({key, callback}) / offChange(sameObj); callback({key, new_value}).
// Simulator choices [I]: values are kept as given (the apps store strings; the real store may stringify), a missing
// key reads undefined, and onChange watchers fire synchronously inside setItem (S.cfg.storageAsync = true defers them
// to after the current handler, like a native event).
(function (S) {
  'use strict';
  var G = S.G;
  S.store = {};
  S.storeWatch = [];
  function fire(key, v) {
    var ws = S.storeWatch.slice(0), i;
    for (i = 0; i < ws.length; i++) {
      if (ws[i] && ws[i].key === key && typeof ws[i].callback === 'function') {
        (function (w) {
          var run = function () { S.guard('systemStorage.onChange ' + key, w.callback, w, [{ key: key, new_value: v }]); };
          if (S.cfg.storageAsync) { S.later.push(run); } else { run(); }
        })(ws[i]);
      }
    }
  }
  var systemStorage = {
    getItem: function (k) {
      var v = S.store.hasOwnProperty(k) ? S.store[k] : undefined;
      if (S.cfg.logReads) { S.call('systemStorage.getItem', [k]); }
      return v;
    },
    // getItemSync: the stock Sport app calls it once (mainWindow initRecoveryTime, 'sports.recovery_time') inside
    // onLoad, before the sport list is built, so the firmware must have it; same as getItem [I]
    getItemSync: function (k) { return systemStorage.getItem(k); },
    setItem: function (k, v) {
      S.log('storage', { op: 'set', key: String(k), value: S.brief(v) });
      S.store[k] = v;
      fire(k, v);
    },
    removeItem: function (k) {
      S.log('storage', { op: 'remove', key: String(k) });
      delete S.store[k];
      fire(k, undefined);
    },
    clear: function () {
      S.log('storage', { op: 'clear' });
      S.store = {};
    },
    onChange: function (w) {
      S.call('systemStorage.onChange', [w && w.key]);
      S.storeWatch.push(w);
    },
    offChange: function (w) {
      var i = S.storeWatch.indexOf(w);
      S.call('systemStorage.offChange', [w && w.key], { found: i >= 0 });
      if (i >= 0) { S.storeWatch.splice(i, 1); }
    }
  };
  G.systemStorage = systemStorage;
  S.sys.systemStorage = function () { return systemStorage; };
  // driver helper: write without logging as an app action
  S.seedStorage = function (obj) {
    var k;
    for (k in obj) { if (obj.hasOwnProperty(k)) { S.store[k] = obj[k]; } }
  };
})(__sim);
