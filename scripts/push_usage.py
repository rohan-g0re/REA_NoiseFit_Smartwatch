#!/usr/bin/env python3
"""Push a Claude usage summary to ntfy (phone -> NoiseFit -> watch).

Title = `claude_usage.py --short`, body = `claude_usage.py` default output.
Stdlib only. Examples:
  python scripts/push_usage.py --topic rea-watch-claude-1a2b3c4d --test
  python scripts/push_usage.py --topic rea-watch-claude-1a2b3c4d --dry-run
  python scripts/push_usage.py --every 30          (topic from NTFY_TOPIC)
"""
import argparse
import base64
import os
import secrets
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
REPO_ROOT = SCRIPT_DIR.parent
USAGE_SCRIPT = SCRIPT_DIR / "claude_usage.py"
TEST_BODY = "REA_Watch test: ntfy -> phone -> NoiseFit -> watch"
TITLE_MAX = 24


def run_usage(*args):
    """Run claude_usage.py with args; return stripped stdout or None on failure."""
    if not USAGE_SCRIPT.is_file():
        return None
    try:
        p = subprocess.run(
            [sys.executable, "-I", str(USAGE_SCRIPT), *args],
            cwd=str(REPO_ROOT), capture_output=True, text=True,
            encoding="utf-8", errors="replace", timeout=120,
        )
    except (OSError, subprocess.SubprocessError) as e:
        print(f"warning: claude_usage.py failed: {e}", file=sys.stderr)
        return None
    if p.returncode != 0:
        print(f"warning: claude_usage.py exit {p.returncode}: {p.stderr.strip()[:200]}",
              file=sys.stderr)
        return None
    return p.stdout.strip() or None


def compose(test=False):
    """Return (title, body)."""
    if test:
        return "REA_Watch test", TEST_BODY
    title = run_usage("--short")
    body = run_usage()
    stamp = time.strftime("%H:%M")
    if title is None and body is None:
        why = "missing" if not USAGE_SCRIPT.is_file() else "failed"
        return "Claude usage n/a", f"claude_usage.py {why}\nat {stamp}"
    title = (title or "Claude usage").splitlines()[0][:TITLE_MAX]
    body = body or title
    return title, body


def header_value(s):
    """HTTP headers are latin-1; RFC 2047-encode anything else (ntfy decodes it)."""
    try:
        s.encode("ascii")
        return s
    except UnicodeEncodeError:
        return "=?UTF-8?B?" + base64.b64encode(s.encode("utf-8")).decode("ascii") + "?="


def build_request(server, topic, title, body, click=None):
    url = server.rstrip("/") + "/" + topic
    headers = {
        "Title": header_value(title),
        "Tags": "robot",
        "Priority": "default",
        "Content-Type": "text/plain; charset=utf-8",
    }
    if click:
        headers["Click"] = click
    return url, headers, body.encode("utf-8")


def send(url, headers, data):
    req = urllib.request.Request(url, data=data, headers=headers, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            print(f"sent: HTTP {r.status} -> {url}")
            return 0
    except urllib.error.HTTPError as e:
        detail = e.read().decode("utf-8", "replace").strip()
        print(f"error: HTTP {e.code} {e.reason}\n{detail}", file=sys.stderr)
        return 1
    except (urllib.error.URLError, OSError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 1


def print_request(url, headers, data):
    print(f"POST {url}")
    for k, v in headers.items():
        print(f"{k}: {v}")
    print()
    print(data.decode("utf-8"))


def once(args):
    title, body = compose(test=args.test)
    url, headers, data = build_request(args.server, args.topic, title, body, args.click)
    if args.dry_run:
        print("[dry-run] would send:")
        print_request(url, headers, data)
        return 0
    return send(url, headers, data)


def main(argv=None):
    ap = argparse.ArgumentParser(description="Push Claude usage to ntfy.")
    ap.add_argument("--topic", default=os.environ.get("NTFY_TOPIC"),
                    help="ntfy topic (default: env NTFY_TOPIC)")
    ap.add_argument("--server", default="https://ntfy.sh", help="default %(default)s")
    ap.add_argument("--click", default=None, help="optional URL opened on tap")
    ap.add_argument("--dry-run", action="store_true", help="print request, no network")
    ap.add_argument("--every", type=float, metavar="N", help="repeat every N minutes")
    ap.add_argument("--test", action="store_true", help="send a fixed test message")
    args = ap.parse_args(argv)

    if not args.topic:
        print("No topic. Pass --topic or set NTFY_TOPIC. Suggested (keep it secret):")
        print(f"  rea-watch-claude-{secrets.token_hex(4)}")
        return 2
    if args.every is not None and args.every <= 0:
        ap.error("--every must be > 0")

    if args.every is None:
        return once(args)
    print(f"looping every {args.every:g} min; Ctrl-C to stop")
    rc = 0
    try:
        while True:
            rc = once(args)
            time.sleep(args.every * 60)
    except KeyboardInterrupt:
        print("\nstopped")
    return rc


if __name__ == "__main__":
    sys.exit(main())
