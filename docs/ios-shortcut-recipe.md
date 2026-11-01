# iOS Shortcuts for the Claude watch app (no installs)

Two shortcuts and their automations. Together with NoiseFit's notification mirroring, they feed the watch app
`com.claude.usage` ("Claude"). Overview and troubleshooting: `docs/claude-watch.md`.

The watch app sorts notifications by **title**, so type the titles exactly as shown: `Claude usage`, `You`, `Claude`.

Words used below, as iOS shows them:
- **Search Actions**: the search field at the bottom of the shortcut editor. Type an action name and tap it to add it.
- **Blue variable pill**: a blue placeholder inside an action (for example "URL" or "Message"). Tap it to fill it in.
- **Select Variable**: appears when you tap a field. It lets you pick the output of an earlier action (a "magic
  variable").
- **Show More**: the small arrow or link on an action that reveals extra fields (for example the notification title).

## Before you start: NoiseFit mirroring

1. **NoiseFit** app → **Device** → **Notifications** → **App notifications** **ON**, and select **Other Apps**.
   Shortcuts notifications come in under "Other Apps".
2. Keep NoiseFit running in the background and the watch connected in it.
3. iOS Settings → Notifications: on this iOS version there is **no Shortcuts entry**. You don't need one;
   mirroring works anyway.
4. Focus / Do Not Disturb can block mirroring. Allow notifications in your Focus if needed.

## Recipe 1: "Claude Usage" shortcut (usage numbers)

The laptop keeps a **secret** gist up to date (`scripts/publish_usage.py`, task `REA_Watch_publish_usage`, every
30 min). Get the URL on the laptop with `python -I scripts/publish_usage.py --print-urls`, and use the `raw_txt` one:
`https://gist.githubusercontent.com/<user>/<gist-id>/raw/usage.txt`. It has no commit hash, so it always serves the
latest version (the CDN can lag a few minutes). It contains token counts only.

1. **Shortcuts** → **Shortcuts** tab → **+**.
2. **Search Actions** → `Get Contents of URL` → tap it. Tap the blue **URL** pill and paste the raw `usage.txt` URL.
   Leave the method as **GET**.
3. **Search Actions** → `Show Notification` → tap it. Tap the body pill → **Select Variable** → tap
   **Contents of URL**.
4. On the Show Notification action tap **Show More** and set **Title** to `Claude usage`.
5. Tap the name at the top → **Rename** → `Claude Usage` → Done.
6. Test: tap the shortcut. On the first run, allow access to `gist.githubusercontent.com`. A banner with lines like
   `Today 17.7M tok / 1 sess` should appear, and a moment later the watch dashboard updates.

### Recipe 1b: run it automatically (Time of Day)

iOS has no "every N minutes" trigger, so add one automation for each time of day.
1. Shortcuts → **Automation** tab → **+** → **Time of Day**.
2. Pick a time (for example 9:00), Repeat **Daily**, and choose **Run Immediately**. Turn **Notify When Run** off.
3. **Next** → select **Claude Usage** → Done.
4. Repeat for more times (for example 13:00, 18:00, 22:00, or as many as you like).

## Recipe 2: "Claude Watch" shortcut (ask by voice, answer on the watch)

This uses the **Claude app's own Shortcut action, "Ask Claude"**. It runs on your Claude subscription (no API key and
no API credits), and each conversation also appears in the Claude app. Sign in to the Claude app once before you
start.

1. **Shortcuts** tab → **+**.
2. **Search Actions** → `Dictate Text` → tap it. Tap **Show More** and set **Stop Listening** to **After Pause**.
3. **Search Actions** → `Show Notification`. Tap the body pill → **Select Variable** → **Dictated Text**.
   **Show More** → **Title** = `You`.
4. **Search Actions** → `Ask Claude` (in the Claude app's actions). Tap the blue **Message** pill →
   **Select Variable** → **Dictated Text**. **Show More** → turn **Show When Run** **off**.
5. **Search Actions** → `Show Notification`. Tap the body pill → **Select Variable** → the **Ask Claude** output
   (if the list is long, look for the variable named after the Claude action). **Show More** → **Title** = `Claude`.
6. **Search Actions** → `Speak Text`. Its input should be the Ask Claude output (tap the pill → **Select Variable**
   if it is not).
7. Rename the shortcut to `Claude Watch`.
8. Test it by tapping the shortcut: speak, pause, and wait. You should see a `You` banner, then a `Claude` banner,
   and hear the answer. Both lines appear on the watch's Chat page.

Order matters: the `You` notification goes **before** Ask Claude so the question shows on the watch while Claude is
thinking.

### Recipe 2b: start it from the watch (Bluetooth automation)

The watch's ASK button switches the watch's Bluetooth Classic radio off and on. When the watch's "calling" device
reconnects to the iPhone, this automation runs the shortcut.

1. Shortcuts → **Automation** tab → **+** → **Bluetooth**.
2. **Device** → choose **Pro 6 Max Calling_3300** (the watch's calling/headset device) → Done.
3. Select **Is Connected**.
4. Choose **Run Immediately** (turn **Notify When Run** off if offered).
5. **Next** → select **Claude Watch** → Done.

While the calling link is up, the watch is the iPhone's active headset, so Dictate Text listens through the watch
microphone and Speak Text plays through the watch speaker.

Notes:
- This automation also fires whenever the watch reconnects on its own (coming back into range, after a watch
  reboot). You then just get a dictation prompt that times out. Turn the automation off if that gets annoying, and
  run **Claude Watch** from the phone instead.
- Not verified yet [?]: whether Ask Claude runs while the iPhone is **locked**, and whether the automation fires
  reliably on a reconnect that the watch starts.
- If you ever start it with Siri, say "Run Claude Watch".

## Alternative (not used): Anthropic API instead of the Claude app

Instead of the Ask Claude action, you can call `https://api.anthropic.com/v1/messages` with **Get Contents of URL**
(POST, headers `x-api-key`, `anthropic-version: 2023-06-01`, a JSON body with `model`, `max_tokens`, `messages`) and
read `content.0.text`. That needs an API key stored in the shortcut and uses paid API credits rather than the
subscription, so this project does not use it.
