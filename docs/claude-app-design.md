# `com.claude.usage`: on-watch Claude usage dashboard (data contract + screen design)

This is the hand-off spec for whoever writes the on-watch app. The PC side already exists:

| Piece | File | What it does |
|---|---|---|
| Aggregation | `scripts/claude_usage.py` | scans `~/.claude/projects/**/*.jsonl`, de-duplicates per message id |
| Payload | `scripts/usage_payload.py` | reshapes that into the compact schema v1 below (`--print`, `--selftest`) |
| Push | `scripts/push_usage_watch.py` | BLE connect to `AA:BB:CC:DD:EE:FF`, link-up, sends one app message, disconnects |
| Schedule | `scripts/install_usage_task.ps1` | Windows task `REA_Watch_push_usage`, runs the push every 15 min |

Target device: Noise ColorFit Pro 6 Max (DFUTURE / RT-Thread PersimWear, embedded CPython 3.11.5). The screen is
**410 x 502 px**, a rounded rectangle with **corner radius 115 px**, and images use the `etc2` format. How the app is
packaged and installed is covered in `docs/app-package.md` and `scripts/app_build.py`. The on-watch UI API is still
`[?]` until a built-in `app.prc` has been pulled, so this doc describes the layout in toolkit-neutral terms
(pixel boxes, font sizes, colours) that map directly onto LVGL objects.

---

## 1. Transport (what reaches the app)

The PC calls `Session.app_message("com.claude.usage", 30001, payload, want_reply=False)`
(`scripts/dfuture_client.py`). That goes over the uRPC svc `msg_recv_ubjson` (`docs/dfuture-protocol.md` §7.2), and
the watch hands the app this **JSON text**:

```json
{"intent": 30001, "data": { ...payload v1... }, "taskId": -1}
```

| Item | Value |
|---|---|
| App id | `com.claude.usage` (must match `app.json` `id`) |
| Intent | **30001 = `USAGE_UPDATE`**, PC → watch. It is a project-private value, not in NoiseFit's `MsgIntentEnum` (§7.5 has no 30001), and an intent is only ever read by the app it is addressed to |
| Reserved | 30002 = `USAGE_REQUEST`, watch → PC "please refresh". Not implemented on the PC yet; do not depend on it |
| taskId | `-1` = fire-and-forget (the default). With `push_usage_watch.py --want-reply`, a positive taskId is sent and the PC waits 6 s for the app to answer (§4.4) |
| Size | about 300 bytes of payload, about 380 bytes of wire text. Always a single chunk (chunk = block_size − 196 = 19 811 at the live block_size of 20 007). Hard ceiling 2 048 bytes |
| Delivery ack | the firmware answers the PC with 205 once it has accepted the message. That is the PC's only success signal unless `--want-reply` is used |

**Unknown `[?]`:** what the firmware does with a message for an app that is not running (drop it, queue it, or start
the app). The app must therefore be correct when it starts from persisted state alone (§4). Test this on hardware:
close the app, run a push, open the app, and see whether it shows the new `ts`.

---

## 2. Payload schema v1

Real example (from `python -I scripts/usage_payload.py --print`, 2026-10-31):

```json
{"v":1,"ts":1793486103,"day":20261031,"act":1,
 "today":{"tok":154459232,"in":3694,"out":622050,"cache":153833488,"sess":1},
 "week":{"tok":1265148338,"sess":6,"days":[0,0,500352195,558208590,14475017,37653304,154459232]},
 "month":{"tok":4353325709},"model":"fable-5.1","s":"Today 154M tok 1s | 7d 1.3B"}
```

| Key | Type | Meaning |
|---|---|---|
| `v` | int | schema version, `1` |
| `ts` | int | unix seconds (UTC) when the PC built the payload. This is the clock used for staleness |
| `day` | int | the PC's **local** date `YYYYMMDD` that `today` refers to |
| `act` | 0/1 | 1 if a Claude Code log was written in the 10 minutes before `ts` (a session is active) |
| `today.tok` | int | total tokens today = `in + out + cache` |
| `today.in` | int | uncached input tokens |
| `today.out` | int | output tokens |
| `today.cache` | int | cache-creation + cache-read input tokens (usually more than 95 % of `tok`) |
| `today.sess` | int | distinct sessions with activity today |
| `today.cost_cents` | int, **optional** | estimated USD cents today. Present only when the PC runs with `--prices FILE`. Absent = hide the cost |
| `week.tok` | int | tokens over the last 7 local days, today included |
| `week.sess` | int | distinct sessions over the last 7 days |
| `week.days` | int[7], **optional** | per-day tokens, **oldest first, last element = today**. `sum(days) == week.tok` |
| `month.tok` | int | calendar month to date (local) |
| `model` | str ≤ 16 | top model by tokens today (else this week), shortened: `opus-5.5`, `fable-5.1`, `sonnet-4.5`; `?` if none |
| `s` | str ≤ 40 | one-line plain-text summary, for a minimal or fallback display |

Rules for the app:
- **Integers can exceed 2^31.** `month.tok` is already 4.35e9. Parse with Python `json` (arbitrary-precision int).
  Never store them in an int32 C field.
- **Ignore unknown keys** at every level. Future v1 additions are additive only. A breaking change bumps `v`. When
  `v > 1`, render the fields that are present and add a small "update app" hint.
- **Reject** the message (keep the old state, do not persist) if `v` is missing, `ts`, `today.tok` or `week.tok` is
  missing or not an int, or `data` is not an object. All other fields are optional for rendering: show `—` when one
  is missing.
- **Ignore out-of-order messages:** if `ts` is lower than the persisted `ts`, drop the message.

### 2.1 Number formatting (same as `claude_usage.human`)

| Range | Format | Examples |
|---|---|---|
| < 1 000 | integer | `0`, `742` |
| ≥ 1e3 / 1e6 / 1e9 | suffix `k` / `M` / `B` | |
| value/divisor < 100 | one decimal, trailing `.0` removed | `12.3k`, `1.3B`, `4M` |
| value/divisor ≥ 100 | integer, truncated | `154M`, `622k` |

Cost: `cost_cents` → `$` + cents/100 with 2 decimals below $100 (`$2.94`), integer dollars from $100 up (`$143`).

---

## 3. Update cadence and staleness

- The PC pushes **every 15 minutes** while the owner is logged on (`REA_Watch_push_usage`), and on demand with
  `python -I scripts/push_usage_watch.py`. Each push holds the BLE link for about 5–10 s.
- Each push makes 3 attempts (10 s scan each, 20 s apart). If the watch is asleep, out of range, or another process
  holds the link, the push is skipped until the next 15-minute run. **Gaps of hours are normal** (PC asleep, owner
  away). The app must never assume a regular interval.

`age = watch_now_utc − ts` (seconds). `watch_now` comes from the watch clock, which NoiseFit or `timesync` keeps in sync.

| State | Condition | What the screen shows |
|---|---|---|
| **Empty** | no payload has ever been persisted | centre text "Waiting for PC" (28 px, secondary) and below it "run push_usage_watch.py" (20 px, dim). No numbers |
| **Fresh** | age < 20 min | normal colours. Footer "updated 3m ago". Live dot on if `act == 1` |
| **Late** | 20 min ≤ age < 2 h | normal numbers. Footer text in amber: "updated 47m ago". Live dot off |
| **Stale** | age ≥ 2 h | every number drawn in the secondary colour (dimmed). Footer in amber: "PC offline · 5h ago" (`Nd ago` beyond 48 h). Live dot off |
| **New day** | the watch's local date ≠ `day` | the big number becomes `—`, its caption becomes "no data today · last 154M", and the week bars keep their last values (still labelled by `day`). Footer as for Late/Stale |
| **Clock unknown** | the watch year is below 2025, or age < −300 s | footer "updated —". Treat as Fresh for colours |

Age text: `<1m` → "just now". Under 60 min → `Nm`. Under 48 h → `Nh`. After that → `Nd`. Recompute the age once per
minute **only while the screen is on**. Run no timers while the screen is off.

---

## 4. What the app persists (last-known values when the PC is away)

### 4.1 File
Persist the **last accepted payload verbatim** plus the time it was received:

```json
{"rx": 1793486110, "p": { ...payload v1 exactly as received... }}
```

- Location: the app's own data directory. The installer creates a per-app data store (`user_app_install` ret 11
  "app data store dir creation failed", `docs/app-package.md` §1), but its path is `[?]`. Until it is confirmed, use
  `/user/apps/com.claude.usage/last.json` (or the documented data-dir API, if the pulled `app.prc` reveals one).
- Size: under 1 KB. **Write atomically**: write `last.json.tmp`, then rename it over `last.json`. Flash wear is
  negligible (at most 96 writes a day).
- `rx` = watch clock at receipt. It is only used when the watch clock is unknown.

### 4.2 Lifecycle
1. **Start:** read `last.json`. If it is missing or does not parse, go to the Empty state. Otherwise render from `p`
   using the §3 rules. Never block startup on BLE.
2. **On message** (`intent == 30001`): validate (§2) → compare `ts` with the persisted `ts` (drop if older) →
   persist → redraw (no animation needed; a 150 ms cross-fade on the big number at most).
3. **Other intents:** ignore them silently.
4. **No network or BLE calls from the app.** It is purely a receiver and display.

### 4.3 Battery
Use a black background and no constant animation. The live dot is static (not pulsing). Redraw only when a message
arrives, when the 60 s age tick fires while the screen is on, and on screen-on.

### 4.4 Optional reply (only when `taskId != -1`)
Send back through the watch → phone app-message path (`docs/dfuture-protocol.md` §7.3, the same envelope NoiseFit
apps use for their replies; the exact on-watch send API is `[?]`):

```json
{"intent": 30001, "data": {"ok": 1, "v": 1, "ts": <ts that was accepted>}, "taskId": <same taskId>}
```

Use `"ok": 0, "err": "<short reason>"` when the message was rejected. The PC logs whatever comes back.

---

## 5. Screen design (410 x 502, one screen, no scrolling)

### 5.1 Safe area
With a 115 px corner radius, the usable inset at distance `d` from the top or bottom edge (for `d < 115`) is
`115 − sqrt(115² − (115 − d)²)`. That gives about 28 px at d = 40 and about 35 px at d = 32 (footer baseline). Keep
40 px top and bottom margins, 24 px side margins in the middle band, and centre the top and bottom rows.

### 5.2 Mock (1 character ≈ 10 px wide; rows not to scale)

```
   .--------------------------------------.         y
  /                                        \
 |            CLAUDE  ·  TODAY   ●          |      40-72   header 24px, secondary; ● = live dot (accent)
 |                                          |
 |                 154M                     |      96-196  big number 96px bold, primary
 |               tokens today               |     200-228  caption 22px, secondary
 |                                          |
 |   +----------+ +----------+ +----------+ |     250-318  three tiles, ~104x68, gap 10
 |   | SESS     | | 7 DAYS   | | MONTH    | |              label 18px secondary
 |   |    1     | |   1.3B   | |   4.4B   | |              value 32px primary
 |   +----------+ +----------+ +----------+ |
 |                                          |
 |               #    #                     |     340-410  7 bars, 36 wide, gap 12, max height 70
 |               #    #                     |              (example days = the payload above)
 |               #    #              @      |              today's bar = accent (@), others = bar grey
 |     _    _    #    #    _    _    @      |              (zero = 2px stub)
 |     S    M    T    W    T    F    S      |     416-436  day initials 18px, dim; today's in accent
 |                                          |
 |       updated 3m ago · fable-5.1         |     452-476  footer 22px, secondary (amber when Late/Stale)
  \                                        /
   '--------------------------------------'
```

### 5.3 Exact boxes (x, y, w, h in px; all text centred in its box unless noted)

| Element | Box | Font | Colour | Content |
|---|---|---|---|---|
| Header | 60, 40, 290, 32 | 24 px medium, letter-spacing +2 | secondary | `CLAUDE · TODAY` |
| Live dot | 330, 50, 12, 12 (circle) | — | accent | shown only when Fresh and `act == 1` |
| Big number | 24, 96, 362, 100 | 96 px bold, tabular digits | primary (secondary when Stale) | `human(today.tok)`, or `—` (New day) |
| Caption | 24, 200, 362, 28 | 22 px | secondary | `tokens today`, or `no data today · last 154M` |
| Tile 1 | 40, 250, 103, 68 | label 18 px / value 32 px | tile bg, label secondary, value primary | `SESS` / `today.sess` |
| Tile 2 | 153, 250, 104, 68 | same | same | `7 DAYS` / `human(week.tok)` |
| Tile 3 | 267, 250, 103, 68 | same | same | `MONTH` / `human(month.tok)`, or `$2.94` with label `COST` when `cost_cents` is present |
| Week bars | x0 = 43, y 340–410, 7 x (36 w + 12 gap) | — | bar grey; today = accent | bar height = `round(70 * days[i] / max(days))`, min 2 px. Hidden when `days` is absent |
| Day initials | under each bar, y 416, h 20 | 18 px | dim; today's = accent | weekday letter of `day − (6 − i)` |
| Footer | 40, 452, 330, 24 | 22 px | secondary / amber | `updated 3m ago · <model>` (see §3) |

Tile corner radius 16. Bar top corner radius 6. If the font has no 96 px size, use the largest available (≥ 72 px)
and keep the box.

### 5.4 Palette (dark, OLED-friendly)

| Token | Hex | Use |
|---|---|---|
| background | `#000000` | whole screen (pixels off) |
| primary | `#FFFFFF` | big number, tile values |
| secondary | `#9A9A9A` | header, captions, labels, footer, dimmed numbers |
| dim | `#5A5A5A` | day initials, hints |
| tile bg | `#161616` | tile fill |
| bar grey | `#3A3A3A` | non-today bars |
| accent | `#D97757` | live dot, today's bar and initial |
| amber | `#E0A040` | Late/Stale footer |

Minimum text size 18 px. Everything that must be read at a glance (the big number and the tile values) is 32 px or
larger.

### 5.5 Minimal first version (if the UI toolkit is still being figured out)
Render only `s` as a single centred 28 px label, with the age line under it. Persistence and the staleness rules
still apply. Moving up to §5.3 later needs no change on the PC side.

---

## 6. Test fixtures for the app (no PC needed)

Build these from `python -I scripts/usage_payload.py --print` output by editing `ts` and `day`:

1. Fresh: `ts = now − 120`, `act = 1` → normal screen, live dot on.
2. Late: `ts = now − 47*60` → amber "updated 47m ago".
3. Stale: `ts = now − 5*3600` → dimmed numbers, "PC offline · 5h ago".
4. New day: `day` = yesterday → big `—`, caption "no data today · last …".
5. Huge numbers: `month.tok = 12345678901` → `12.3B`, with no overflow.
6. Unknown keys plus `v = 2` → still renders, shows the "update app" hint.
7. Older `ts` than persisted → ignored, file unchanged.
8. Malformed (`today.tok = "x"`) → ignored, the previous screen stays.
9. No `last.json` → Empty state.

PC-side check before any live test: `python scripts/usage_payload.py --selftest` and
`python scripts/push_usage_watch.py --dry-run` (prints the exact wire text, no BLE).
