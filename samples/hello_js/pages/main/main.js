// com.claude.hello pages/main/main.js -- shows "42". The text is already in main.pld; setData proves the
// runtime update path too. Swipe right exits like the system apps (touch.PageTouch*, docs/watch-app-api.md 3).
(function () {
  var touch = null;
  var transitions = null;
  try { touch = require('touch'); } catch (e) { touch = null; }
  try { transitions = require('transitions'); } catch (e2) { transitions = null; }
  Page({
    onLoad: function (o) {
      try { if (touch) { touch.PageTouchInit(this); } } catch (e) {}
      try { this.setData({ lbl_42: { value: '42' } }); } catch (e3) {}
    },
    onShow: function () {},
    onHide: function () {},
    onExit: function () {
      try { if (touch) { touch.PageTouchUninit(this); } } catch (e) {}
    },
    onPageTouch: function (e) {
      try {
        touch.PageTouchEvent(this, e, 0, 0, function () {
          try { if (transitions) { transitions.applist2App(); } } catch (x) {}
          app.exit();
        }, 0, 0);
      } catch (err) {}
    }
  });
})();
