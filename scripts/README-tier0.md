# Tier 0: Claude usage on the watch via ntfy

1. Pick a secret topic: `python scripts/push_usage.py` prints a suggestion like `rea-watch-claude-1a2b3c4d`.
2. On the Android phone, install the **ntfy** app (Play Store / F-Droid).
3. In ntfy, tap **+**, subscribe to your topic on `https://ntfy.sh`.
4. In **NoiseFit** > notifications / app alerts, enable notifications from **ntfy** (and allow ntfy notifications in Android settings).
5. Make sure the watch is connected to the phone's NoiseFit app (Bluetooth on, NoiseFit running in background).
6. Preview without sending: `python scripts/push_usage.py --topic <t> --dry-run`
7. End-to-end test: `python scripts/push_usage.py --topic <t> --test` and check that it shows up on the phone and then the watch.
8. Schedule every 30 min (use full paths; `where python` finds the interpreter):
   `schtasks /create /sc minute /mo 30 /tn REA_Watch_usage /tr "<python> <repo>\scripts\push_usage.py --topic <t>"`
9. Alternative without Task Scheduler: `python scripts/push_usage.py --topic <t> --every 30` (Ctrl-C to stop). Remove the task with `schtasks /delete /tn REA_Watch_usage /f`.
