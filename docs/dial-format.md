# Creek watch-face (dial) package format

Recovered in cloud session 7 (2026-10-31) from **Fitbeing 2.8.10** (`com.watchic.app`, Creek's reference app, Dart 3.9.2
AOT) with blutter, from the arm64 JNI libraries of Fitbeing and NoiseFit 5.4.8, and from Creek's public sample
packages. Reference implementation: `scripts/dial_build.py` (build / inspect / selftest).

Tags: **[C]** = seen in code (asm address given), **[I]** = inference, **[?]** = open.
Addresses are `libapp.so` VAs as printed by blutter unless a library is named.

## 0. Pipeline in one paragraph

Neither app compiles dials in Java. NoiseFit and Fitbeing forward `parseDial` / `encodeDial` (and the photo / video
variants) over the Flutter channel `com.watchic.app/sdk` to the Dart package **`creek_dial_sdk`**, which returns the
finished `.bin` as bytes [C]. The phone then sends it with the Creek file layer, `upload("<name>.bin", bytes)`
(docs/protocol.md §3b), and manages it with `protocol_watch_dial_plate_operate` [C]. NoiseFit always passes
`width=466, height=466, radius=233, platform=JX_3085C_PLATFORM` [C, `noisefit_creek/.../CreekUpdateDeviceUnitsHandler`].
The Dart writer is `DialTool.encode` @0x2a5f158; for `JX_3085E_PLATFORM` only, `DialTool.encodeActRes` @0x2a75414 with
pixels from Actions' native `ResBuilder` (§6).

`DialPlatform` [C objs.txt]: 0 = JX_3085C, 1 = JX_3085L, **2 = JX_3085E** (ActRes path), 3 = JX_3085S. The app takes it
from the device-info reply (`DialPlatform.values[deviceInfo.platform]`, dial_base.controller @0x2a5bc20) [C].

## 1. Source package

```
<pkg>/firmware/dial.json            layout + header fields (embedded verbatim)
<pkg>/firmware/file.json            image groups (embedded verbatim)
<pkg>/firmware/preview_0565.bmp     preview shown in the watch's face picker
<pkg>/firmware/background_0565.bmp  usually referenced by an "icon"/"background" widget
<pkg>/firmware/<Group>/<Group>_<n>_8888.png   glyph strips, arrays, animation frames
<pkg>/firmware/Fade/<Group>/...     AOD ("fade_item") copies
<pkg>/firmware/app_preview.png      phone-only, skipped
<pkg>/app/app.json, app/image/...   phone-side editor data (colour / clock-position choices), not compiled
```

`FileTool.dialFileList` walks `<pkg>/firmware` recursively, files only, and skips any path containing `.DS_Store`,
`.lz4` or `app_preview.png` [C file_tool 0x2a74188..0x2a74490]. Table names are **basenames**, so subfolders are only
for humans; names must be unique after truncation to 30 bytes (the app does not check; one Creek sample,
`func6_pink`, has a duplicate `Date_10_8888.png`).

## 2. Container (`DialTool.encode`, all integers little-endian)

| Off | Size | Field | Source |
|---|---|---|---|
| 0 | 30 | face name, UTF-8, truncated to 30, zero-padded (no terminator if 30 long) | dial.json `name` [C `ByteArray.char` 0x2a73014] |
| 30 | 4 | magic `21 43 A5 5A` | `[pp+0xdc2f8]` [C] |
| 34 | 1 | `dial_type` u8 | dial.json [C 0x2a5fa00] |
| 35 | 2 | `dial_version` u16 | dial.json [C 0x2a5fa90] |
| 37 | 2 | N = number of table entries u16 | file count [C 0x2a5fb24] |
| 39 | 1 | compression: **4 = LZ4**, 0 = none (`encodeActRes`) | `ImageCompressionType.value` [C 0x2a5fb9c] |
| 40 | 4 | CRC-32 of bytes 44..EOF, u32 | `CrcCheck.calculateUint8List` [C 0x2a60fe0] |
| 44 | 38·N | table: name[30] (same `char30`) + u32 **absolute** offset + u32 length | [C 0x2a5ffc0, 0x2a60eb8] |
| 44+38N | … | payloads, back to back, no padding, in table order | [C 0x2a60fb0] |

- **Order** [C 0x2a5f454..0x2a5f6b4]: `dial.json` first, `file.json` second, other `*.json` next, then every other file
  in `Directory.list` order (unsorted, filesystem-dependent; offsets are explicit so the order should not matter [I]).
  `dial_build.py` sorts by path for reproducible output.
- **JSON entries** are the raw file bytes, unmodified [C `FileTool.bytesFromJson` 0x2a72fec].
- **Image entries**: §3. A file with no recognised suffix (e.g. `.mp4`) gets a 0-length entry [C 0x2a60c38].
- **CRC** [C 0x2a61170]: nibble-table CRC-32, table `[pp+0xdc390]` = `0, 0x1db71064, 0x3b6e20c8, …` (reflected poly
  0xEDB88320), init 0xFFFFFFFF, xorout 0xFFFFFFFF = zlib `crc32`. Vectors: `"123456789"` → `CBF43926`,
  `bytes(range(256))` → `29058C73`. The 40-byte header is **not** covered.
- First data offset = 44 + 38·N [C 0x2a5ff54].
- `size`, `resolution_ratio`, `platform`, `frame_version`, `preview`, `enable_pic_compress`, `describe_name`, `sn_*`,
  `app_preview`, `screed_preview` (sic) are parsed by `DialJsonHeadModel.fromJson` 0x2a73118 but **not written to the
  header** [C]; they reach the watch only inside the embedded dial.json. `enable_pic_compress` does not switch the
  container's compression (the byte is the constant 4 in `encode`) [C 0x2a5f298].

## 3. Image entries (`creek_dial_sdk/image/image_tool.dart`)

Every image entry = **4-byte header + payload**, no trailer, no padding [C].

### 3a. Header (`ImageTool._encodeImageHeader` @0x2a61f78) [C]

```
b[0] = format code
v    = (height << 13) | (width << 2)
b[1] = v & 0xFF ; b[2] = (v >> 8) & 0xFF ; b[3] = (v >> 16) & 0xFF
```

As one u32 LE: `code | width << 10 | height << 21` — the LVGL v8 `lv_img_header_t` bitfield (`cf:5, always_zero:3,
reserved:2, w:11, h:11`) [I: same layout, LVGL is Actions' GUI]. 466×466 RGB565 → `04 48 47 3A`. The header carries
no compression flag: LZ4 is signalled only by container byte 39 [C].

### 3b. Format selection (by file name, `String.contains`, this order) [C 0x2a60504..0x2a60be4]

| Name contains | Format | Code | Payload |
|---|---|---|---|
| `_8888.` | ARGB8888 | 0x18 | per pixel **B, G, R, A**; straight alpha; A = 255 if the decoded image has no alpha channel [C 0x2a69c3c] |
| `_0888.` | RGB888 | 0x0C | per pixel **B, G, R** [C 0x2a69744] |
| `_0008.` | INDEX8 | 0x0A | output of native `creek_index_convert.convertImageToIndex8` (`<name>.res`), never compressed; palette padded to 1024 bytes then 8-bit indices [I from libindexconvert; not ported] |
| `_0565.` + `.jpg/.jpeg` | JPEG | 0x07 | original file bytes verbatim, never compressed; w/h from decoding [C 0x2a68fc4] |
| `_0565.` (other) | RGB565 | 0x04 | u16 LE `((r&0xF8)<<8) | ((g&0xFC)<<3) | (b>>3)`; alpha dropped; truncation, no dither [C 0x2a61b44] |

Pixels are row-major, top-down, no stride padding; images are decoded with `package:image` [C].

### 3c. Compression [C]

For RGB565 / RGB888 / ARGB8888 with compression type LZ4 (always, in `encode`): payload =
`package:lz4 defaultCompress(raw)` = `LZ4_compress_default(src, dst, len, LZ4_compressBound(len))` from
`libXClz4.so` (lz4.dart 0x2a61330, binding name `"LZ4_compress_default"`, library `"libXClz4.so"`) → a **raw LZ4 block**:
no frame header, no size prefix. The decoder must know `w·h·bpp` from the image header. Python:
`lz4.block.compress(raw, mode="default", store_size=False)`. `libXClz4.so` contains the version string `1.9.4`, and
python-lz4 4.4.5 bundles LZ4 1.9.4 too, so the output bytes should match [I: deterministic same-version algorithm;
any valid LZ4 block decodes identically on the watch anyway].

### 3d. Pre-processing done by the app [C, details I]

Before encoding, files whose name contains `background` or starts with `preview` (not `.mp4`) go through
`ImageTool.copyCrop` @0x2a6a1a0: native `image_clipper.clipImage(path, cornerRadius=<radius>)` (rounded corners), then
every pixel is composited over **black**, then written back as BMP. For `background*` the app passes the face
width/height too. JPEG backgrounds are restored to their original bytes afterwards. `dial_build.py --radius R`
reproduces this (mask + flatten); without it, alpha is simply flattened onto black.

## 4. dial.json → watch behaviour

Only `name`, `dial_type`, `dial_version` are lifted into the header. Everything else is interpreted **by the watch
firmware** from the embedded dial.json; the app does not translate widgets into binary records [C: no widget
serialisation in `encode`]. Schema as used by Creek's samples (CreekSDK `Example/*.zip`, androidSDKDemo `a12345.zip`):

- top level: `frame_version`, `dial_version`, `name`, `preview`, `dial_type`, `resolution_ratio` (`"466x466"`,
  `"368x448"`, `"480x480"`), `platform` (`ats3085c`, `ats3085s`), `size`, `describe_name`, `enable_pic_compress`,
  `app_preview`, `item[]`, `fade_item[]` (AOD).
- `dial_type` (CreekDeveloperGuide): 1 GENERAL, 2 PHOTO, 3 WALLPAPER, 4 CUSTOM, 5 GENERAL_AOD, 6 AOD; samples also use 9
  (video).
- widgets (`DialModifyItem` keys [C]: `widget, type, serial_number, x, y, w, h, radius, centerx, centery, rotation,
  color, file, picture, position_list, color_list`; samples add `fontnum, font, count, array_img, anim_img, frame,
  duration, repeat_count, enable_font, min_numwidth, unit_count, align`):
  - `icon` `type:"background"` with `picture` = file name;
  - `text` with `type` `time`/`day`/... and `font:"<Group>"` → images `<Group>_<i>_<fmt>.<ext>`, `fontnum` glyphs
    (time uses 11: digits 0-9 + `:` at index 10, `min_numwidth:5` = "HH:MM") [I from samples];
  - `array` with `count` and `array_img` (e.g. week names 0..6);
  - `animal` frame animations `anim_img:"Ani"` + `frame`, `duration`, `repeat_count` (video dial frames
    `Ani_<i>_0565.jpg`).
- file.json `{item:[{name, format}], fade_item:[...]}` names the groups and their source format [C keys, I meaning].
- `PositionType` (photo dial clock position) [C]: none 0, topLeft 1, topCenter 2, topRight 3, centerLeft 4, center 5,
  centerRight 6, bottomLeft 7, bottomCenter 8, bottomRight 9.

## 5. What depends on platform / resolution

- **Container**: identical for JX_3085C/L/S (LZ4). JX_3085E switches to `encodeActRes` (§6) [C].
- **Resolution** is only implicit: image sizes and widget coordinates must match the panel, and `resolution_ratio` is
  stored in dial.json. The app passes w/h only to `copyCrop` [C]. Whether the firmware rejects a mismatching
  `resolution_ratio` is **[?]**.
- **Radius**: 233 for 466×466 (NoiseFit, Creek demo), 60 for Creek's 368×448 demo [C]. For the Pro 6 Max (410×502 per
  Noise, 466×466 per the app's hardcoded call) the value is unknown [?]; the device-info reply (tags 6 platform, 7 shape,
  19 size_info) settles it.
- **Photo dial** uses `encodeDial2` (adds `background2`) on JX_3085S, else `encodeDial1` [C].

## 6. JX_3085E variant (`DialTool.encodeActRes`, documented, pixels not ported)

- Same 40-byte header, but byte 39 = 0. Every JSON and image payload is zero-padded to a multiple of 4 and the padded
  length goes into the table; the table itself is padded to 4; first offset = 44 + align4(38·N) [C 0x2a75414].
  `dial_build.py --compress none --actres-align` reproduces this layout.
- Only `_8888.` and `_0565.` images are accepted. Payload = Dart header (code 0x18 or 4) + bytes of the file returned by
  channel `acts_res`, method `encodeImage{imagePath, imageType:0}` [C 0x2a76388 / 0x2a76628].
- Fitbeing's `ActresPlugin` calls `ResBuilder.addSinglePicture(base, path, {160,160,466,466,20,1,6,1,1,32,32})` and
  returns `base + ".lz4"` [C Java]. In `libcreekActRes.so` (addSinglePicture @0xbfd24) that file is **one "C4ZL" tile
  blob, no RES header**, zero-padded to 4 [C]:
  - 16-byte header: `"C4ZL"`, u16 w, u16 h, u16 tile_w, u16 tile_h, u8 colorFmt, u8 bytes/pixel, u16 tile count;
  - tile table `count × {u32 offset from blob start, u32 size}`; tiles row-major, each `LZ4_compress_HC` level 12;
  - tile size from options 9/10 (32×32 → 1024 px area rule, see ResLZ4 @0xb44a0); if tiles exceed raw size the blob
    becomes `"CWAR"` (raw, no table);
  - option 6 = 6 selects ARGB6666-with-alpha pixels, else RGB565 [C], although Dart writes code 0x18/4 in front [?].
  Not needed unless the device reports JX_3085E.
- The classic Actions `.res`/`.sty` containers (`"RES\x19"` header + 16-byte entries; `.sty` scene/picture records with
  FNV-1 name hashes) are written by `ResBuilder.replacePicture`, which neither app's Creek path uses for dials [C];
  details in the session-7 notes, not needed for Creek dials.

### 6a. Cross-check against Actions' public Zephyr SDK (github.com/lvgl/lv_port_actions_technology) [C, SDK source]

- The SDK's own `.res` reader matches the native writer: header `"RES\x19"` + u16 count + u16 0xC000 + u8 brgb + u8
  version + u16 id_start + 4 bytes (tile_compress, compressed_type 2 = LZ4); 16-byte entries {u32 offset, u16 len,
  u8 type, name[8], u8 len_ext}; picture data = u16 w, u16 h + raw LZ4 block (types 14 RGB565, 15 ARGB8888,
  5 ARGB8565, 43 LVGL index8, 38 JPEG). Verified by parsing the SDK's sample `bt_watch.res`/`.sty`.
- The tile codec header in `framework/display/compression/pic_compress.c` is the same 16-byte layout as §6 (magic
  read as "LZ4C"/"RLEC"/"RAWC" in source = the "C4ZL"/"CELR"/"CWAR" bytes, little-endian u32), 32×32 tiles, LZ4-HC 12.
- `.sty` element ids are FNV-1 32-bit with init 0 (`h = h*0x01000193 ^ c`), same as the native `calc_hash`.
- **There is no JSON/Creek dial loader in the public SDK** (no `fade_item`, `array_img`, `/creek`, `dial.json`): the
  firmware that interprets Creek's container and dial.json is Creek's own closed code. Built-in faces are `.sty` scenes.
  So the Creek container layout (§2) cannot be checked against firmware source; only the device can confirm it.

## 7. Verification status

- Container, CRC, header, image header, suffix dispatch, pixel layouts, LZ4 call: **[C]** from asm, reproduced in
  `dial_build.py`; `selftest` round-trips a synthetic package in all three modes (lz4, none, actres-aligned).
- All 12 Creek sample source packages (CreekSDK + androidSDKDemo) compile and parse back with valid CRCs.
- **No app-built `.bin` was available as an oracle** (none in the APKs, Creek repos or their history; NoiseFit's
  `gui_dial*.bin`/`template.bin` are TopStep `TBUI`, a different watch family). The Dart compiler is AOT code and
  `ResBuilder` is native arm64, so no JDK oracle was possible. Byte identity with the app therefore rests on the asm
  reading plus LZ4 determinism; it is **not** proven against a captured file.
- Not verified on hardware.

## 8. Open questions

1. Does the firmware accept a face whose `resolution_ratio`/image sizes differ from 466×466 (if the panel is really
   410×502)? Read `protocol_device_info` first.
2. Upload name: NoiseFit uses `"<zip name>.bin"`, the Creek guide `"res.bin"`; whether the watch derives the dial name
   from the file name or from header bytes 0..29 [?].
3. LZ4 byte identity with `libXClz4.so` (both LZ4 1.9.4, `LZ4_compress_default`): expected identical, unproven.
4. INDEX8 palette byte order (libindexconvert) and the JX_3085E colour format mismatch (§6).
