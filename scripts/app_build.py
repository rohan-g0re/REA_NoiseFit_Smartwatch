#!/usr/bin/env python3
"""app_build.py - package a homebrew PersimWear user app for the Noise ColorFit Pro 6 Max (dfuture/RT-Thread).

Produces the single install archive that scripts/dfuture_client.py would push to /download/<name> before the ffi
`user_app_install(path, launch)` (see docs/app-package.md). It does NOT install anything.

An installed app on the watch is a directory holding exactly {app.json, app.prc, <name>_l.png} [C, live]. The install
archive is one file the watch copies to a temp dir, extracts a JSON manifest from, and deploys into that directory
(ret codes 4-7 "temp dir / copy / extract json", py:wearable/user_app.py:38-55). The archive's container format is
NOT in the NoiseFit APK -- it is parsed by watch firmware; the strongest evidence is a plain ZIP (NoiseFit ships
`ZipHandler`/`unzipFile`; OTA/dial use zip). So this packer emits a ZIP by default [I].

!!! app.prc is [?]. Its byte format is firmware-side and absent from the APK. If the source dir has no `app.prc`, this
    packer bundles the app's Python source as a stand-in so the archive is structurally complete, but that stand-in
    will almost certainly NOT run until the real app.prc format is confirmed by PULLING a built-in app.prc off the
    watch (scripts/dfuture_client.py pull /system/apps/com.realthread.Calculator/app.prc) and matching it. Treat the
    output as a structural best-effort package, not a proven-installable one.

Usage:
    python scripts/app_build.py samples/claude_app                 # -> samples/claude_app/out/<id>.zip
    python scripts/app_build.py samples/claude_app -o /tmp/app.zip
    python scripts/app_build.py --selftest                         # offline: build the sample, verify, no watch

A source dir must contain app.json (manifest). Optional: app.prc (real compiled app), an icon (app.json "icon" or
<name>_l.png), and/or main.py (source, used as the app.prc stand-in when no app.prc is present).

stdlib only.
"""
from __future__ import annotations

import argparse
import hashlib
import io
import json
import sys
import zipfile
from pathlib import Path


class BuildError(Exception):
    pass


def _icon_name(manifest: dict) -> str:
    """Watch convention: <name>_l.png (e.g. com.realthread.Calculator -> Calculator_l.png) [C live]. Honour an
    explicit app.json "icon"; else derive from the id's last path component."""
    if manifest.get("icon"):
        return str(manifest["icon"])
    stem = str(manifest.get("id", manifest.get("name", "app"))).split(".")[-1] or "app"
    return f"{stem}_l.png"


def _find_icon(src: Path, manifest: dict) -> Path | None:
    want = _icon_name(manifest)
    for cand in (src / want, src / "icon.png", *sorted(src.glob("*_l.png")), *sorted(src.glob("*.png"))):
        if cand.is_file():
            return cand
    return None


def build(src: Path, out: Path | None = None) -> tuple[Path, dict]:
    src = Path(src)
    appj_path = src / "app.json"
    if not appj_path.is_file():
        raise BuildError(f"{src}: missing app.json")
    try:
        manifest = json.loads(appj_path.read_text(encoding="utf-8"))
    except Exception as e:
        raise BuildError(f"{appj_path}: invalid JSON: {e}") from e
    if "id" not in manifest:
        raise BuildError(f"{appj_path}: manifest needs an \"id\" (e.g. com.claude.hello)")

    # app.prc: prefer a real one; else fall back to the Python source as a labelled stand-in.
    prc_path = src / "app.prc"
    prc_is_real = prc_path.is_file()
    if prc_is_real:
        prc_bytes = prc_path.read_bytes()
    else:
        main_py = src / "main.py"
        if not main_py.is_file():
            raise BuildError(f"{src}: no app.prc and no main.py to stand in for it")
        prc_bytes = main_py.read_bytes()

    icon_path = _find_icon(src, manifest)
    icon_name = _icon_name(manifest)

    out = Path(out) if out else (src / "out" / f"{manifest['id']}.zip")
    out.parent.mkdir(parents=True, exist_ok=True)

    # Deterministic archive (fixed timestamps) so the selftest hash is stable.
    buf = io.BytesIO()
    members: list[tuple[str, bytes]] = [
        ("app.json", json.dumps(manifest, ensure_ascii=False, indent=2).encode("utf-8") + b"\n"),
        ("app.prc", prc_bytes),
    ]
    if icon_path:
        members.append((icon_name, icon_path.read_bytes()))
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for name, data in members:
            zi = zipfile.ZipInfo(name, date_time=(1980, 1, 1, 0, 0, 0))
            zi.compress_type = zipfile.ZIP_DEFLATED
            zi.external_attr = 0o644 << 16
            z.writestr(zi, data)
    blob = buf.getvalue()
    out.write_bytes(blob)

    report = {
        "id": manifest["id"],
        "name": manifest.get("name"),
        "version": manifest.get("version"),
        "out": str(out),
        "bytes": len(blob),
        "sha1": hashlib.sha1(blob).hexdigest(),
        "members": [m[0] for m in members],
        "app_prc": "real" if prc_is_real else "stand-in (main.py); app.prc format [?], validate via pull",
        "icon": icon_name if icon_path else "(none found)",
        "remote_staging": f"/download/{manifest['id']}.zip",
        "install_hint": (f"scripts/dfuture_client.py --ble <ADDR> call user_app_install  # see docs/app-package.md; "
                         f"installing is a separate owner-confirmed step"),
    }
    return out, report


def selftest() -> int:
    sample = Path(__file__).resolve().parent.parent / "samples" / "claude_app"
    ok = True

    def check(name, cond):
        nonlocal ok
        ok &= bool(cond)
        print(f"[{'PASS' if cond else 'FAIL'}] {name}")

    try:
        import tempfile
        with tempfile.TemporaryDirectory() as td:
            out, rep = build(sample, Path(td) / "pkg.zip")
            with zipfile.ZipFile(out) as z:
                names = z.namelist()
                manifest = json.loads(z.read("app.json"))
                prc = z.read("app.prc")
            check("app.json present", "app.json" in names)
            check("app.prc present", "app.prc" in names)
            check("icon present", any(n.endswith(".png") for n in names))
            check("manifest id == com.claude.hello", manifest.get("id") == "com.claude.hello")
            check("app.prc non-empty", len(prc) > 0)
            check("build sha1 stable", rep["sha1"] == build(sample, Path(td) / "pkg2.zip")[1]["sha1"])
            # the sample's app logic is testable off-watch
            sys.path.insert(0, str(sample))
            import main as sample_main  # noqa
            check("sample shows number 42", sample_main.value() == 42)
            sys.path.pop(0)
    except Exception as e:
        print(f"[FAIL] selftest raised: {e}")
        ok = False
    print("\napp_build selftest", "OK" if ok else "FAILED")
    return 0 if ok else 1


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("src", nargs="?", help="source dir with app.json (+ app.prc|main.py, icon)")
    ap.add_argument("-o", "--out", help="output archive path (default <src>/out/<id>.zip)")
    ap.add_argument("--selftest", action="store_true", help="offline: build the bundled sample and verify")
    a = ap.parse_args(argv)
    if a.selftest:
        return selftest()
    if not a.src:
        ap.error("src dir required (or --selftest)")
    try:
        _, report = build(a.src, a.out)
    except BuildError as e:
        raise SystemExit(f"app_build: {e}")
    print(json.dumps(report, ensure_ascii=False, indent=2))
    print("\n# NOTE: app.prc format is unconfirmed [?]; this archive is a structural best-effort. Validate against a "
          "built-in app pulled off the watch before trusting it. This tool does NOT install.", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
