# Feature design: "Claude on the wrist" for the ColorFit Pro 6 Max

> **Decision 2026-10-31 (overrides the tiers below):** no app on the iPhone, nothing that expires, the Claude usage
> entry on the watch must keep working permanently. Therefore the data path is stock NoiseFit only:
> (1) **Calendar channel, persistent:** PC → `usage.ics` on the gist → iPhone subscribed calendar (built-in) →
> NoiseFit calendar sync → the watch's Calendar app shows "Claude …" entries (`scripts/publish_usage.py`,
> `docs/ios-calendar-recipe.md`). (2) **Notification channel, instant:** iOS Shortcuts → NoiseFit mirror
> (`docs/ios-shortcut-recipe.md`). The iOS bridge app (`ios/ClaudeWrist`, Tier 1) is parked. The applet track
> (`docs/applets.md`) continues as firmware-level reverse engineering for a watch-resident program.

Goal (Rohan, 2026-10-31): press the right button → a menu/feature list we control, with a **Claude** entry that shows
usage of his Claude sessions. Watch lives next to the **phone** (internet), not the laptop.

## Topology

- Watch has no internet; one BLE central at a time. The connected phone app owns the channel (NoiseFit today).
- Usage numbers originate on the PC (Claude Code logs → `scripts/claude_usage.py`). They reach the phone via a push
  service or a tiny HTTP endpoint, then the watch via BLE.

## Tier 0 — works without any protocol work (ride on NoiseFit)

1. **Usage on the wrist as a notification**: PC `claude_usage.py --short` → POST to an ntfy.sh topic → ntfy app on the
   phone → NoiseFit notification mirroring → watch. Schedule with Task Scheduler every N minutes or on demand.
   Phone setup: install ntfy, subscribe to the topic, allow ntfy in NoiseFit's notification app list.
2. **Claude icon on the watch**: NoiseFit "photo dial" / custom dial → use a Claude logo image as the face.
3. **Right-button menu order**: NoiseFit's device settings (app layout). Order/hide only; the app set is fixed.

## Tier 1 — needs the Creek frame format (header/CRC/cmdIds), then our own phone bridge app

Protocol pieces already identified in `docs/creek.proto`:

| Need | Message (creek.proto) | Notes |
|---|---|---|
| First read | `protocol_device_info` L758 | platform (JX_3085*), shape, `size_info{width,height}` L694, bind methods L974+, battery. No MTU field. |
| Menu order | `protocol_app_list_operate` L338: `operate=SET`, `repeated app_list list` | order = list order; omit = hidden; `enum app_list` L974-1014, 39 values; reply L312 has `support_show_num`. Cannot add a new app. |
| Quick cards | `protocol_quick_card_operate` L589, `quick_card_type` L1630 (26 values) | swipe cards order. |
| Text push | `protocol_message_notify_data` L2968: `contact_text`, `msg_content`, `app_name`, `app_id`, `msg_id`, `remind_type` (L1364) | "Claude usage: X tok today". Register name via `protocol_message_appid_name_operate` L2952. |
| Persistent text slot | `protocol_weather_detail_data_item.city_name` L4563 (bytes) | shows on weather card/face. |
| Chat-style display | `protocol_voice_assistant_result_operate` L274 (`answer_content`, `talk_name`) + `_status_operate` L285 (`NEW_TALK`) | the on-watch assistant; unknown whether the watch accepts an unsolicited reply. |
| Dial switch | `protocol_watch_dial_plate_operate` L4468 (SET/DELETE, `dial_name`, `dial_list_sort`), `dial_type` L1100 | dial file bytes go over a bulk channel **not described in the proto** (multifile enum L1541 has no DIAL). |

Dial package format (from `assets/video/firmware/dial.json`): `frame_version`, `dial_version`, `resolution_ratio "480x480"`,
`platform "ats3085s"`, `item[]` widgets (`animal` image/animation, `text` with `font` digit strips, `array` week images),
`fade_item[]` for AOD, `file.json` maps image groups → png/jpg. Text widgets bind only to system data (time/day/week), so
"usage" must be rendered as an image or as digits with a custom bitmap font. The json+png → `.bin` compiler
(`template.bin`, Actions `.res` + LZ4) is still unknown; `creek_dial_sdk` in the Dart AOT holds it.

Bridge app options: (a) our own Android app (Flutter/Kotlin, BLE + Creek protocol + usage fetch); (b) add a Creek device
family to Gadgetbridge (notifications/time/weather already there). Either must replace NoiseFit while connected.

## Not possible without custom firmware

A new system app icon in the right-button menu. SoC has secure boot (FCC: BES2700iBP; app says ATS3085), OTA likely
signed, no public dump. To be verified by inspecting a real OTA package for this model.

## Unknowns that gate Tier 1

Frame header, CRC, cmdId map (cloud run 5 / phone HCI capture); dial bulk-transfer channel; dial `.bin` compiler;
text length limits; whether `BIND_NORMAL` works from a non-NoiseFit client.
