# Project brief: "Claude on my wrist" (plain-English version)

Read this first if you are a new collaborator or an AI assistant joining the project.

## What this is

Rohan owns a **Noise ColorFit Pro 6 Max** smartwatch (bought in India) and an iPhone. He wants the watch to show
small pieces of information from his own computer, mainly how much he has been using Claude (his AI coding tool),
and eventually a watch face with a Claude icon. It is a hobby project to learn how a consumer smartwatch talks to
its phone app.

Day to day it now runs on just the watch and the iPhone. A small homemade watch app ("Claude") shows the usage numbers
and a short chat with Claude. Two iPhone Shortcuts feed it: one fetches the usage text and posts a notification, and
one takes a spoken question, asks the Claude app's own Shortcut action (on Rohan's subscription) and posts the
answer. NoiseFit, the stock phone app, mirrors those notifications to the watch. The laptop only builds and installs
the watch app and keeps the usage file up to date. The owner's guide is `docs/claude-watch.md`.

Nothing here targets anyone else's device, account or data. All hardware, accounts and files involved belong to Rohan.

## How a watch like this works

- The watch has Bluetooth only. It has no internet of its own. The phone app (NoiseFit) sends it the time, weather,
  notifications and watch faces, and reads back steps and heart rate.
- The watch is made for Noise by **Creek Wearable** (Shenzhen). Creek publishes an official developer SDK and
  documentation on GitHub (github.com/creekwearable) for apps that want to talk to these watches.

## What we are doing, and what we are not doing

In scope:
- Reading the public documentation and the companion app to understand the message format, the same way
  open-source projects such as Gadgetbridge support off-the-shelf watches.
- Sending the watch the kinds of content it is designed to receive: notifications, watch faces, menu order.
- Using the vendor's official SDK for a small phone app, if we build one.
- Install-free tricks first: iPhone Shortcuts fetch a text file the PC publishes and raise a notification, which the
  phone already mirrors to the watch.

Out of scope, deliberately:
- No custom or modified firmware. No attempt to defeat the chip's secure boot, OTA signing or pairing security.
- No access to Noise's or Creek's servers beyond what the normal app does.
- No use of anyone else's watch, phone or account.

## Where things stand (2026-10-31)

1. **Working today, no installs:** a script on the PC summarises Claude usage and publishes a 4-line text file;
   an iPhone Shortcut shows it as a notification; the watch displays it. (`scripts/claude_usage.py`,
   `scripts/publish_usage.py`, `docs/ios-shortcut-recipe.md`)
2. **Watch faces:** short looping videos and a Times Square clip prepared at the watch's 410×502 size, hosted at
   github.com/rohan-g0re/watch-faces, to be set through NoiseFit's own custom-face feature.
3. **Understanding the protocol:** the message schema and framing used between the app and the watch are
   documented (`docs/creek.proto`, `docs/protocol.md`) and a small Python client exists (`scripts/watch_client.py`).
   The watch only answers an app that has bound to it, so the client is a learning tool for now.
4. **Next, optional:** a small iPhone app on Creek's official SDK (`docs/bridge-app-spec.md`) that keeps the stock
   features and adds a Claude watch face and a "talk to Claude" option through the SDK's own voice watch-face hook.

## Tools used

Claude Code with the REA reverse-engineering toolkit and JADX/blutter for reading the companion app, Python with
bleak for Bluetooth on the PC, ffmpeg/Pillow for video, GitHub for hosting. All analysis was done on copies of the
publicly distributed app and on Rohan's own watch.
