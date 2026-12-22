"""watch_sysops.py - owner-approved /system operations (2026-12-21). Bypasses dfuture_client's CLI /system guard by using
Session directly. Commands:
  statfs PATH...                 free space
  rwtest                         write/read/remove /system/apps/com.realthread.Calculator/rw_test.txt
  put LOCAL REMOTE EXPECT_SHA1   write file, then read back whole file and compare sha1
  sha1 REMOTE...                 read back + sha1
  swap DIR                       app.prc -> app.prc.stock, app.prc.cache -> app.prc (rollback on failure)
  replace LOCAL REMOTE SHA1      stage REMOTE.new, verify sha1, REMOTE -> REMOTE.prev, .new -> REMOTE
  mv OLD NEW | rm PATH... | exists PATH...
If rwtest reports remote_size 0 (writes silently dropped) after a link drop mid-write, /system is wedged (/user still
writes) until the watch restarts. For big files use scripts/watch_resput.py instead: resumable, ~10x faster, and it
restarts the watch itself through samples/restart_helper when it finds the filesystem wedged.
"""
import asyncio, hashlib, sys, os
from types import SimpleNamespace
sys.path.insert(0, r"C:\Users\user\Desktop\Work\STUFF\Projects\REA_Watch\scripts")
import dfuture_client as dc

ADDR = "AA:BB:CC:DD:EE:FF"


async def connect():
    a = SimpleNamespace(ble=True, serial=None, rfcomm=None, addr=ADDR, timeout=40, service=None, rx=None, tx=None,
                        ntu=None, chunk=None, write_with_response=False, verbose=False)
    for i in range(6):
        try:
            link, sess = await dc.open_session(a)
            await sess.link_up()
            return link, sess
        except Exception as e:
            print(f"# connect try {i+1}: {type(e).__name__}: {e}", flush=True)
            await asyncio.sleep(3)
    raise SystemExit("could not connect")


async def statfs(sess, p):
    r = await sess.ffi("statfs", dc.arg_str(p, nul=True), dc.arg(dc.U32 | dc.EDITABLE, 0),
                       dc.arg(dc.U32 | dc.EDITABLE, 0), dc.arg(dc.U32 | dc.EDITABLE, 0), timeout=5)
    return r


async def readsha(sess, remote):
    data, size = await sess.read_file(remote, timeout=30)
    return hashlib.sha1(data).hexdigest(), len(data), size


def prog(d, t):
    print(f"\r# {d}/{t} ({100*d//max(1,t)}%)", end="", flush=True)


async def main():
    cmd = sys.argv[1]
    link, sess = await connect()
    try:
        if cmd == "statfs":
            for p in sys.argv[2:]:
                print(p, await statfs(sess, p), flush=True)
        elif cmd == "rwtest":
            p = "/system/apps/com.realthread.Calculator/rw_test.txt"
            body = b"rw test 2026-12-21\n"
            res = await sess.write_file(p, body)
            print("write:", res)
            print("readback:", await sess.read_file(p))
            print("remove:", await sess.remove(p))
            print("exists after remove:", await sess.access(p))
            print("cache leftover:", await sess.access(p + ".cache"))
        elif cmd == "put":
            local, remote, want = sys.argv[2], sys.argv[3], sys.argv[4]
            data = open(local, "rb").read()
            assert hashlib.sha1(data).hexdigest() == want, "local sha1 mismatch"
            res = await sess.write_file(remote, data, progress=prog)
            print("\nwrite:", res, flush=True)
            got = await readsha(sess, remote)
            print("readback sha1/len/size:", got, "MATCH" if got[0] == want else "MISMATCH", flush=True)
        elif cmd == "sha1":
            for p in sys.argv[2:]:
                print(p, await readsha(sess, p), flush=True)
        elif cmd == "swap":   # swap DIR: app.prc -> app.prc.stock, app.prc.cache -> app.prc (rollback on failure)
            d = sys.argv[2].rstrip("/")
            cur, stock, cache = d + "/app.prc", d + "/app.prc.stock", d + "/app.prc.cache"
            r1 = await sess.rename(cur, stock); print("rename cur->stock:", r1, flush=True)
            if r1 != 0:
                return
            r2 = await sess.rename(cache, cur); print("rename cache->cur:", r2, flush=True)
            if r2 != 0:
                print("rollback stock->cur:", await sess.rename(stock, cur), flush=True)
            for q in (cur, stock, cache):
                print(q, "exists:", await sess.access(q), flush=True)
        elif cmd == "replace":   # replace LOCAL REMOTE SHA1: stage REMOTE.new, verify, REMOTE->REMOTE.prev, .new->REMOTE
            local, remote, want = sys.argv[2], sys.argv[3], sys.argv[4]
            data = open(local, "rb").read()
            assert hashlib.sha1(data).hexdigest() == want, "local sha1 mismatch"
            new, prev = remote + ".new", remote + ".prev"
            for q in (new, new + ".cache"):
                if await sess.access(q):
                    print("rm stale", q, await sess.remove(q), flush=True)
            res = await sess.write_file(new, data, progress=prog)
            print("\nstaged:", res, flush=True)
            got = await readsha(sess, new)
            print("staged sha1:", got, flush=True)
            if got[0] != want:
                print("STAGED MISMATCH - not activating", flush=True); return
            if await sess.access(prev):
                print("rm old prev", prev, await sess.remove(prev), flush=True)
            r1 = await sess.rename(remote, prev); print("rename cur->prev:", r1, flush=True)
            if r1 != 0:
                print("ABORT: current not renamed", flush=True); return
            r2 = await sess.rename(new, remote); print("rename new->cur:", r2, flush=True)
            if r2 != 0:
                print("rollback prev->cur:", await sess.rename(prev, remote), flush=True); return
            print("ACTIVE sha1:", await readsha(sess, remote), flush=True)
        elif cmd == "mv":
            print("rename", sys.argv[2], "->", sys.argv[3], await sess.rename(sys.argv[2], sys.argv[3]), flush=True)
        elif cmd == "rm":
            for q in sys.argv[2:]:
                print("remove", q, await sess.remove(q), flush=True)
        elif cmd == "exists":
            for p in sys.argv[2:]:
                print(p, await sess.access(p))
    finally:
        try:
            await link.disconnect()
        except Exception:
            pass


if __name__ == "__main__":
    asyncio.run(main())
