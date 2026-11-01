// com.claude.usage modules/btlink.js -- STUB for the watch <-> phone headset (HFP) link control used by the chat
// page's ASK button.  ES5.1 only (JerryScript snapshot v17).
//
// Why: the owner's iPhone automation "When <watch> Bluetooth connects -> run Shortcut 'Claude Watch'" fires when the
// watch's calling/headset link to the phone connects.  Dropping and re-making that link from the watch would start
// the Shortcut (Dictate -> Ask Claude -> notifications 'You' / 'Claude' -> mirrored back here).
// The on-watch API that toggles the link is being researched separately; this file keeps the interface so the real
// implementation can replace it without touching any other file.
//
// Interface (every callback is called exactly once, synchronously or later; nothing here throws):
//   getState(cb)    cb({ok: true, connected: true|false})        or cb({ok: false, err: '...'})
//   disconnect(cb)  cb({ok: true})                                or cb({ok: false, err: '...'})
//   connect(cb)     cb({ok: true})                                or cb({ok: false, err: '...'})
//   cycle(cb)       disconnect, short gap, connect -> cb({ok: true}) or cb({ok: false, err: '...', step: '...'})
//   available()     true when require('system.bluetooth') loaded (diagnostic only)
//   STUB            true in this stub (the real module omits it or sets false)
// The stub answers {ok: false, err: 'not wired', mod: 1|0} to all four calls (mod = system.bluetooth loadable):
// the module exists in the firmware (6 requirers, docs/sdk-modules.md 1) but its method names are not known yet.
(function () {
  var BT = null;
  var tried = false;

  function mod() {
    if (!tried) {
      tried = true;
      try { BT = require('system.bluetooth'); } catch (e) { BT = null; }
    }
    return BT;
  }

  function call(cb, r) {
    if (typeof cb !== 'function') { return; }
    try { cb(r); } catch (e) {}
  }

  function notWired(cb) {
    var m = null;
    try { m = mod(); } catch (e) { m = null; }
    call(cb, { ok: false, err: 'not wired', mod: m ? 1 : 0 });
  }

  module.exports = {
    STUB: true,
    available: function () { try { return !!mod(); } catch (e) { return false; } },
    getState: function (cb) { notWired(cb); },
    disconnect: function (cb) { notWired(cb); },
    connect: function (cb) { notWired(cb); },
    cycle: function (cb) { notWired(cb); }
  };
  return module.exports;
})();
