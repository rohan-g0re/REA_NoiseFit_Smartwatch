#!/usr/bin/env python3
"""watch_backup.py - read-only full file backup of the watch over BLE (DFUTURE / PersimWear).

    python scripts/watch_backup.py OUTDIR [--root /] [--skip /proc,/dev] [--addr AA:BB:CC:DD:EE:FF]

Walks the watch filesystem with lsdir_svc from --root, pulls every file with read_file (open/lseek/read_by_offset/
close), mirrors it under OUTDIR/files/<path>, and keeps OUTDIR/manifest.json {path: {size, sha1}}. Resumable: a file
already in the manifest with a matching local copy is skipped, so re-run after a dropped link. Reconnects up to
--retries times. Never writes to the watch. The laptop must already be paired (scripts/ble_pair.py pair); end the
session with scripts/watch_release.py.
"""
import argparse
import asyncio
import hashlib
import json
import os
import sys
import time
from types import SimpleNamespace

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import dfuture_client as dc  # noqa: E402


def load(p, default):
    try:
        with open(p, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def save(p, obj):
    tmp = p + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(obj, f, indent=1, sort_keys=True)
    os.replace(tmp, p)


async def lsdir(sess, path):
    raw = await sess.exec_svc("lsdir_svc", (path.rstrip("/") or "/").encode() + b"\0", timeout=10)
    d = json.loads(raw.decode("utf-8"))
    out = []
    for ent in d.get("array") or []:
        for name, kind in ent.items():
            out.append((name, kind))
    return out


async def session_pass(a, manifest, state, mpath, spath):
    args = SimpleNamespace(ble=True, serial=None, rfcomm=None, addr=a.addr, timeout=a.timeout, service=None, rx=None,
                           tx=None, ntu=None, chunk=None, write_with_response=False, verbose=False)
    link, sess = await dc.open_session(args)
    try:
        await sess.link_up()
        queue = state.setdefault("queue", [a.root])
        done_dirs = set(state.setdefault("done_dirs", []))
        while queue:
            d = queue[0]
            if d in done_dirs:
                queue.pop(0)
                continue
            for name, kind in await lsdir(sess, d):
                p = (d.rstrip("/") + "/" + name)
                if any(p == s or p.startswith(s + "/") for s in a.skip):
                    continue
                if kind == "DIR":
                    if p not in done_dirs and p not in queue:
                        queue.append(p)
                    continue
                local = os.path.join(a.outdir, "files", *p.strip("/").split("/"))
                m = manifest.get(p)
                if m and os.path.isfile(local) and os.path.getsize(local) == m["size"]:
                    continue
                t0 = time.time()
                data, size = await sess.read_file(p, timeout=30)
                os.makedirs(os.path.dirname(local), exist_ok=True)
                with open(local, "wb") as f:
                    f.write(data)
                manifest[p] = {"size": len(data), "reported": size, "sha1": hashlib.sha1(data).hexdigest()}
                if len(data) != size:
                    manifest[p]["short"] = True
                save(mpath, manifest)
                dt = time.time() - t0
                print(f"{p}  {len(data)} B  {dt:.1f}s  ({len(data) / max(dt, 0.01) / 1024:.1f} KB/s)", flush=True)
            done_dirs.add(d)
            state["done_dirs"] = sorted(done_dirs)
            queue.pop(0)
            save(spath, state)
        return True
    finally:
        try:
            await link.disconnect()
        except Exception:
            pass


async def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("outdir")
    ap.add_argument("--root", default="/")
    ap.add_argument("--skip", default="", help="comma-separated path prefixes to skip")
    ap.add_argument("--addr", default="AA:BB:CC:DD:EE:FF")
    ap.add_argument("--timeout", type=float, default=40.0)
    ap.add_argument("--retries", type=int, default=30)
    a = ap.parse_args()
    a.skip = [s.rstrip("/") for s in a.skip.split(",") if s.strip()]
    os.makedirs(a.outdir, exist_ok=True)
    mpath, spath = os.path.join(a.outdir, "manifest.json"), os.path.join(a.outdir, "walk_state.json")
    manifest, state = load(mpath, {}), load(spath, {})
    for attempt in range(a.retries):
        try:
            if await session_pass(a, manifest, state, mpath, spath):
                tot = sum(v["size"] for v in manifest.values())
                print(f"# DONE: {len(manifest)} files, {tot} bytes -> {a.outdir}")
                return 0
        except Exception as e:  # dropped link, ffi timeout, device not found: reconnect and resume
            print(f"# attempt {attempt + 1}: {type(e).__name__}: {e}; resuming", file=sys.stderr, flush=True)
            await asyncio.sleep(3)
    print("# GAVE UP; re-run to resume", file=sys.stderr)
    return 1


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
