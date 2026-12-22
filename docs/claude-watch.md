# Claude on the watch: owner's manual (laptop-free setup)

At runtime this needs only the **watch** (Noise ColorFit Pro 6 Max) and the **iPhone**. You need the laptop only to
build and install the watch app. Nothing extra is installed on the iPhone: it uses the stock Shortcuts app, the
NoiseFit app that is already there, and the Claude app's own Shortcut action.

Tags: [C] confirmed on the real devices or in the code, [?] not verified yet.

## 1. What is on the watch

App `com.claude.usage`, shown on the watch as **Claude** with the Claude-logo icon.

| Page | What it shows |
|---|---|
| Dashboard (main) | Today's tokens (the big number), a **WEEK %** bar (how much of your Claude plan's weekly limit is used), the 5-hour session % when known, and a "updated Xm ago" footer. A CHAT pill opens the chat page |
| Days | The last 7 days, one row each. Tap a day to see its detail (tokens, date, share of the week) |
| Chat | A You/Claude thread with an **ASK** button. Tap a line to read the whole message |

A background service (`service/usageService.js`) receives the data, so the dashboard updates even when you are not
looking at it. After a watch reboot, open the app once to start the service again.

### Where the data comes from

1. **iOS notifications mirrored by NoiseFit** (the main path). NoiseFit forwards iPhone notifications to the watch
   over ANCS, and the app reads them with `system.notification.onNotification`. It sorts them by title:

   | Notification title | Goes to | Body |
   |---|---|---|
   | `Claude usage` | dashboard (usage parser) | the gist text below |
   | `You` | chat, as your question | what you dictated |
   | `Claude` | chat, as the answer | Claude's reply |

   The usage text (the gist file `usage.txt`). Lines may arrive joined by spaces, which is fine:
   ```
   Today 17.7M tok / 1 sess
   7d 1.4B tok / 6 sess / 83%
   Out 104k today
   Active: yes
   Days 0 500M 558M 14.5M 37.7M 230M 17.7M
   ```
   `Today` and `7d` are required; `/ 83%` is the weekly-limit %; `Days` holds 7 values, oldest first, and feeds the
   Days page.
2. **Laptop BLE push** (optional, only when the watch is near the PC): intent 30001 sent by
   `scripts/push_usage_watch.py`. The Windows task `REA_Watch_push_usage` that ran it is **currently disabled**.

Where the numbers come from: `usage.txt` lives in a secret gist. `scripts/publish_usage.py` (Windows task
`REA_Watch_publish_usage`, every 30 min) rewrites it from the laptop's Claude Code logs and the `/usage` weekly-limit
endpoint. The laptop doesn't need to be near the watch or the phone, but the numbers only change while it is on and
online. The phone just fetches the latest copy.

## 2. What is on the iPhone (no app installs)

Step-by-step recipes: `docs/ios-shortcut-recipe.md`.

| Item | What it does |
|---|---|
| Shortcut **Claude Usage** | Get Contents of URL (the gist's raw `usage.txt`), then Show Notification with title `Claude usage` and body = Contents of URL |
| Time-of-Day automations | Run **Claude Usage** a few times a day (Run Immediately) |
| Shortcut **Claude Watch** | Dictate Text (Stop Listening: After Pause), then Show Notification title `You` / body Dictated Text, then **Ask Claude** (the Claude app's own action, Message = Dictated Text, Show When Run off), then Show Notification title `Claude` / body = Ask Claude's output, then Speak Text |
| Bluetooth automation | **When "Pro 6 Max Calling_3300" Is Connected → Run Immediately → Claude Watch** |
| NoiseFit | Device → Notifications → App notifications **ON**, with **Other Apps** selected |

Ask Claude runs on your Claude subscription (no API key and no API credits), and each chat also shows up in the
Claude app. On this iOS version there is no **Shortcuts** entry under Settings → Notifications. Mirroring works
anyway [C].

## 3. How ASK works

```
 WATCH  Chat page -> tap ASK
          |  require('bluetooth').close()   Classic radio off (drops the phone's "calling" link)
          |  ... 0.5 s ...  .open()         radio on; the firmware reconnects the calling link by itself
          |  (a hard 4 s timer calls open() no matter what: the radio is never left off)
          v
 IPHONE "Pro 6 Max Calling_3300" connected -> automation runs Shortcut "Claude Watch"
          |  Dictate Text      <- you speak into the WATCH mic (the watch is the active headset)
          |  Show Notification "You"     ---- NoiseFit/ANCS ---->  watch chat: YOU line
          |  Ask Claude (Claude app, your subscription)
          |  Show Notification "Claude"  ---- NoiseFit/ANCS ---->  watch chat: CLAUDE line
          |  Speak Text        -> answer plays through the WATCH speaker
          v
 WATCH  service: system.notification.onNotification -> chat thread (claude.chat) -> page redraws
```

While this runs, the watch shows "Reconnecting...", then "Listening... speak now" for 20 s, or until a You/Claude
message arrives, or until you tap it. A second ASK tap during a cycle is ignored. If the Bluetooth API is not
available to the app, the tap shows `BT API unavailable` and changes nothing.

Status:
- The `bluetooth` calls are the same ones the watch's own launcher uses for its Bluetooth toggle [C, from bytecode].
  The chat store, routing and safety timer pass the offline harness [C].
- [?] Whether the **Ask Claude** action runs while the iPhone is **locked**. If it doesn't, unlock the phone first or
  keep it awake.
- [?] Whether `close()` briefly drops the **NoiseFit BLE link** too (the link that carries notifications). If it
  does, the `You` notification can arrive late or be lost, but the `Claude` answer comes much later and should
  still arrive.
- [?] The full round trip (watch tap → automation → dictation → answer on the watch) has not been watched end to end
  yet.

## 4. Gotchas

- **Windows grabs the watch's headset profile.** If the laptop was ever paired with the watch's *classic* Bluetooth
  (the headset/"calling" device), Windows auto-connects it and the iPhone stops seeing the watch. Fix: Windows
  Settings → Bluetooth → remove the watch's classic entry. The BLE link the build tools use does not need that
  pairing.
- **The laptop's LE bond evicts the phone's.** The watch keeps one LE bond. Pair the laptop only for an install
  session (`python scripts/ble_pair.py pair`), unpair right after (`... unpair`), and expect to re-pair the phone
  in NoiseFit afterwards.
- **Reinstalling the app from the laptop**: turn the iPhone's Bluetooth **off** first. NoiseFit holds the watch's LE
  link, and the watch accepts only one LE central. Turn it back on when the install finishes.
- **The watch's Voice Assistant app** is a Siri trigger over HFP. It is not used here, and having Siri off is fine.
- **If you ever use Siri** to start a shortcut, say "Run Claude Watch" (with the word "Run"), or Siri may answer the
  question itself instead.
- Focus / Do Not Disturb on the iPhone can stop notifications from being mirrored.
- Usage numbers are only as fresh as the last **Claude Usage** run *and* the last gist update by the laptop.

## 5. Troubleshooting

| Symptom | Check |
|---|---|
| Dashboard says "No usage yet" (older builds: "Waiting for PC") or stays old | Laptop-free path: the **Claude Usage (phone)** shortcut, see [ios-usage-shortcut.md](ios-usage-shortcut.md). Run it by hand on the iPhone. Does a `Claude usage` banner appear on the phone? On the watch? Open the app once (this restarts the service after a reboot) |
| Banner on the phone, nothing on the watch | NoiseFit → Device → Notifications: App notifications ON, Other Apps selected; NoiseFit running in the background; watch connected in NoiseFit; Focus off |
| Banner reaches the watch's message list but the dashboard doesn't change | The title must be exactly `Claude usage` and the body must contain the `Today … tok` and `7d … tok` lines. The gist may also not have changed (laptop off) |
| Numbers stuck for hours | Laptop off or asleep, so the gist isn't updated. Check the `REA_Watch_publish_usage` task on the laptop |
| WEEK % shows `--` | The weekly % wasn't known when the gist was written (`7d` line without `/ NN%`) |
| ASK does nothing on the phone | iPhone Settings → Bluetooth: does "Pro 6 Max Calling_3300" go Not Connected → Connected? Is the automation set to **Run Immediately**, and is it enabled? |
| iPhone can't see the watch's calling device | Windows grabbed it: unpair the classic entry on the PC (Gotchas) |
| Dictation hears nothing | The watch must be the active audio route: check the calling link is up, and pick the watch in Control Center's audio output |
| `You` appears, no `Claude` | Phone locked? Open the Claude app once, check you are signed in, and run **Claude Watch** by hand to see the error |
| Answer spoken but not shown on the watch | The second Show Notification needs title `Claude` (not `Claude usage`) and body = Ask Claude's output |
| Watch Bluetooth looks off after ASK | The app re-opens it within 4 s. If not, use the watch's own Bluetooth toggle and report it (this should not happen) |
| Watch shows Connected in iOS Bluetooth but NoiseFit says not paired / trying to reconnect | The laptop holds the watch's single LE bond (it evicted the phone's). On the PC: `python scripts/ble_pair.py unpair`, radio off. On the phone: Forget the watch, remove it in NoiseFit, restart the watch, Pair again in NoiseFit, Allow notifications |
| `BT API unavailable` on ASK | Third-party apps can't use `require('bluetooth')` on this firmware: ASK can't work. Run **Claude Watch** from the phone instead; answers still reach the chat |

## 6. For the builder (laptop)

Source: `samples/claude_usage/` (see its README for the build commands and the offline harness). Install with
`scripts/dfuture_client.py install … --ble --i-understand` and the iPhone's Bluetooth off. Launch URI:
`prc:///user/apps/com.claude.usage/app.prc`. Payload and text formats: `docs/claude-app-design.md` §2. Notification
internals: `docs/ancs-notifications.md`.
