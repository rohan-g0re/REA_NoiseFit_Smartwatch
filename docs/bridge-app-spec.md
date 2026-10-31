# ClaudeWrist: iOS Bridge App Spec

Doc paths: `G/` = `CreekDeveloperGuide/content/en-US/ios/`. Source: `X` = `CreekSDK/CreekSDK/Classes/extension/CreekSDKExtension.swift` (CreekSDK HEAD `085d919`).

## 1. Install

- Podfile: `use_frameworks!` and `pod 'CreekSDK', :git => 'https://github.com/creekwearable/CreekSDK.git', :tag => '0.1.91'`. Tag 0.1.91 is the version named in the README and podspec. The ObjC flavour is `pod 'OCCreekSDK', …OCCreekSDK.git, :tag => '0.1.25'`, but it is older, so don't use it.
- No SPM. The podspec pulls in `SwiftProtobuf ~> 1.25.2` and `MicrosoftCognitiveServicesSpeech-iOS` (1.47.0), and sets `static_framework = true` and iOS 13.0. Copy the demo `post_install` that forces `IPHONEOS_DEPLOYMENT_TARGET = 13.0`.
- **Flutter module:** about 45 vendored frameworks (Flutter, App, flutter_blue_plus, ffmpegkit, azure_speech and others; the `Creek/` folder is 37 MB or more). `setupInit` starts a headless `FlutterEngine` on channel `com.watchic.app/sdk`. If you already run a FlutterEngine, use `setup(withflutterEngine:)` instead.
- **Arch:** the swiftinterfaces are `arm64-apple-ios` only, so it runs on a **real device only, not the Simulator**. Set `ENABLE_BITCODE=NO`. Ignore the podspec's `VALID_ARCHS`.
- **Info.plist** (from the demo `Example/CreekSDK/Info.plist`): `NSBluetoothAlwaysUsageDescription`, `NSContactsUsageDescription`, `NSCalendarsUsageDescription` / `NSCalendarsFullAccessUsageDescription`, `NSPhotoLibraryUsageDescription`, `NSCameraUsageDescription`. Also add `NSSpeechRecognitionUsageDescription` (Section 5) and `NSMicrophoneUsageDescription`, because the bundled `record_ios` plugin links mic APIs.
- **UIBackgroundModes:** `bluetooth-central`, `bluetooth-peripheral`, `fetch`, `audio`.

## 2. Android to iOS mapping (all on `CreekInterFace.instance`)

| Android | iOS | Ref |
|---|---|---|
| creekRegister/initSDK | `setupInit { initSDK(type: .none, cancelAutoConnect: .auto) }` | `G/getting-started.md`, X:14 |
| initGlobalConfig | `initGlobalConfig(keyId:publicKey:)` | `G/ephemeris-upload.md`, X:2568 |
| authorizationVerificationDevice | `authorizationVerificationDevice(success:failure:authorizationFailure:)` | `G/getting-started.md`, X:423 |
| scan/connect | `scan(timeOut:devices:endScan:)`, `connect(id:)`, `externalConnect(id:)`, `inTransitionDevice(id:)`, `getBindDevice` | `G/device-connection.md` |
| bindingDevice | `bindingDevice(bindType: .binNormal / .bindPairingCode / .bindRemove, id:, code:)`; enum `BindType` 0=bindeNcrypted, 1=binNormal, 2=bindRemove, 3=bindPairingCode | `G/device-connection.md` |
| getFirmware | `getFirmware { protocol_device_info } failure:`, `getSNFirmware(model:)` | `G/firmware-information.md` |
| setMessageApp | **Not available.** It is commented out at X:901. Only `get/setMessageOnOff` exist. iOS notifications reach the watch through ANCS | `G/messages.md` |
| get/setAppList | `getAppList`, `setAppList(model: protocol_app_list_operate)` | `G/app-list.md` |
| get/setCard | `getCard`, `setCard(model: protocol_quick_card_operate)` | `G/quick-cards.md` |
| setWeather | `setWeather(model: protocol_weather_operate)` | `G/weather.md` |
| parseDial/encodeDial/uploadNew | `parseDial(path,w,h,radius,.jx3085CPlatform)`, `parsePhotoDial`, `setCurrentPhotoBackgroundImagePath`, `encodeDial` / `encodePhotoDial` → `Data`, `upload(fileName:fileData:)`. The parse and encode calls are **undocumented in G/**; see X:1800-1901 and `Example/DialPhotoViewController.swift` | `G/watch-faces.md` (upload only) |
| aiDialConfig | `aiDialConfig(voiceData: (Data), confirmText: (String), success:, failure:)`; the doc only says "pcm data", so assume s16le 16 kHz mono as on Android | `G/smart-ai.md` |
| aiDialSendText/Images | `aiDialSendText(text:type: VoiceDialType)` (.normal, .error, .violation, .networkError, .noPoints), `aiDialSendImages(images:[Data], type:, dialName:)` | `G/smart-ai.md` |
| aiVoiceConfig | `aiVoiceConfig(keyId:publicKey:speechKeyStringMap:defaultRegion:)` | `G/smart-ai.md` |

Also useful: `listenDeviceState`, `bluetoothStateListen`, `noticeUpdateListen`, `syncTime`, `monitorPhone()` (call it on entering the background).

## 3. keyId and publicKey

- The docs mask both values (`"**********"`; "speechKeyMap creek get"). The demo `Example/CreekSDK/ViewController.swift:236` hardcodes `keyId = "L9z6xGit93O8rmFN2"` and an RSA-2048 `MIIBIj…` key. It passes them to `aiVoiceConfig` and `initGlobalConfig`. Start with the demo pair. Creek can issue production keys.
- `authorizationVerificationDevice` takes **no key**. It asks the watch whether it is bound to another phone. Three callbacks:
  - `success`
  - `failure()`: generic error
  - `authorizationFailure()`: routed from the Flutter method `"authorizationFailure"`; the watch belongs to another phone, so "remove the device or rebind"
- Binding-level auth uses `BIND_ENCRYPTED` (authorization code in `competent_data`). There is also an undocumented `authorization(type: 1|0)` (X:21).

## 4. App design (SwiftUI)

**Screens**
- **Connect/Bind:** scan list → connect → `bindingDevice(.binNormal)`. Fall back to `.bindPairingCode` with a code-entry field. If binding fails, disconnect.
- **Device:** `protocol_device_info` fields `device_id`, versions, `batt_info.batt_level/status`, `size_info` (466x466), `hw_support.mic_hardware`.
- **Claude:** polls `USAGE_URL` (gist raw JSON or Vercel) every 15 minutes or on pull-to-refresh. It shows the usage, posts a **local `UNUserNotification`** (ANCS mirrors it to the watch), renders a 466x466 PNG, and pushes it with the photo-dial flow plus `upload`.
- **Menu:** reorderable `getAppList` / `setAppList` list, plus `setCard`.
- **Settings:** Anthropic key (Keychain), model, usage URL, weather toggle, unbind.

**Background and reconnect:** keep stock auto-connect on (`cancelAutoConnect: .auto`). Call `monitorPhone()` in `applicationDidEnterBackground`. Use `listenDeviceState` to re-sync time and weather on `.connect`. Use `BGAppRefreshTask` for usage polling.

**Sequence**
```
App          SDK/Flutter           Watch              Claude API
setupInit→initSDK, initGlobalConfig
scan/connect ─────────────────────▶ BLE
bindingDevice(.binNormal) ────────▶ BIND_NORMAL ◀ ok
authorizationVerificationDevice ──▶ check ◀ success
getFirmware ──────────────────────▶ ◀ protocol_device_info
UNUserNotification ─(iOS ANCS)────▶ shows "Claude: 62% used"
                                    user speaks on AI-dial
aiDialConfig.voiceData(PCM) ◀──────
SFSpeech → text ───────────────────────────────────────────▶ /v1/messages
                                                         ◀── prompt/answer
aiDialSendText(text,.normal) ─────▶ shows text
confirmText(str) ◀─────────────────  user confirms
render PNG → aiDialSendImages ────▶ installs dial
```

## 5. Claude integration

- Use raw `URLSession` (there is no official Swift SDK). `POST https://api.anthropic.com/v1/messages` with headers `x-api-key`, `anthropic-version: 2023-06-01` and `content-type: application/json`.
- Model `claude-sonnet-5-5` for speed, or `claude-fable-5-1` for quality.
  - Don't send `thinking: disabled`; it returns 400 on both models.
  - Check `stop_reason == "refusal"`.
  - Optional server fallback: `anthropic-beta: server-side-fallback-2026-07-01` plus `"fallbacks":"default"`.
- Store the key with `SecItemAdd` (`kSecAttrAccessibleAfterFirstUnlock`, so background refresh can read it).
- **Speech-to-text:** wrap the PCM `Data` in an `AVAudioPCMBuffer` (Int16, 16 kHz, mono), feed it to `SFSpeechAudioBufferRecognitionRequest` with `requiresOnDeviceRecognition = true`, then `endAudio()`. This needs no Azure keys and avoids `aiVoiceConfig`. Buffer the chunks until the stream goes quiet. On error, send `aiDialSendText("", .error)` or `.networkError`.

## 6. Build and run on the Mac

1. Xcode 16 or later with CocoaPods (`brew install cocoapods`). Create a SwiftUI app with iOS 15+ as the target. Add the Podfile, run `pod install`, then open the `.xcworkspace`.
2. Under Signing, choose your Personal Team and a unique bundle ID. Free provisioning profiles expire after 7 days, so re-run the build weekly.
3. Plug in the iPhone, turn on Developer Mode, run, then trust the developer under Settings → VPN & Device Management.
4. **Unbind in NoiseFit first:** remove the device in NoiseFit, then Forget it in iOS Bluetooth settings. Force-quit NoiseFit, then bind in ClaudeWrist.
5. Allow notifications for ClaudeWrist and enable "other apps" in the watch's notification switches (`setMessageOnOff`).

## 7. Open risks

- **Already-bound watch:** `authorizationFailure`, or a `BIND_FLAG_BOUND` reply, until NoiseFit unbinds. Some firmware returns `BIND_FLAG_NEED_CHARGERING` (the watch must be on the charger).
- **Cloud authorization:** `initGlobalConfig` and the AI paths may call Creek's cloud with the demo key. The key could be revoked, or rejected for Noise device IDs. It is untested whether `aiDialConfig` works without `aiVoiceConfig`.
- **No `setMessageApp` on iOS:** custom notifications depend on ANCS. Banners show "ClaudeWrist" as the app name. The 64/250-byte limits apply to what the watch renders.
- **Flutter module size:** roughly 60-100 MB IPA, slow first launch, and a device-only build.
- **Dial pushes:** the photo-dial template and its resolution must match 466x466. Using `aiDialSendImages` outside an AI-dial session is unverified.
- **App Store is not needed:** this is personal sideloading only. The 7-day re-signing is the only maintenance.
