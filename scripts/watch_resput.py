#!/usr/bin/env python3
"""watch_resput.py - resumable, self-healing write of a big file to the watch (owner-approved /system use).

    python -u scripts/watch_resput.py LOCAL REMOTE SHA1 [--activate] [--restart-prc PRC]

Why: /system writes run at ~1.7 KB/s, so an 8 MB app takes ~80 min, and a BLE drop mid-write leaves the watch's
filesystem wedged (later /system writes land as 0 bytes, user_app_install hangs) until the watch restarts.
What it does:
  * writes LOCAL to REMOTE.part with open(RDWR|CREAT) (no TRUNC, no exception_cleanup), resuming at the size the
    watch reports after every reconnect; closes and re-checks the size every SEG bytes so a drop loses little;
  * after each reconnect, and whenever a size check disagrees, probes /system with an 8-byte write; a wedged
    filesystem is cleared by restarting the watch through the com.example.restart helper app (installed with
    launch=1 from /user; its onLaunch calls require('system.power').rebootSync), then waits and reconnects;
  * verifies the staged file by reading it back in 512 KB windows against LOCAL, rewriting any window that differs;
  * --activate: REMOTE -> REMOTE.prev (old .prev removed), REMOTE.part -> REMOTE, prints the final size.
State lives on the watch (the .part file itself), so re-running the command simply continues.
"""
import argparse
import asyncio
import hashlib
import os
import sys
import time
from types import SimpleNamespace

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import dfuture_client as dc  # noqa: E402

ADDR = "AA:BB:CC:DD:EE:FF"
SEG = 256 * 1024
PROBE = "/system/apps/com.realthread.Calculator/rw_probe.bin"
RESTART_STAGE = "/user/com.example.restart.prc"


def log(*a):
    print(time.strftime("%H:%M:%S"), *a, flush=True)


async def connect():
    a = SimpleNamespace(ble=True, serial=None, rfcomm=None, addr=ADDR, timeout=40, service=None, rx=None, tx=None,
                        ntu=None, chunk=None, write_with_response=False, verbose=False)
    for i in range(8):
        try:
            link, sess = await dc.open_session(a)
            await sess.link_up()
            try:   # shorter connection interval: ~20 % faster writes on this watch
                from winrt.windows.devices.bluetooth import BluetoothLEPreferredConnectionParameters as P
                link._backend._requester.request_preferred_connection_parameters(P.throughput_optimized)
            except Exception:
                pass
            return link, sess
        except Exception as e:
            log(f"connect try {i + 1}: {type(e).__name__}: {e}")
            await asyncio.sleep(5)
    raise SystemExit("could not connect")


async def close_link(link):
    try:
        await link.disconnect()
    except Exception:
        pass


async def fopen(sess, path, flags):
    r = await sess.ffi("open", dc.arg_str(path, nul=True), dc.arg(dc.U32, flags), timeout=10)
    fd = dc.s32(r[0] if r else -1)
    if fd < 0:
        raise dc.UrpcError(f"open({path}) -> {fd}")
    return fd


async def fclose(sess, fd):
    try:
        await sess.ffi("close", dc.arg(dc.U32, fd), timeout=10)
    except Exception:
        pass


async def write_range(sess, fd, data, off, end, step, progress=None):
    while off < end:
        part = data[off:min(end, off + step)]
        r = await sess.ffi("write_by_offset", dc.arg(dc.U32, fd), dc.arg(dc.U32, off), dc.arg(dc.U8 | dc.ARRAY, part),
                           dc.arg(dc.U32, len(part)), timeout=20)
        n = dc.s32(r[0]) if r else 0
        if n <= 0:
            raise dc.UrpcError(f"write_by_offset at {off} -> {n}")
        off += n
        if progress:
            progress(off)
    return off


async def healthy(sess):
    """8-byte write/size/remove probe on /system: False when the filesystem is wedged."""
    try:
        fd = await fopen(sess, PROBE, dc.O_RDWR | dc.O_CREAT | dc.O_TRUNC)
        try:
            await write_range(sess, fd, b"probe-ok", 0, 8, 8)
        finally:
            await fclose(sess, fd)
        size = await sess.file_size(PROBE, timeout=10)
        await sess.remove(PROBE)
        return size == 8
    except Exception as e:
        log("probe error:", type(e).__name__, e)
        return False


async def restart_watch(sess, restart_prc):
    log("filesystem wedged -> restarting the watch via com.example.restart")
    data = open(restart_prc, "rb").read()
    try:
        await sess.write_file(RESTART_STAGE, data, timeout=15)
        await sess.app_install(RESTART_STAGE, True, timeout=40)
    except Exception as e:
        log("restart call ended:", type(e).__name__, e, "(expected: the link drops when the watch reboots)")
    await asyncio.sleep(75)


async def size_of(sess, path):
    return await sess.file_size(path, timeout=10) if await sess.access(path) else 0


async def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("local")
    ap.add_argument("remote")
    ap.add_argument("sha1")
    ap.add_argument("--activate", action="store_true")
    ap.add_argument("--restart-prc", required=True)
    a = ap.parse_args()
    data = open(a.local, "rb").read()
    assert hashlib.sha1(data).hexdigest() == a.sha1, "local sha1 mismatch"
    part, prev, total = a.remote + ".part", a.remote + ".prev", len(data)
    verified_upto, rounds = 0, 0
    while True:
        rounds += 1
        if rounds > 60:
            raise SystemExit("giving up after 60 rounds")
        link, sess = await connect()
        try:
            if not await healthy(sess):
                await restart_watch(sess, a.restart_prc)
                continue
            step = max(16, sess.block_size - dc.FILE_CHUNK_OVERHEAD)
            have = await size_of(sess, part)
            if have > total:
                log("part larger than source; truncating")
                await sess.remove(part)
                have = 0
            off = max(0, have - step)                       # rewrite the last chunk: it may be partial
            log(f"round {rounds}: staged {have}/{total} -> resume at {off}")
            t0, b0 = time.time(), off
            while off < total:
                end = min(total, off + SEG)
                fd = await fopen(sess, part, dc.O_RDWR | dc.O_CREAT)
                try:
                    off = await write_range(sess, fd, data, off, end, step)
                finally:
                    await fclose(sess, fd)
                got = await sess.file_size(part, timeout=10)
                rate = (off - b0) / 1024 / max(1e-3, time.time() - t0)
                log(f"  {off}/{total} ({100 * off // total}%) size={got} {rate:.2f} KB/s")
                if got < off:
                    raise dc.UrpcError(f"size {got} < written {off}: writes not landing")
            # verify in windows; rewrite any window that differs
            win = 512 * 1024
            fd = await fopen(sess, part, dc.O_RDONLY)
            bad = []
            try:
                pos = verified_upto
                while pos < total:
                    n = min(win, total - pos)
                    buf, o = bytearray(), pos
                    while o < pos + n:
                        k = min(step, pos + n - o)
                        r = await sess.ffi("read_by_offset", dc.arg(dc.U32, fd), dc.arg(dc.U32, o),
                                           dc.arg(dc.U8 | dc.ARRAY | dc.EDITABLE, [0] * k), dc.arg(dc.U32, k),
                                           timeout=20)
                        got_n = r[0] if r else 0
                        if got_n <= 0:
                            raise dc.UrpcError(f"read_by_offset at {o} -> {got_n}")
                        buf += bytes(r[1])[:got_n]
                        o += got_n
                    if bytes(buf) != data[pos:pos + n]:
                        bad.append((pos, pos + n))
                        log(f"  verify window {pos}-{pos + n}: MISMATCH")
                    elif not bad:
                        verified_upto = pos + n
                    pos += n
            finally:
                await fclose(sess, fd)
            if bad:
                for s, e in bad:
                    fd = await fopen(sess, part, dc.O_RDWR)
                    try:
                        await write_range(sess, fd, data, s, e, step)
                    finally:
                        await fclose(sess, fd)
                verified_upto = min(s for s, _ in bad)
                log(f"  rewrote {len(bad)} window(s); verifying again")
                continue
            log(f"staged {part} verified: {total} bytes, sha1 {a.sha1}")
            if a.activate:
                if await sess.access(prev):
                    log("rm old prev:", await sess.remove(prev))
                if await sess.access(a.remote):
                    r1 = await sess.rename(a.remote, prev)
                    log("rename cur->prev:", r1)
                    if r1 != 0:
                        raise SystemExit("ABORT: current not renamed; staged file left in place")
                r2 = await sess.rename(part, a.remote)
                log("rename part->cur:", r2)
                if r2 != 0:
                    log("rollback prev->cur:", await sess.rename(prev, a.remote))
                    raise SystemExit("activation failed, rolled back")
                log("ACTIVE size:", await sess.file_size(a.remote, timeout=10))
            return
        except Exception as e:                              # link drop, timeout, short write: next round resumes
            log("round failed:", type(e).__name__, e)
            await asyncio.sleep(5)
        finally:
            await close_link(link)


if __name__ == "__main__":
    asyncio.run(main())
