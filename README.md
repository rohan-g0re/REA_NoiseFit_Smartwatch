# REA NoiseFit Smartwatch

<p align="center">
  <img src="docs/img/cover.jpg" alt="cover" width="560">
</p>

Reverse-engineering notes and tooling for a **Noise ColorFit Pro 6 Max** smartwatch — an RT-Thread *PersimWear*
("DFUTURE") device that runs JavaScript apps and `.dial` watch faces over a uRPC service bus. The headline result:
a custom **Claude usage** app on the watch, fed from the phone over Bluetooth, with no internet on the watch itself.

This is a personal research project on my own device. It is **not affiliated with, endorsed by, or supported by
Noise / Nexxbase or Anthropic.** See `NOTICE` for what is intentionally left out.

## What's here

- **Watch protocol & transport** — BLE framing (MCF frames), the install container, activation and app-package
  formats: `docs/dfuture-protocol.md`, `docs/install-container.md`, `docs/app-package.md`, `docs/activation-flow.md`.
- **Format decoders & builders** — `.prc` apps and `.dial` faces: `scripts/prc_tool.py`, `scripts/pld_tool.py`,
  `scripts/app_build.py`, `scripts/dial_build.py`, `scripts/face_build.py`, `docs/prc-format.md`,
  `docs/dfuture-dial-format.md`.
- **A watch simulator** — renders and runs the app UI on the host for development: `scripts/watch_sim.py`,
  `scripts/watch_sim/`, `docs/watch-sim.md`, `docs/screen-render.md`.
- **BLE client** — talk to the watch from a laptop: `scripts/dfuture_client.py`, `scripts/ble_pair.py`,
  `scripts/watch_release.py`.
- **The Claude watch app** — JavaScript app that shows today's tokens, the weekly-limit bar and the last 7 days:
  `samples/claude_usage/`.
- **Custom watch faces** — generators and a sample "Claude" face: `scripts/faces/`, `scripts/make_faces.py`,
  `samples/dial/`.
- **Usage pipeline** — collect Claude usage on the host and relay it to the watch via an iPhone Shortcut +
  notification mirror: `scripts/claude_usage.py`, `scripts/publish_usage.py`, `docs/ios-shortcut-recipe.md`.
- **iPhone companion app (parked)** — Swift sources for a bridge app: `ios/ClaudeWrist/`.

## How the Claude app gets its data

1. A host script writes a short usage file and publishes it to a secret gist.
2. An iPhone Shortcut fetches the file and posts a `Claude usage` notification.
3. The watch's companion phone channel mirrors the notification to the watch over Bluetooth.
4. The watch app (`samples/claude_usage/`) parses it in `service/usageService.js` and draws the screen.

## Acknowledgements

Built on open-source reverse-engineering tooling — thanks to
[REA](https://github.com/morluto/rea), [JADX](https://github.com/skylot/jadx) and
[blutter](https://github.com/worawit/blutter).

## License

MIT — see `LICENSE`.
