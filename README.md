# REA Watch

<p align="center">
  <img src="docs/img/cover.jpg" alt="REA Watch cover" width="560">
</p>

Shows Claude usage on a smartwatch. A laptop script writes a short usage file, an iPhone Shortcut turns it into a
notification, the phone app mirrors it over Bluetooth, and a small watch app parses and draws it. The watch has no
internet of its own.

## How it works

1. `scripts/publish_usage.py` (scheduled every 30 minutes) writes `usage.txt` from the local logs read by
   `scripts/claude_usage.py` and publishes it to a secret gist.
2. An iPhone Shortcut fetches the file and posts a `Claude usage` notification.
3. The watch's companion phone app mirrors the notification to the watch over Bluetooth.
4. The watch app (`samples/claude_usage/`) catches it in `service/usageService.js` and shows today's tokens, the
   weekly-limit bar and the last 7 days.

The owner's guide is `docs/claude-watch.md`.

## Layout

- **scripts/**: usage collection and publishing, watch protocol and build tools
- **samples/claude_usage/**: the watch app (JavaScript)
- **ios/ClaudeWrist/**: iPhone app sources (Swift)
- **docs/**: protocol notes, design docs and Shortcut recipes
- **PROGRESS.md**: running log
