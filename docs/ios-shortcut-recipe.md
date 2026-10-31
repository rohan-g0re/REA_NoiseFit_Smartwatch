# iOS Shortcut: Claude usage on the watch (no installs)

The PC runs `python -I scripts/publish_usage.py --every 30`, which updates a **secret** gist.
The iPhone fetches the raw text and posts a notification; NoiseFit mirrors it to the watch.
Get your URL with `python -I scripts/publish_usage.py --print-urls` (use the `raw_txt` one):
`https://gist.githubusercontent.com/<user>/<gist-id>/raw/usage.txt`
That URL has no commit sha, so it always serves the latest revision (the CDN can lag a few minutes).
Anyone with the URL can read it. It contains token counts only.

## Recipe 1: "Claude Usage" shortcut
1. Open **Shortcuts** > **Shortcuts** tab > **+** (New Shortcut).
2. Add action **Get Contents of URL**. Paste the raw `usage.txt` URL. Leave Method = **GET**.
3. Add action **Show Notification**. Set the body to the magic variable **Contents of URL**.
   Tap **Show More** and set the title to `Claude usage`.
4. Tap the name at the top > **Rename** > `Claude Usage` > Done.
5. Test it by tapping the shortcut once. You should see a banner with 4 lines, for example
   `Today 48.2M tok / 1 sess`. The first run asks to allow access to gist.githubusercontent.com: tap **Allow**.

## Recipe 1b: run it automatically
iOS has no "every N minutes" trigger, so add one automation per time of day.
1. Shortcuts > **Automation** tab > **+** > **Time of Day** (Personal automation).
2. Pick a time, e.g. **9:00**, Repeat **Daily**. Choose **Run Immediately**.
   Turn **Notify When Run** off. On older iOS, turn **Ask Before Running** off.
3. Next > select **Claude Usage** > Done.
4. Repeat for **13:00**, **18:00** and **22:00** (or every 30 min if you want, one automation each).

## Make the notification reach the watch
- iOS **Settings > Notifications > Shortcuts**: Allow Notifications **on** (Banners + Notification Center).
- **NoiseFit** app > device/watch settings > **Notifications** (message reminders) > enable app
  notifications and turn on **Shortcuts** in the app list (may be under "Other apps"). Keep NoiseFit
  running in the background and the watch connected.
- Focus / Do Not Disturb silences mirroring. Allow Shortcuts in the Focus if needed.

## Recipe 2 (optional): "Ask Claude" shortcut
Your API key stays on the phone, inside this one shortcut. It is never sent to the PC or the gist.
1. New Shortcut. Add **Text** action and paste your Anthropic API key (`sk-ant-...`).
   Rename the variable to `APIKey` (tap the action > Rename) or use it as the magic variable **Text**.
2. Add **Ask for Input** (Text, prompt "Ask Claude"), or a second **Text** action with a fixed prompt
   such as `One-line motivational dev tip`.
3. Add **Get Contents of URL**: URL `https://api.anthropic.com/v1/messages`, tap **Show More**:
   - Method: **POST**
   - Headers: `x-api-key` = APIKey variable; `anthropic-version` = `2023-06-01`;
     `content-type` = `application/json`
   - Request Body: **JSON**. Add fields: `model` (Text) = `claude-sonnet-5-5`;
     `max_tokens` (Number) = `200`; `messages` (Array) containing one Dictionary with
     `role` (Text) = `user` and `content` (Text) = Provided Input (or your fixed prompt).
   The body sent is: `{"model":"claude-sonnet-5-5","max_tokens":200,"messages":[{"role":"user","content":"..."}]}`
4. Add **Get Dictionary Value**: Get **Value** for key `content.0.text` in Contents of URL.
5. Add **Show Notification** with the Dictionary Value as body, title `Claude`.
6. Name it `Ask Claude`. Run it once to test. Errors show as an empty or "error" notification:
   check the key, and that the account has API credit.
