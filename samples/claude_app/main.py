# Hello Claude -- minimal PersimWear user app (shows a number).
#
# STATUS [?]: the on-watch app API (how a user app registers a screen and draws) is NOT known from the NoiseFit APK.
# The watch runtime is CPython 3.11.5 (so:libpersimwear.so), and installed apps are a dir of {app.json, app.prc,
# <name>_l.png} -- but app.prc's format and the UI/LVGL bindings live in firmware. Pull a built-in app.prc off the
# watch (scripts/dfuture_client.py pull /system/apps/com.realthread.Calculator/app.prc) to learn the real entry point
# and UI calls, then rewrite this file to match. Until then this is a structural placeholder, not a running app.
#
# Intent: display the number 42 (and the app version) on the watch screen when launched.

APP_ID = "com.claude.hello"
SHOW_NUMBER = 42


def value():
    """The number this app shows. Kept as a plain function so the logic is testable off-watch."""
    return SHOW_NUMBER


def on_start(ui=None):
    """Best-guess entry point. On the real watch the firmware is expected to hand in a UI/screen handle; the exact
    name and signature are [?] until a built-in app.prc is pulled and decompiled. We degrade gracefully so importing
    this module never raises on a host without the watch UI module."""
    text = f"Hello Claude\n{value()}"
    if ui is not None and hasattr(ui, "label"):
        ui.label(text)          # [?] placeholder for the real PersimWear draw call
    else:
        print(text)             # off-watch / selftest path
    return text


if __name__ == "__main__":
    on_start()
