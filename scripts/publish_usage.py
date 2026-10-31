#!/usr/bin/env python3
"""Publish Claude usage (usage.json + usage.txt) to a SECRET GitHub gist via `gh`.

An iOS Shortcut can then GET the stable raw URL and show a notification
(see docs/ios-shortcut-recipe.md). Stdlib only; needs `gh auth login` done.

Usage:
  python -I scripts/publish_usage.py              # create gist once, then update it
  python -I scripts/publish_usage.py --dry-run    # build + print files, no gh calls
  python -I scripts/publish_usage.py --every 30   # loop, publish every 30 minutes
  python -I scripts/publish_usage.py --print-urls # show stored URLs and exit

State: ~/.rea_watch_gist.json  {"id", "html_url", "raw_json", "raw_txt"}
Raw URLs have no commit sha, so they always serve the latest revision
(GitHub's raw CDN may lag a few minutes).
"""
import argparse
import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
USAGE_SCRIPT = os.path.join(HERE, "claude_usage.py")
STATE = os.path.join(os.path.expanduser("~"), ".rea_watch_gist.json")
DESC = "REA_Watch Claude usage (auto-updated)"
# Dropped from the published JSON: local file paths / session ids, scan stats.
PRIVATE_KEYS = ("top_sessions", "scan")


class GhError(RuntimeError):
    pass


def load_human():
    spec = importlib.util.spec_from_file_location("claude_usage", USAGE_SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod.human


def build():
    """One log scan (--json); text lines reproduce claude_usage.py's formats."""
    p = subprocess.run([sys.executable, "-I", USAGE_SCRIPT, "--json"],
                       capture_output=True, text=True)
    if p.returncode != 0:
        raise RuntimeError("claude_usage.py failed: %s" % p.stderr.strip())
    data = json.loads(p.stdout)
    human = load_human()
    td, wk = data["today"], data["last_7d"]
    lines = [
        "Today %s tok / %d sess" % (human(td["total"]), td["sessions"]),
        "7d %s tok / %d sess" % (human(wk["total"]), wk["sessions"]),
        "Out %s today" % human(td["output"]),
        "Active: %s" % ("yes" if data["active_now"] else "no"),
    ]
    short = ("%s/%ss 7d %s%s" % (human(td["total"]), td["sessions"], human(wk["total"]),
                                 " *" if data["active_now"] else ""))[:24]
    for k in PRIVATE_KEYS:
        data.pop(k, None)
    data["text_short"] = short
    data["text_lines"] = lines
    data["generated"] = data.get("generated") or time.strftime("%Y-%m-%dT%H:%M:%S%z")
    return json.dumps(data, indent=1) + "\n", "\n".join(lines) + "\n"


def gh(args, input_text=None):
    try:
        p = subprocess.run(["gh"] + args, input=input_text, capture_output=True,
                           text=True, encoding="utf-8")
    except FileNotFoundError:
        raise GhError("gh CLI not found on PATH")
    if p.returncode != 0:
        raise GhError("gh %s failed (exit %d):\n%s" % (args[0], p.returncode,
                                                       (p.stderr or p.stdout).strip()))
    return p.stdout


def raw_urls(user, gid):
    base = "https://gist.githubusercontent.com/%s/%s/raw/" % (user, gid)
    return base + "usage.json", base + "usage.txt"


def load_state():
    try:
        with open(STATE, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def save_state(st):
    with open(STATE, "w", encoding="utf-8") as f:
        json.dump(st, f, indent=1)


def publish(json_text, txt_text):
    st = load_state()
    with tempfile.TemporaryDirectory(prefix="rea_watch_") as d:
        jp, tp = os.path.join(d, "usage.json"), os.path.join(d, "usage.txt")
        with open(jp, "w", encoding="utf-8", newline="\n") as f:
            f.write(json_text)
        with open(tp, "w", encoding="utf-8", newline="\n") as f:
            f.write(txt_text)
        if st and st.get("id"):
            # Update both files in one revision.
            body = json.dumps({"files": {"usage.json": {"content": json_text},
                                         "usage.txt": {"content": txt_text}}})
            gh(["api", "-X", "PATCH", "gists/%s" % st["id"], "--input", "-",
                "--jq", ".id"], input_text=body)
            return st, False
        # First run: secret gist (gh default; no --public).
        out = gh(["gist", "create", "-d", DESC, jp, tp]).strip()
        html_url = out.splitlines()[-1].strip()
        gid = html_url.rstrip("/").rsplit("/", 1)[-1]
        user = gh(["api", "gists/%s" % gid, "--jq", ".owner.login"]).strip()
        rj, rt = raw_urls(user, gid)
        st = {"id": gid, "html_url": html_url, "raw_json": rj, "raw_txt": rt}
        save_state(st)
        return st, True


def print_urls(st):
    print("gist:     %s" % st["html_url"])
    print("raw_json: %s" % st["raw_json"])
    print("raw_txt:  %s" % st["raw_txt"])


def run_once(dry):
    json_text, txt_text = build()
    if dry:
        print("--- usage.txt ---")
        sys.stdout.write(txt_text)
        print("--- usage.json ---")
        sys.stdout.write(json_text)
        print("(dry run: no gh calls)")
        return 0
    st, created = publish(json_text, txt_text)
    print("%s gist %s at %s" % ("created" if created else "updated", st["id"],
                                time.strftime("%H:%M:%S")))
    print_urls(st)
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--dry-run", action="store_true", help="build and print files, no gh calls")
    ap.add_argument("--every", type=float, metavar="N", help="loop, publishing every N minutes")
    ap.add_argument("--print-urls", action="store_true", help="print stored URLs and exit")
    a = ap.parse_args(argv)

    if a.print_urls:
        st = load_state()
        if not st:
            print("no gist yet (%s missing); run without flags first" % STATE, file=sys.stderr)
            return 1
        print_urls(st)
        return 0
    try:
        if not a.every:
            return run_once(a.dry_run)
        if a.every < 1:
            print("--every must be >= 1 minute", file=sys.stderr)
            return 2
        while True:
            try:
                run_once(a.dry_run)
            except GhError as e:  # keep looping on transient network/gh errors
                print(str(e), file=sys.stderr)
            sys.stdout.flush()
            time.sleep(a.every * 60)
    except GhError as e:
        print(str(e), file=sys.stderr)
        return 1
    except RuntimeError as e:
        print(str(e), file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":
    sys.exit(main())
