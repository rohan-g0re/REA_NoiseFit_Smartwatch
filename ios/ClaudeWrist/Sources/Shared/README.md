# Sources/Shared

Compiled into both targets (ClaudeWrist app and ClaudeWristWidget extension).

## Reconciliation 2026-10-31

Codex's four files are the base; they were extended in place, not rewritten from scratch.

**Files**
- `UsageSnapshot.swift`: `UsageSnapshot`, `UsageFetcher`, `UsageFetchError`, `UsageStore`, `UsageStoreError`
- `NotificationHelper.swift`: `NotificationHelper` and a private foreground-presentation delegate
- `DialRenderer.swift`: `DialRenderer`
- `WatchBridge.swift`: `WatchConnectionState`, `WatchBridge`, `PreviewWatchBridge`, `WatchBridgeError`, `CreekWatchBridge` (inside `#if canImport(CreekSDK)`, the only copy) and `WatchBridgeFactory`

**Contract**
- `UsageSnapshot`: stored `generated`, `todayTokens`, `todaySessions`, `sevenDayTokens`, `sevenDaySessions`, `outputTokensToday`, `activeNow`, `textLines`, `textShort`; `demo`, `compactSummary`, `notificationBody`, `format(tokens:)`.
- `UsageFetcher(url:).fetch()`, with `defaultURL` set to the gist raw `usage.json`.
- `UsageStore`: `appGroup = "group.com.example.claudewrist"`, `widgetKind = "ClaudeWristWidget"`, `save(_:) throws`, `load() -> UsageSnapshot?`, `reloadWidgets()`.
- `NotificationHelper.requestAuthorization()`, `postUsage(_:) async throws`.
- `DialRenderer.size` (466x466), `renderPNG(snapshot:accent:) -> Data`.
- `WatchBridge`: `state`, `statePublisher`, `start`, `scanAndBind`, `connectBound`, `pushNotification`, `pushDialImage(_:name:)`, `disconnect`. `WatchBridgeFactory.make()`.

**Kept from Codex**
- The display fields `dayLabel`, `tokens`, `sessions`, `change`, `updatedAt` and `updatedAtLabel`, now derived from the stored fields.
- `UsageStore`'s UserDefaults-suite storage.
- The notification content.
- The dial drawing.
- `requestPermission()` and `publishDial(_:)`, kept as aliases.
- The Creek init sequence (`setupInit`, `initSDK`, `initGlobalConfig`, `listenDeviceState`), the demo keyId and publicKey, `getBindDevice`, `connect` and `aiDialSendImages`.
- The factory.

**Added or fixed**
- The contract stored fields and the JSON decoding.
- `UsageFetcher`.
- The App Group id, which was `group.com.example.claudewrist`.
- The `throws` on `save` and the optional return from `load`.
- `reloadWidgets`.
- A foreground notification presenter, so the notification also reaches ANCS while the app is open.
- A unique id for each notification.
- `renderPNG` with an accent colour, rendered at scale 1 so the PNG is exactly 466x466 px.
- The new `WatchConnectionState` cases.
- `statePublisher`, `scanAndBind` (scan, connect, `bindingDevice(.binNormal)`, then disconnect if binding fails), `connectBound` and `disconnect`.
- One-shot guards on SDK callbacks.
- Removed: Codex's duplicate `updatedAtLabel`, the duplicate `@MainActor` and the invalid `.connecting(name)` case.
- Widget previews now use `PreviewProvider`, because `#Preview(as:)` requires iOS 17.

**VERIFY on Mac** (all in `CreekWatchBridge`)
- Whether the `setupInit` completion fires.
- The shape of `ScanDeviceModel` (`device?.id`, `lastBind`).
- How to pick the Noise watch from the scan results.
- Whether `aiDialSendImages` works outside an AI-dial session.
