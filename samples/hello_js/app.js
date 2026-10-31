// com.claude.hello app.js -- first-install smoke test. ES5.1 only (JerryScript snapshot v17).
// Same shape as the shipped Calculator app.js (docs/watch-app-api.md section 2).
(function () {
  App({
    data: { canAppQuit: 1 },
    page: 'pages/main/main',
    onLaunch: function (o) {},
    onShow: function (o) {},
    onHide: function (o) {},
    onExit: function (o) {}
  });
})();
