#!/usr/bin/env python3
"""One-shot: build the Claude-usage payload and send it to the watch app `com.claude.usage` over BLE.

PC -> watch only (no phone). Payload = scripts/usage_payload.py (schema v1, docs/claude-app-design.md).
Transport and framing = scripts/dfuture_client.py, imported as a library (open_session -> Session.link_up ->
Session.app_message). On the wire the watch app receives the app-message text
    {"intent": 30001, "data": <payload>, "taskId": -1}
via svc msg_recv_ubjson (docs/dfuture-protocol.md 7.2). 30001 = USAGE_UPDATE, a project-private intent: it is not
in NoiseFit's MsgIntentEnum (7.5), and intents are only interpreted by the addressed app anyway.

The log scan runs BEFORE the BLE link opens, so the link is held for a few seconds only.

Usage:
  python -I scripts/push_usage_watch.py                 # scan, connect, send; exit 0 on success
  python -I scripts/push_usage_watch.py --dry-run       # print payload + wire text, no BLE
  options: --addr MAC  --intent N  --app ID  --attempts N  --wait S  --scan S  --want-reply  --serial COMx

Exit codes: 0 delivered (watch answered 205) | 1 payload build failed | 2 watch not reachable after all attempts
(asleep, out of range, not advertising, or another process holds the BLE link) | 3 watch reached but refused the
message or the protocol failed in a non-retryable way.
Log: logs/push_usage_watch.log, one line per attempt (logs/ is git-ignored).
"""
import argparse
import asyncio
import importlib.util
import json
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
LOG_PATH = os.path.join(REPO, "logs", "push_usage_watch.log")
LOG_MAX = 256 * 1024

WATCH_ADDR = "AA:BB:CC:DD:EE:FF"
APP_ID = "com.claude.usage"
INTENT_USAGE_UPDATE = 30001

EXIT_OK, EXIT_BUILD, EXIT_UNREACHABLE, EXIT_REFUSED = 0, 1, 2, 3

# pythonw.exe (used by the scheduled task) has no console: make print() a no-op target instead of crashing.
for _name in ("stdout", "stderr"):
    if getattr(sys, _name) is None:
        setattr(sys, _name, open(os.devnull, "w"))


def _load(name):
    """Import a sibling script by path (works under `python -I`, which drops the script dir from sys.path)."""
    if name in sys.modules:
        return sys.modules[name]
    spec = importlib.util.spec_from_file_location(name, os.path.join(HERE, name + ".py"))
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


def log_line(msg):
    """Append one timestamped line to logs/push_usage_watch.log (rotates to .1 past 256 KB)."""
    line = "%s %s" % (time.strftime("%Y-%m-%dT%H:%M:%S%z"), msg)
    print(line, file=sys.stderr)
    try:
        os.makedirs(os.path.dirname(LOG_PATH), exist_ok=True)
        if os.path.exists(LOG_PATH) and os.path.getsize(LOG_PATH) > LOG_MAX:
            os.replace(LOG_PATH, LOG_PATH + ".1")
        with open(LOG_PATH, "a", encoding="utf-8") as f:
            f.write(line + "\n")
    except OSError:
        pass


def wire_text(intent, data, task_id=-1):
    """Exactly what Session.app_message serialises (json.dumps default separators)."""
    return json.dumps({"intent": intent, "data": data, "taskId": task_id})


def session_args(a):
    """argparse.Namespace with every field dfuture_client.open_session / ble_session reads."""
    return argparse.Namespace(
        serial=a.serial, rfcomm=None, ble=not a.serial, addr=None if a.serial else a.addr,
        timeout=a.connect_timeout, service=None, rx=None, tx=None, ntu=None, chunk=None,
        write_with_response=False, verbose=a.verbose)


class Unreachable(Exception):
    """Retryable: could not find / connect / link up."""


class Refused(Exception):
    """Not retryable: the watch answered but refused, or the GATT layout is wrong."""


async def is_advertising(addr, seconds):
    from bleak import BleakScanner
    return await BleakScanner.find_device_by_address(addr, timeout=seconds) is not None


async def send_once(dc, a, payload):
    """One attempt: (scan) -> connect -> link-up -> app message -> disconnect. Returns a short result string."""
    if not a.serial:
        try:
            seen = await is_advertising(a.addr, a.scan)
        except Exception as e:  # BleakError (adapter off), OSError
            raise Unreachable("scan failed: %s: %s" % (type(e).__name__, e))
        if not seen:
            raise Unreachable("not advertising (%gs scan): watch asleep, out of range, or link held elsewhere"
                              % a.scan)
    try:
        link, sess = await asyncio.wait_for(dc.open_session(session_args(a)), a.connect_timeout + 5)
    except SystemExit as e:  # pick_chars / missing bleak report via SystemExit
        raise Refused("transport setup: %s" % e)
    except Exception as e:  # BleakError, BleakDeviceNotFoundError, TimeoutError, OSError
        raise Unreachable("connect failed: %s: %s" % (type(e).__name__, str(e) or "timeout"))
    try:
        try:
            info = await sess.link_up()
        except (dc.UrpcError, asyncio.TimeoutError) as e:
            raise Unreachable("link-up failed: %s" % (str(e) or "timeout"))
        try:
            reply = await sess.app_message(a.app, a.intent, payload, want_reply=a.want_reply,
                                           timeout=a.reply_timeout)
        except dc.UrpcError as e:
            text = str(e)
            if "rejected" in text:          # watch answered msg_recv_ubjson with a non-205 code
                raise Refused(text + " (is %s installed?)" % a.app)
            if "no reply from watch app" in text:
                return "sent (205) but no app reply within %gs" % a.reply_timeout
            raise Unreachable(text)
        res = "sent (205) ver=%s block=%s" % (info.get("udbd.ver"), info.get("block_size"))
        if a.want_reply:
            res += " reply=%s" % json.dumps(reply, separators=(",", ":"), default=str)[:200]
        return res
    finally:
        try:
            await link.disconnect()
        except Exception:
            pass


async def push(dc, a, payload, nbytes):
    tag = "addr=%s app=%s intent=%d bytes=%d" % (a.serial or a.addr, a.app, a.intent, nbytes)
    for i in range(1, a.attempts + 1):
        try:
            res = await send_once(dc, a, payload)
            log_line("attempt %d/%d %s OK %s" % (i, a.attempts, tag, res))
            return EXIT_OK
        except Refused as e:
            log_line("attempt %d/%d %s REFUSED %s" % (i, a.attempts, tag, e))
            return EXIT_REFUSED
        except Unreachable as e:
            log_line("attempt %d/%d %s FAIL %s" % (i, a.attempts, tag, e))
        except Exception as e:  # anything unexpected is treated as transient once, logged verbatim
            log_line("attempt %d/%d %s FAIL unexpected %s: %s" % (i, a.attempts, tag, type(e).__name__, e))
        if i < a.attempts:
            await asyncio.sleep(a.wait)
    print("watch %s not reachable after %d attempts (asleep / not advertising / BLE link busy); see %s"
          % (a.serial or a.addr, a.attempts, LOG_PATH), file=sys.stderr)
    return EXIT_UNREACHABLE


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--dry-run", action="store_true", help="build and print the payload; no BLE")
    ap.add_argument("--addr", default=WATCH_ADDR, help="watch BLE address (default %(default)s)")
    ap.add_argument("--serial", metavar="PORT", help="use Classic SPP on this COM port instead of BLE")
    ap.add_argument("--app", default=APP_ID, help="watch app id (default %(default)s)")
    ap.add_argument("--intent", type=int, default=INTENT_USAGE_UPDATE,
                    help="app-message intent (default %(default)s = USAGE_UPDATE)")
    ap.add_argument("--attempts", type=int, default=3, help="scan/connect attempts (default %(default)s)")
    ap.add_argument("--wait", type=float, default=20.0, help="seconds between attempts (default %(default)s)")
    ap.add_argument("--scan", type=float, default=10.0, help="advertising scan per attempt, s (default %(default)s)")
    ap.add_argument("--connect-timeout", type=float, default=15.0, help="BLE connect timeout, s")
    ap.add_argument("--want-reply", action="store_true",
                    help="send with a taskId and wait for the app's ack (default: fire-and-forget, taskId -1)")
    ap.add_argument("--reply-timeout", type=float, default=6.0, help="--want-reply wait, s (default %(default)s)")
    ap.add_argument("--prices", metavar="FILE", help="passed to usage_payload: adds today.cost_cents")
    ap.add_argument("--source", choices=("t3", "logs"), default="t3",
                    help="t3 = T3 Code's usage, all environments (scripts/t3_payload.py, default); "
                         "logs = this laptop's Claude Code logs only (scripts/usage_payload.py)")
    ap.add_argument("-v", "--verbose", action="store_true", help="hexdump every BLE chunk (dfuture_client -v)")
    a = ap.parse_args(argv)
    if a.attempts < 1:
        ap.error("--attempts must be >= 1")

    up = _load("usage_payload")
    try:
        payload = _load("t3_payload").build() if a.source == "t3" else up.build(prices_path=a.prices)
    except Exception as e:
        log_line("build FAIL %s: %s" % (type(e).__name__, e))
        return EXIT_BUILD
    text = wire_text(a.intent, payload)
    nbytes = len(text.encode())

    if a.dry_run:
        print("payload (%d bytes):" % len(up.dumps(payload).encode()))
        print(json.dumps(payload, indent=1))
        print("wire text to %s (%d bytes, one msg_recv_ubjson chunk at block_size 20007 -> %d-byte chunks):"
              % (a.app, nbytes, 20007 - 196))
        print(text)
        print("(dry run: no BLE)")
        log_line("dry-run app=%s intent=%d bytes=%d" % (a.app, a.intent, nbytes))
        return EXIT_OK

    dc = _load("dfuture_client")
    try:
        return asyncio.run(push(dc, a, payload, nbytes))
    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":
    sys.exit(main())
