# ClaudeWrist: Mac build and device test

Not yet built: the project was written on Windows without Xcode. Treat the first Mac run as integration validation.

## Prerequisites

- macOS with Xcode 15 or later, signed in with an Apple ID (Xcode > Settings > Accounts).
- `brew install xcodegen cocoapods`
- An iPhone on iOS 16+ with Developer Mode on (Settings > Privacy & Security > Developer Mode), and a USB cable.
- The Noise ColorFit Pro 6 Max, charged (some firmware wants it on the charger to bind).

## Generate, install pods, open

```sh
cd ios/ClaudeWrist && xcodegen generate && pod install && open ClaudeWrist.xcworkspace
```

Always open the `.xcworkspace`, not the `.xcodeproj`. `pod install` edits the generated project, so re-run `pod install` after every `xcodegen generate`.

## Signing

1. Select the project, then each target (`ClaudeWrist`, `ClaudeWristWidget`) > Signing & Capabilities > Team. Or set `DEVELOPMENT_TEAM` in `project.yml` and regenerate.
2. A free Personal Team works. Its profiles expire after 7 days, so rebuild and reinstall weekly.
3. If `com.example.claudewrist` is already taken, change both bundle IDs and the App Group (`group.com.example.claudewrist`) in `project.yml`, both `Config/*.entitlements` and the suite name in `Sources/Shared`.
4. If the App Groups capability is refused for your team, note it in PROGRESS.md. The widget then cannot read the app's snapshot.

## Build and run

1. Select the **ClaudeWrist** scheme and **your iPhone** as destination. Do NOT use a simulator: the Creek frameworks are arm64-device-only.
2. Product > Build (Cmd-B), then Run (Cmd-R).
3. First launch: on the iPhone, Settings > General > VPN & Device Management > trust your developer certificate.
4. First-run permissions: allow Bluetooth, Notifications, and Microphone/Speech if prompted.

## Before binding the watch

1. In NoiseFit, unbind/remove the watch.
2. iOS Settings > Bluetooth > the watch > Forget This Device.
3. Force-quit NoiseFit (swipe it away) so it cannot reconnect.

## Test order (from docs/claude-handoff.md)

1. Launch: dashboard shows demo data; refresh works.
2. Permissions: Bluetooth and notifications granted.
3. Creek init: `setupInit` then `initSDK` complete without error.
4. Scan / bind / connect: watch `ColorFit Pro 6 Max_3300` appears; bind with `.binNormal` (fallback: pairing code).
5. Device state: connected state, battery, firmware, 466x466 screen size.
6. Notification mirror: local notification appears on the phone and on the watch (enable "other apps" in the watch notification switches).
7. Dial publish: 466x466 PNG renders and is pushed; watch face changes.

Add the widget from the home screen and check it shows the same snapshot.

## If CreekSDK API names do not match

All Creek calls live in `Sources/Shared/CreekWatchBridge.swift`. Lines marked `// VERIFY on Mac:` are the signatures guessed from the docs and SDK source. Fix compile errors there against the installed headers in `Pods/CreekSDK` (Jump to Definition on `CreekInterFace`).

## Running without CreekSDK (Preview bridge)

Skip `pod install` and open `ClaudeWrist.xcodeproj` instead. The Creek code is wrapped in `#if canImport(CreekSDK)`, so the app falls back to the Preview bridge. This build also runs in the simulator, which is useful for UI-only checks.

## What to record in PROGRESS.md after the Mac run

- [ ] Xcode, macOS, CocoaPods, XcodeGen versions; iPhone model and iOS version.
- [ ] `xcodegen generate` and `pod install` result (warnings, resolved CreekSDK/SwiftProtobuf versions).
- [ ] Build result for the device target; every compile fix made (file, API name before/after).
- [ ] Signing team type (free/paid) and whether App Groups was accepted.
- [ ] Each test-order step: pass/fail, with the exact error or callback (e.g. `authorizationFailure`, `BIND_FLAG_BOUND`).
- [ ] Device info read back (firmware, battery, screen size).
- [ ] Whether the notification reached the watch, and how it rendered (truncation).
- [ ] Whether the dial push succeeded and which API path was used.
- [ ] IPA/app size and first-launch time; anything still hardware-blocked.
