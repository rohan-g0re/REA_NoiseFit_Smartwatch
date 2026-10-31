# Dial samples

`claude_face/<WxH>/firmware/` are generated source packages (Creek layout, copied from Creek's `a12345` sample:
dial_type 1, platform ats3085c): black background with a Claude-orange ring and asterisk, a seven-segment "HH:MM"
time widget (font `time`, 11 glyphs, glyph 10 = `:`), a date widget (font `day`) and an AOD copy of the time
(`Fade/Time`). Two variants: 466x466 (round, what the apps hardcode) and 410x502 (Noise's retail spec).

Regenerate and build (needs `pip install pillow lz4`):

```
python scripts/make_claude_dial.py
python scripts/dial_build.py build samples/dial/claude_face/466x466 -o samples/dial/out/claude_face_466x466.bin --radius 233
python scripts/dial_build.py build samples/dial/claude_face/410x502 -o samples/dial/out/claude_face_410x502.bin
python scripts/dial_build.py inspect samples/dial/out/claude_face_466x466.bin
```

`out/*.bin` are the compiled faces (LZ4 container, docs/dial-format.md). Not yet tried on the watch.
