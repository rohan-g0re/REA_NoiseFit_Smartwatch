// com.example.restart: laptop-side recovery helper. Launching it restarts the watch (same call as the launcher's
// "User manual restart"): require('system.power').rebootSync({reason}). Installed only while the laptop needs to
// clear a wedged filesystem; uninstall afterwards.
(function () {
  App({
    data: { canAppQuit: 1 },
    page: 'pages/main/main',
    onLaunch: function (o) {
      setTimeout(function () {
        try { require('system.power').rebootSync({ reason: 'User manual restart' }); } catch (e) {}
      }, 1500);
    },
    onShow: function (o) {},
    onHide: function (o) {},
    onExit: function (o) {}
  });
})();
