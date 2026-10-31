# iOS Calendar feed: Claude usage on the watch (no app)

`python -I scripts/publish_usage.py --every 30` also publishes `usage.ics` to the secret gist.
Get the URL with `python -I scripts/publish_usage.py --print-urls` (the `raw_ics` line):
`https://gist.githubusercontent.com/<user>/<gist-id>/raw/usage.ics`
A plain https URL works; you don't need `webcal://`. Anyone with the URL can read it (token counts only).
The feed holds one timed event for the current half hour ("Claude 103M/1s 7d 1.2B *", with the 4 text lines
as notes), one all-day "Claude today: ..." event, and all-day events for up to 6 earlier days.

## 1. Subscribe on the iPhone
1. **Settings > Calendar > Accounts > Add Account > Other > Add Subscribed Calendar**.
   (iOS 17+: **Settings > Apps > Calendar > Calendar Accounts**.)
2. Paste the raw `usage.ics` URL > **Next**. Leave "Use SSL" on.
3. Description `Claude usage`. Leave "Remove Alarms" as it is (the feed has no alarms) > **Save**.
4. **Settings > Calendar > Accounts > Fetch New Data**: set Fetch to **Every 15 Minutes** (or Hourly).
   iOS refreshes subscribed calendars about hourly whatever you pick. In the Calendar app,
   open **Calendars** and pull down to refresh if you want to force it.
5. Check the Calendar app: today shows the "Claude ..." entries in the "Claude usage" calendar.

## 2. NoiseFit: sync calendar to the watch
- iOS **Settings > Privacy & Security > Calendars > NoiseFit**: allow **Full Access**.
- **NoiseFit** app > your watch > device settings > turn on calendar sync. The menu name varies
  by firmware: **Calendar**, **Schedule** or **Events**. Make sure the "Claude usage" calendar is
  included if it lets you pick calendars.
- Keep NoiseFit running in the background (don't swipe it away) and the watch connected.

## 3. On the watch
Press the right button for the app list > **Calendar**. Today's "Claude ..." entries are there:
the timed one at the top, then the all-day summary. Scroll for earlier days.

## Update latency
Total delay is the sum of three steps: the gist is published every 30 min (plus up to 5 min of raw CDN cache),
iOS fetches roughly hourly, then NoiseFit syncs to the watch on its own schedule.
Expect 30-90 minutes. Each event's UID stays the same and its SEQUENCE goes up, so updates replace
the old entries and don't pile up.

## Notifications vs calendar
Notifications (docs/ios-shortcut-recipe.md) are the **instant** channel. They arrive when the Shortcut
runs, but they disappear once you dismiss them. The calendar is the **persistent** channel: it's always
there to check on the watch, and it keeps a short history, but it lags behind.

## How the sync actually works (from Creek's iOS SDK docs, `ios/system-schedule.md`)

- The SDK call is `calendarConfig(timerMinute:systemCalendarName:isSupport:)`: it reads ONE phone calendar whose
  **name** the app chooses (the Creek demo uses "CREEK"), every `timerMinute` minutes, and writes the events to the
  watch (`protocol_calendar_operate`, `calendar_item` with title/content). The watch must report
  `protocol_function_table.calendar` (field 51) as supported; `schedule_remind` (field 9) is the reminder capability.
- NoiseFit's Android code never calls `calendarConfig`; whether NoiseFit **iOS** does is unknown. Check: iOS Settings →
  NoiseFit → is **Calendars** listed as a permission? and NoiseFit → device settings → any Calendar/Schedule toggle?
  If NoiseFit names the calendar it reads, rename the subscribed calendar to that name (Calendar app → Calendars →
  (i) next to "Claude usage" → name).
- If NoiseFit iOS has no calendar sync at all, this channel is dead on stock NoiseFit; the notification channel still
  works and the watch keeps recent notifications in its message list.
