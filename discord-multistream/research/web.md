# Web research: Discord multi-stream on stock client, AJAZZ StreamDock triggering, Streamer.bot

Researched 2026-11-29. Target machine: stock Discord desktop **1.0.9270** (Electron 44.x, no client mod), Windows 11,
HotSpot "Stream Dock AJAZZ" 3.10.191.0421 with Elgato-compatible `.sdPlugin` support, Streamer.bot installed.

**Method note.** Everything below is either (a) a web source, cited inline, or (b) explicitly-labelled *read-only local
inspection* of the installed clients on this machine. No files outside this report were written, nothing was installed,
no system state was changed. Local facts are marked `[local]` and are reproducible with plain file reads.

## Bottom line (whole task)

- Discord **does** have native multi-stream ("multistream") on desktop and it is still documented; it renders watched
  streams side-by-side in one call view. But it is **one window**, not one window per stream: native "pop out stream"
  reuses a **single** pop-out window, so "every friend in its own window" is **not** a native capability and no
  official Vencord/BetterDiscord plugin provides it.
- Native options already cover (b) grid, (c) hide non-video participants, and (e) per-stream muting/volume — all reachable
  from the stream tile's right-click / "⋯" menu. (d) "hide my own stream" is **not** a native toggle.
- Every community tool that automates this requires a **client mod** (Vencord/BetterDiscord), which this machine does not
  have. Nothing exists as a stock-client external tool. => the tool must drive the stock client externally, and the only
  supported-looking channel is **CDP over `--remote-debugging-port`**.
- CDP attach to stock Discord works in principle, but three concrete blockers must be designed around: single-instance
  lock, `--remote-allow-origins` for browser-origin websocket clients, and stale `DevToolsActivePort` files.
- StreamDock: a `.sdPlugin` is just an HTML/JS page in a CEF webview talking to the host over a local WebSocket. It can
  therefore `fetch()` a local HTTP endpoint. **But** this machine already has simpler built-ins: `system.open`
  (run a path), `system.website` (open a URL), `network.udp` (send a UDP datagram), `system.hotkey`, plus 141 Elgato
  triggers in Streamer.bot. And the active profile actually uses `system.hotkey`, not `system.open` (see §4).
- Streamer.bot can run scripts/C#/HTTP on a hotkey and has an HTTP `DoAction` endpoint, but it **cannot** source Discord
  voice/stream state — its Discord integration is outbound webhook only.

---

## 1. Stock Discord desktop multi-stream capability (late 2026)

### 1.1 Native multistream exists and is documented

Discord's own help article, *Video & Screenshare Updates - Multistream and More!* (published **2021-08-06**, still live,
desktop-only note at the top):

> "With multistream, you'll now have the option to watch multiple streams all at the same time! When you're in a call in
> a server or DM where multiple friends are streaming, press the eyeball icon on the specific friend's stream and
> 'Start watching multiple streams'!"
> "If you press 'Watch Stream' instead of the eyeball icon, you'll switch to focusing on the new stream instead!"

Source: <https://support.discord.com/hc/en-us/articles/360045784891-Video-Screenshare-Updates-Multistream-and-More>

So the two exact affordances are: **eyeball icon on a stream tile → "Start watching multiple streams"** (accumulative) vs.
**"Watch Stream"** (replace focus). The same article says the result is one combined view — "watch all your friends'
streams in one view".

### 1.2 Is it a grid? Yes — the call view lays watched streams out side by side

The article's own wording is "in one view"; community tooling names it a grid explicitly:

- `blacksheep25/AutoJoinStream` lists as a feature "Normal, automatic, **side-by-side grid**, fullscreen, and stream
  pop-out display modes" — i.e. the plugin is switching Discord's *existing* display modes.
  <https://github.com/blacksheep25/AutoJoinStream>
- `skai0o0/discord_stream_switcher` — "A basic application to switch between screens in Discord **stream grid view**".
  <https://github.com/skai0o0/discord_stream_switcher>
- A 2024 Spanish how-to states outright there is no single "watch all" button and you must go through the
  per-stream eyeball path (last updated 2024-11-11) — consistent with a hidden, non-obvious affordance.
  <https://trucoteca.com/como-ver-varias-transmisiones-al-mismo-tiempo-en-discord/>

### 1.3 Pop-out: exactly one stream pop-out window — not one per stream

This is the single most important negative finding for requirement (a).

- Discord community feature request *"Feature request - Ability to view multiple streams on different windows"*
  (**2024-08-18**): "It would be great to be able to pop out two different streams as 2 different windows … Right now we
  can just pop out the stream window entirely with how many ever streams there are. This has been asked for, pretty much
  since Go Live Streaming came out."
  <https://support.discord.com/hc/en-us/community/posts/25751205350551-Feature-request-Ability-to-view-multiple-streams-on-different-windows>
- Vencord plugin request **#1097** *"Pop Out multiple Stream Windows"* (2024-08-30) — "Make it so you can pop out multiple
  stream windows so you can watch them all on fullscreen on multiple screens". **Zero responses**; the
  `Vencord/plugin-requests` repo was **archived by the owner on 2024-09-06** (read-only).
  <https://github.com/Vencord/plugin-requests/issues/1097>
- Vencord request **#985** *"MultiStreamEnhancements"* (2024-08-02) asks for "Can Picture in Picture **multiple** streams",
  autowatch-new-streams, and notes Discord "already (partially) has the first point" (enlarging both tiles).
  <https://github.com/Vencord/plugin-requests/issues/985>
- The one plugin that automates pop-out says: *"Reuses the existing call window and leaves your own stream alone"* —
  i.e. it reuses Discord's single native pop-out, it does not create N windows.
  <https://github.com/komparator147477/auto-stream-popout>

There is also a long-standing bug report that the pop-out window can appear off-screen/behind (2021-09-27) — relevant if
the tool relies on pop-out and then needs to find the window:
<https://support.discord.com/hc/en-us/community/posts/4409648136215-Stream-Pop-out-Missing-Bug>

### 1.4 "Hide non-video participants" — native, yes

From the same official article:

> "If you want to focus only on your friends' streams/video, you can also click the three dot menu in the upper right hand
> and then uncheck the 'Show Non-Video Participant' option! Once you uncheck that option, all participants who are only
> using voice chat (but no video) will be removed from the view!"

Two operational caveats, both documented by users:

- It does not persist between calls — a 2020 request asks for it to be disabled by default because "a user needs to
  manually right click on the screen and uncheck the 'Show non-video participants'" every time:
  <https://support.discord.com/hc/en-us/community/posts/360071820491--Show-non-video-participants-disabled-by-default>
- It is a per-call view toggle, so the tool must re-apply it after every channel switch / call join.

### 1.5 "Hide my own stream" — not native

The official article's "Video/Stream Only View" removes *voice-only* participants; it says nothing about your own tile, and
your own stream/preview remains in the call view. The only implementation found is a BetterDiscord plugin whose whole
purpose is to add it — *"Toggles the visibility of the **self-stream** and non-video participants in Discord's video call
settings. It also re-applies the hidden state when changing voice channels."* (2024-09-08)
<https://github.com/Uneducated-Engineer/BetterDiscord_HideStreamANDnon-VideoParticipants>

=> (c) is native; (d) is not, and needs DOM-level hiding or CSS.

### 1.6 Per-stream audio (mute / volume) — native, per participant

Official article, "Modifying Participant Settings":

> "By right clicking or clicking on the three dot menu in the bottom right corner of each window … you'll be able to:
> **Stop watching a stream** / **Mute a specific user** / **Change a specific user's stream volume**"

That is exactly the separation required by (e): stream audio is a *separate* per-participant volume from voice. A
2026-10-30 Korean troubleshooting post confirms the menu is still there in the current client — right-click **on the shared
video** (not the friend's profile) and you get `Mute` and `Stream Volume`:
<https://dop3n.tistory.com/entry/%EB%94%94%EC%8A%A4%EC%BD%94%EB%93%9C-%ED%99%94%EB%A9%B4%EA%B3%B5%EC%9C%A0-%EC%86%8C%EB%A6%AC-%EC%95%88-%EB%93%A4%EB%A6%B4-%EB%95%8C>

Caveat: the article does not say whether that "Mute" silences only the stream or the user entirely. The unambiguous path for
(e) is **Stream Volume → 0** per displayed participant, leaving voice volume untouched. `Vencord`'s `volumeBooster` README
independently confirms stream volume is a distinct per-target volume that can be pushed past 200 % ("Works on users, bots,
**and streams**!") — <https://github.com/Vendicated/Vencord/blob/main/src/plugins/volumeBooster/README.md>

### 1.7 Picture-in-picture — not native for Go Live

No official PiP for streams in the help docs. Vencord's official `pictureInPicture` plugin is for chat attachments/videos
("Adds picture in picture to videos (next to the Download button)"), not Go Live —
<https://vencord.dev/plugins/PictureInPicture/>. Stream PiP on the stock client is a BetterDiscord plugin
(`denloper/StreamPiP`, hotkey `Ctrl+Shift+P`, always-on-top) — again a client mod: <https://github.com/denloper/StreamPiP>

### 1.8 aria-labels and keyboard shortcuts

- **No official documentation** of aria-labels or keyboard shortcuts for any of these controls; Discord's help centre
  documents only the pointer affordances (eyeball icon, three-dot menus, right-click). Nothing in the Stream Deck / Discord
  docs lists a shortcut for "watch stream", "watch multiple", "pop out" or "show non-video participants".
- Discord's UI strings are **localized**, so any text-based selector is locale-dependent. Discord ships its UI strings in
  the renderer bundle, which `[local]` is **not** present in the installed `resources\app.asar` (4.21 MB containing a single
  3.82 MB `bundle.js` — the desktop *main-process* bundle) nor in
  `modules\discord_desktop_core-1\...\core.asar` (2.00 MB): string searches for `multiple streams`, `Watch Stream`,
  `Show Non-Video`, `Stream Volume`, `Pop Out`, `multistream` return **0 hits in both**. The renderer bundle is fetched at
  runtime, so exact labels/aria attributes must be read from the **live DOM over CDP**, not from disk.

---

## 2. Existing community tools (pop-out all / grid / separate stream audio)

**All of them require a client mod.** There is no stock-client external tool. Repos verified via the GitHub search API on
2026-11-29; star counts are as returned then.

### 2.1 Official Vencord: no multi-stream feature at all

Enumerated `src/plugins` via `https://api.github.com/repos/Vencord/Vencord/contents/src/plugins`; the only stream-adjacent
official plugins are:

| Plugin | What it actually does |
|---|---|
| `biggerStreamPreview` | Larger preview thumbnail of a stream |
| `pictureInPicture` | PiP for **chat videos/attachments**, not Go Live |
| `volumeBooster` | Raises per-user / per-stream volume above 200 % (`README`: "Works on users, bots, and streams!") |
| `streamerModeOnStream` | Toggles streamer mode while *you* are streaming |

No `multistream`, `streamGrid`, `popoutAll`, `streamVolume` plugin. See
<https://github.com/Vencord/Vencord/tree/main/src/plugins> and <https://vencord.dev/plugins>.

### 2.2 Vencord userplugins (unofficial, need a source build)

| Repo | ★ | What it does | Notes |
|---|---|---|---|
| [blacksheep25/AutoJoinStream](https://github.com/blacksheep25/AutoJoinStream) | 2 | Closest match to the whole brief: "Three multi-stream modes: focus newest, watch all, or replace current"; "Normal, automatic, side-by-side grid, fullscreen, and stream pop-out display modes"; "Optional automatic stream maximising and **member-panel hiding**"; "Configurable automatic stream volume **from muted through 200%**"; `/autostream` commands; priority + allow/block lists | Requires Vencord **source build** (`src/userplugins/autoJoinStream`, `pnpm build`, `pnpm inject`) |
| [komparator147477/auto-stream-popout](https://github.com/komparator147477/auto-stream-popout) | 0 | "Automatically opens streams you watch in Discord's native pop-out window. Reuses the existing call window and leaves your own stream alone." | Vencord source build |
| [msftMyt/StreamCropper](https://github.com/msftMyt/StreamCropper) | 0 | Crops ultrawide/multi-monitor screen shares at the MediaStream source | BetterDiscord |
| [MrTopQ/customStream-Vencord](https://github.com/MrTopQ/customStream-Vencord) | 17 | Replaces the stream preview | Vencord |
| [Overocai/CustomStreamPreview](https://github.com/Overocai/CustomStreamPreview) | 4 | Blocks Discord's stream thumbnail capture, optional custom image | Vencord/Equicord |
| [naystie/vc-streamZoomFill](https://github.com/naystie/vc-streamZoomFill) | 2 | Zoom/fill streams in voice chat | Vencord |
| [max2fly/DiscordStreamArchiver](https://github.com/max2fly/DiscordStreamArchiver) | 2 | Archives live streams | Vencord |
| [0x00-sys/streamBitrateBooster](https://github.com/0x00-sys/streamBitrateBooster) | 7 | Forces bitrate/res/fps/codec | Vencord |
| [arakirae/StreamQuality](https://github.com/arakirae/StreamQuality) | 2 | Keeps chosen share quality | Vencord |

### 2.3 BetterDiscord

| Repo | ★ | What it does |
|---|---|---|
| [Uneducated-Engineer/BetterDiscord_HideStreamANDnon-VideoParticipants](https://github.com/Uneducated-Engineer/BetterDiscord_HideStreamANDnon-VideoParticipants) | — | Toggles visibility of **self-stream** and **non-video participants**, re-applies on channel change → covers (c)+(d) |
| [denloper/StreamPiP](https://github.com/denloper/StreamPiP) | 0 | PiP for screen shares, always-on-top, `Ctrl+Shift+P`, separate hidden player so it doesn't freeze |
| [pmcintyre3/DragAndDropVideoStreams](https://github.com/pmcintyre3/DragAndDropVideoStreams) | 1 | Rearranges videos/streams in the voice-chat view → drag-and-drop grid layout |

### 2.4 Stream-Deck-bridge precedent (relevant to (f), different platform)

[ArcticTechy/Discord-Plugin-Vencord-Bridge](https://github.com/ArcticTechy/Discord-Plugin-Vencord-Bridge) (2★) drives
mute/deafen/camera/Go Live from OpenDeck via a **local WebSocket bridge at `ws://127.0.0.1:3847`** with a ~2 s heartbeat and
a ~5 s offline timeout; it dispatches Discord internals such as `AUDIO_TOGGLE_SELF_MUTE`, `MEDIA_ENGINE_SET_VIDEO_ENABLED`,
and `STREAM_CLOSE → STREAM_STOP → STREAM_DELETE`. Requirements: **Vesktop + custom Vencord build**, Linux x86_64.
Useful as an architectural pattern (local WS + heartbeat + action dispatch), not directly usable here.

### 2.5 Also searched, nothing relevant

GitHub repo searches for `discord multistream`, `discord multi stream plugin`, `discord stream grid`, `discord popout
streams`, `betterdiscord stream`, `vencord stream` returned no stock-client/standalone multi-stream viewer. Hits for
"multistream" are unrelated (chat aggregators such as `caesarakalaeii/all-chat`, re-streaming farms).

---

## 3. Can Discord's Electron client be attached to over CDP?

### 3.1 Yes in principle, but the flag must be on the *live* process

`--remote-debugging-port` is a Chromium switch, so every Electron app supports it — the caveat is that it must be present at
**launch**; if the app is already running you must quit it first, then relaunch with the flag. This is documented for
Discord by name in an agent-automation skill (2026-11-22):

> "Every Electron app supports the `--remote-debugging-port` flag since it's built into Chromium."
> `# Discord` → `open -a "Discord" --args --remote-debugging-port=9224`
> "Important: If the app is already running, quit it first, then relaunch with the flag."

<https://github.com/vercel-labs/agent-browser/blob/0a923358ea989d7602f0d06507ad3447c62ffe9b/skill-data/electron/SKILL.md>

There is also an independent write-up driving Discord through Puppeteer by `executablePath` + `userDataDir`
(macOS example, but the same Electron mechanics): <https://igara.github.io/blogs/qiita/puppeteer%E7%B5%8C%E7%94%B1%E3%81%A7%E3%82%A4%E3%83%B3%E3%82%B9%E3%83%88%E3%83%BC%E3%83%AB%E6%B8%88%E3%81%BF%E3%81%AE%E3%82%A2%E3%83%97%E3%83%AA%E3%82%B1%E3%83%BC%E3%82%B7%E3%83%A7%E3%83%B3%E3%82%92%E6%93%8D%E4%BD%9C%E3%81%99%E3%82%8B>

Puppeteer cannot use an Electron *executable* as a browser, but attaching to an already-running Electron app's renderer over
CDP is fine; `puppeteer-in-electron` is only needed when Puppeteer must own the launch
(<https://stackoverflow.com/revisions/2aac2b6e-7b29-4555-b3fb-5b1cea7944b0/view-source>). For this tool the right shape is
**launch Discord ourselves (or attach) + `puppeteer.connect({browserWSEndpoint})`**.

### 3.2 `DevToolsActivePort` with `--remote-debugging-port=0`

When the port is `0`, Chromium picks a free port and writes `<user-data-dir>/DevToolsActivePort` with **exactly two lines**:

1. line 1 = the chosen port, decimal;
2. line 2 = the **browser-level** WebSocket path, e.g. `/devtools/browser/<uuid>`.

Build `ws://127.0.0.1:<port><path>`. Sources: the chromedp `remote` package comment — "then it opens a debugging port and
writes the file DevToolsActivePort in its user data directory … Chrome writes the DevToolsActivePort file only when it opens
a debugging port … DevToolsActivePort has 2 lines"
<https://chromium.googlesource.com/external/github.com/chromedp/chromedp/+/refs/tags/remote/v0.1.0/remote/example_test.go>;
and a parser struct documenting the fields
<https://docs.rs/playhard-launcher/latest/playhard_launcher/struct.DevToolsActivePort.html>. Note the file lives at the
**user-data-dir root**, not in a subfolder.

For Discord the user-data dir is `%APPDATA%\discord`, so the file is `%APPDATA%\discord\DevToolsActivePort`.

`[local]` **This exact file exists on this machine right now** — and it is a cautionary tale:

```
%APPDATA%\discord\DevToolsActivePort
  line 1: 9333
  line 2: /devtools/browser/a09dd4b2-12ec-4c1a-ab9a-ce92589f3b98
  length 59 bytes, created 2026-11-29 10:08:32, last written 10:09:20
```

…but **nothing is listening on 9333** (`HTTP GET http://127.0.0.1:9333/json/version` → connection refused;
TCP 127.0.0.1:9333 not listening), and the running Discord main process (`Discord.exe` PID 29600, started 10:01:53) has a
**bare command line with no debugging switches**; there is no process on the box whose command line contains
`remote-debugging`. So the file is a **stale artifact of a launch attempt that did not produce a live port** — almost
certainly because the second launch was rejected by Discord's single-instance lock (§3.3) *after* Chromium had already
written the port file.

**Design rule: never trust `DevToolsActivePort`.** Always probe `http://127.0.0.1:<port>/json/version` (or the ws endpoint)
and treat a refused connection as "no CDP", then relaunch cleanly.

### 3.3 Blocker 1 — Discord is single-instance

`[local]` From the installed main bundle (`resources\app.asar`, bundle.js):

```js
let allowMultipleInstances = hasArgvFlag("--multi-instance"),
    isFirstInstance = !!allowMultipleInstances || app.requestSingleInstanceLock();
```

So a second `Discord.exe --remote-debugging-port=…` without `--multi-instance` fails the lock, hands off to the running
instance (which does **not** inherit the flag) and exits. Practical consequence: the flag only takes effect on a **cold
start with Discord fully quit** (tray → Quit, verify no `Discord.exe` remains). `--multi-instance` exists as an escape
hatch but two instances sharing `%APPDATA%\discord` is not something to rely on.

### 3.4 Blocker 2 — `--remote-allow-origins` (only for browser-origin clients)

Since **Chrome 111**, the DevTools endpoint rejects a WebSocket upgrade whose `Origin` header is not allow-listed, with
`403` and the message *"Rejected an incoming WebSocket connection from the ws://127.0.0.1:9222 origin. Use the command line
flag --remote-allow-origins=…"* —
<https://github.com/apache/cordova-android/issues/1577> (2023-03-28). Also: "Chrome 111 enabled checking of websocket
origin: if the WS connection sends an Origin head which is not whitelisted with the new `--remote-allow-origins` switch it
is rejected. Turns out websocket-client (amongst others) does send an Origin, which trips the check" —
<https://mergebot.odoo.com/odoo/odoo/pull/115067>. A Chinese post (2026-10-31) summarises the same two-layer check and the
fix (add `--remote-allow-origins=*`) — <https://www.volcengine.com/article/4058393>.

What this means concretely:

- A **Node/PowerShell/Python** WebSocket client (the tool's own process) sends **no** `Origin` → attaches fine with no extra
  flag. This is the recommended path.
- A **browser-context** client — including a StreamDock `.sdPlugin` page inside QCefView, which *is* a Chromium renderer —
  **does** send `Origin` and will get 403 unless Discord is launched with `--remote-allow-origins=*`. So: do not attempt CDP
  from the plugin page; the plugin should call the tool over plain localhost HTTP instead.

`[local]` Neither `remote-debugging` nor `remote-allow-origins` appears anywhere in Discord's local bundles (0 hits in both
`app.asar` and `core.asar`), so there is no built-in/undocumented way to turn CDP on from inside Discord — it must come
from the real command line.

### 3.5 Blocker 3 / possible persistence trick — `chromiumSwitches`

`[local]` Discord reads a `chromiumSwitches` key from `%APPDATA%\discord\settings.json` (present today as `{}`) and applies
it in the main bundle:

```js
validSwitches = {disable_accelerated_h264_decode:1, … force_low_power_gpu:1},
rawSwitches = settings1?.get("chromiumSwitches", []),
switches = [];
for (let s of (Array.isArray(rawSwitches) ? switches = rawSwitches
              : "object" == typeof rawSwitches && null !== rawSwitches && (switches = Object.keys(rawSwitches)), switches))
    0 !== validSwitches[s] && app.commandLine.appendSwitch(s);
```

Observations:

- Both an **array of names** and an **object whose keys are names** are accepted; **values are ignored**.
- The `validSwitches` map does **not** act as an allow-list — for an unlisted name the lookup is `undefined`, and
  `undefined !== 0` is true, so `appendSwitch(name)` is still called. The 15 listed media/GPU switches are the only ones
  that can be *blocked* (by setting them to `0`).
- `appendSwitch` is called with the **name only, no value**. Since Chromium splits `--key=value` at the first `=`, a key
  containing `=` (e.g. `"remote-debugging-port=9333"`, `"remote-allow-origins=*"`) should be appended verbatim as
  `--remote-debugging-port=9333`.
- **This is inference from code inspection, not a documented feature and not tested here.** It would also mean editing
  Discord's `settings.json` (a state change that needs the user's explicit consent) and it does not avoid §3.3 (still needs
  a cold start). Treat as a fallback, verify before promising it.

Also present `[local]`: `settings.json` already contains a `"BACKGROUND_COLOR"`, `audioSubsystem: "experimental"`,
`enableHardwareAcceleration: false` etc. — the file is Discord-managed and may be rewritten on exit, so any external edit
must be made while Discord is closed.

### 3.6 CDP capability limits

CDP gives you the **renderer page** (DOM, input, `Runtime.evaluate`) and browser-level targets. It does **not** give you the
Electron main process (no `require`, no native window control) — so window placement/tiling of the single pop-out window
must be done through the OS (Win32) or via the page's own UI, not through CDP. Streaming video itself is a WebRTC
`<video>` element in the page, so DOM automation can reach the same buttons a human clicks.

---

## 4. HotSpot Stream Dock / AJAZZ `.sdPlugin` format

### 4.1 Official SDK and docs

- SDK + templates (JavaScript, Vue, Node.js, C++, Qt, Python): <https://github.com/MiraboxSpace/StreamDock-Plugin-SDK>
  (MIT, 33★/12 forks as of the last ecosystem sync).
- Official docs: <https://sdk.key123.vip/en/guide/get-started.html> and the MiraBox wiki
  <https://wiki.mirabox.net/wiki/wiki-e7gidk72/page/page-83dfae17-6163-4a98-a372-51a778babe55?lang=en>;
  "Getting started" says: clone the template, then "Modify the folder name and the UUID in `manifest.json`."
- Open-source reference plugins, including `com.hotspot.soundpad.sdPlugin`:
  <https://github.com/MiraboxSpace/StreamDock-Plugins/tree/main/Plugins/com.hotspot.soundpad.sdPlugin>
- AI-assisted plugin builder skill (announced 2026-11-07 / tutorial 2026-11-10):
  <https://github.com/MiraboxSpace/StreamDock-Plugin-Builder> and
  <https://mirabox.net/ja/blogs/tutorial/stream-dock-plugin-builder-tutorial>
- Reverse-engineered USB protocol (if you ever bypass the host software): <https://github.com/rigor789/mirabox-streamdock-node>;
  Rust HID adapter supporting AKP153/AKP153E: <https://github.com/mishamyrt/ajazz-sdk>.

### 4.2 `manifest.json` schema

From the SDK deep-dive (<https://deepwiki.com/MiraboxSpace/StreamDock-Plugin-SDK/2.5-plugin-manifest-system>), which matches
the installed plugins byte-for-byte in shape:

Top level: `SDKVersion` (1 or 2), `Name`, `Version`, `Author`, `Description`, `Category`, `CategoryIcon`, `Icon`,
`CodePath` (entry point: HTML **or** executable), optional `CodePathMac` / `CodePathWin`, `URL`, `Actions[]`, `OS[]`
(`{Platform, MinimumVersion}`), `Software{MinimumVersion}`, optional `ApplicationsToMonitor{windows:[…]}`.

Action: `UUID` (`com.vendor.plugin.action`), `Name`, `Tooltip`, `Icon`, `States[]` (`{Image, FontSize, TitleAlignment}`),
`PropertyInspectorPath`, `Controllers[]` (`Keypad`/`Information`/`Knob`), `UserTitleEnabled`, `SupportedInMultiActions`.

`[local]` Real example, `plugins\com.hotspot.streamdock.memo.sdPlugin\manifest.json` (verbatim excerpt):

```json
{ "Actions": [ { "Icon": "static/img/icon-1", "Name": "备忘记事",
    "States": [ { "FontSize": "10", "TitleAlignment": "bottom", "Image": "static/img/memo" } ],
    "Controllers": ["Keypad","Information"], "UserTitleEnabled": true, "SupportedInMultiActions": false,
    "Tooltip": "按下按键可以打开历史便签", "UUID": "com.hotspot.streamdock.memo.action1",
    "PropertyInspectorPath": "action1/index.html" } ],
  "SDKVersion": 1, "Author": "HotSpot", "Name": "实用便签", "Icon": "static/img/cate",
  "CodePath": "plugin/index.html", "Description": "…", "Category": "实用便签", "CategoryIcon": "static/img/cate",
  "Version": "1.0", "URL": "http://video.hotspotek.com.cn/",
  "OS": [ {"Platform":"mac","MinimumVersion":"10.11"}, {"Platform":"windows","MinimumVersion":"7"} ],
  "Software": { "MinimumVersion": "2.9" } }
```

### 4.3 Install location and how a plugin folder is loaded

- Copy the folder to **`%APPDATA%\HotSpot\StreamDock\plugins\<uuid>.sdPlugin\`** and **restart StreamDock** (documented in
  the community `StreamDock.Plugins.Payload` README: "copy `kr.devany.streamdock.payload.sdPlugin` into
  `%AppData%\HotSpot\StreamDock\plugins\`, restart the StreamDock program, then drag the plugin icon onto a button") —
  <https://github.com/DevAnyKR/StreamDock.Plugins.Payload>. The SDK's own build script does the same copy automatically to
  `path.join(process.env.APPDATA, 'HotSpot/StreamDock/plugins', PluginName)` (deepwiki page above).
- `[local]` Confirmed on this machine: `C:\Users\JR\AppData\Roaming\HotSpot\StreamDock\plugins\` holds 7 installed plugins —
  `com.barraider.supermacro.sdPlugin`, `com.gabilan.obs.sdPlugin`, `com.hotspot.streamdock.memo.sdPlugin`,
  `com.hotspot.streamdock.weather.sdPlugin`, `com.mirabox.streamdock.calendar.sdPlugin`,
  `com.mirabox.streamdock.switchAudio.sdPlugin`, `com.mirabox.streamdock.time.sdPlugin`.
  Note `com.barraider.supermacro` is a **third-party Elgato plugin** (BarRaider SuperMacro) running under the StreamDock
  host — proof that Elgato-compatible third-party `.sdPlugin`s load, and it already gives "run command / macro" capability.
- The host app itself is Qt + **QCefView** (Chrome 109 engine): `C:\Program Files (x86)\Stream Dock AJAZZ Global\`
  (`QCefView.dll`, `Qt5WebSockets.dll`, `CefViewWing.exe` renderer processes). So a plugin's `CodePath: plugin/index.html`
  runs in a real Chromium renderer.

### 4.4 WebSocket registration handshake

`[local]` Taken from the installed SDK runtime (`...\com.hotspot.streamdock.memo.sdPlugin\static\action.js`, shipped by the
host, v3.10.191.0421). The host calls a global function with 5 arguments:

```js
connectElgatoStreamDeckSocket(inPort, inUUID, inMessageType, inApplicationInfo, inActionInfo)
```

and the socket is opened and registered like this:

```js
websocket = new WebSocket('ws://127.0.0.1:' + inPort);
websocket.onopen = function () {
    websocket.sendJSON({ event: inMessageType, uuid: inUUID });   // "registerPlugin" | "registerPropertyInspector"
    …
    instance.emit('connected', {connection, port, uuid, actionInfo, applicationInfo, messageType});
};
```

- Port is loopback-only (`ws://127.0.0.1:<port>`) and is passed in by the host — it is **not** a fixed published port.
- `inMessageType` is `registerPlugin` (background/plugin page) or `registerPropertyInspector` (settings UI page). The
  registration message is a **plain send**, not `registerPlugin` wrapped in a payload object.
- After registration the plugin API surface is `$SD.api.*` (e.g. `setSettings(context, …)`, `sendToPlugin(uuid, action, …)`,
  `send`, per-message-type senders) and events come back as JSON with `event` / `action` / `context` / `payload`.
- `applicationInfo` carries `application.language`, used to load `xx.json` locale files.

The DeepWiki page for the protocol is
<https://deepwiki.com/MiraboxSpace/StreamDock-Plugin-SDK/> (see "WebSocket Communication Protocol"); the installed
`action.js` above is the authoritative copy for this host version.

### 4.5 Can a plugin run local commands?

Yes — but **not** through a dedicated "exec" API. A plugin is a web page, so the practical routes are:

1. **`CodePath` may be an executable** instead of HTML (SDK manifest table: "CodePath — Entry point (HTML **or**
   executable path)", with `CodePathWin`/`CodePathMac`), so a native plugin can do anything.
2. **HTML plugin + localhost**: the page can `fetch('http://127.0.0.1:<port>/…')` or open its own `WebSocket` to a helper
   process the tool ships. This is the simplest and most robust design; note Chrome 111+ Origin rules do not apply to plain
   `fetch` to a local server that sends permissive CORS headers.
3. **Built-in actions** that are not plugins at all (see §4.6) — no plugin needed.

### 4.6 Built-in actions you can use without writing a plugin at all

`[local]` Extracted from the installed host binaries (`Stream Dock AJAZZ.exe`, `SDLibrary1.dll`) — 140 distinct
`com.hotspot.streamdock.*` / `com.mirabox.streamdock.*` action UUIDs. The ones that matter for a trigger:

| UUID | Purpose (inferred from name + profile usage) |
|---|---|
| `com.hotspot.streamdock.system.open` | **Open a file/app with a path setting** — the action named in the brief (`Settings.path`) |
| `com.hotspot.streamdock.system.website` | Open a URL (⇒ can trigger a local HTTP endpoint) |
| `com.hotspot.streamdock.network.udp` | Send a UDP datagram (⇒ cheapest fire-and-forget trigger) |
| `com.hotspot.streamdock.system.hotkey` | Send a global hotkey, with a `Hotkeys[]` settings array |
| `com.hotspot.streamdock.system.super.hotkey`, `…super.hotkey` | Advanced/multi hotkey variants |
| `com.hotspot.streamdock.system.volume`, `…system.text`, `…system.close`, `…system.multimedia`, `…system.password` | Misc system actions |
| `com.hotspot.streamdock.mouse.event` | Synthesise mouse events |
| `com.hotspot.streamdock.multiactions.*` (`ActionTrigger`, `ActionWheel`, `delay`, `LunBo`, `random`, `routine`, `toggle`) | Multi-action chains — e.g. trigger → delay → trigger |
| `com.hotspot.streamdock.page.*`, `…profile.*` | Profile/page navigation |

**Built-in Discord actions also exist** (same extraction) — worth a follow-up experiment because they could satisfy part of
(e)/(f) without any CDP at all: `com.hotspot.streamdock.discord.mute`, `.deaf`, `.userVolumeControl`, `.voicechannel`,
`.textchannel`, `.setDevices`, `.notice`, `.action1`, plus the plugin id `com.mirabox.streamdock.discord.sdPlugin`.
`[local]` Caveat: no Discord IPC/RPC strings (`discord-ipc`, `SET_USER_VOLUME`, `SET_VOICE_SETTINGS`,
`SELECT_VOICE_CHANNEL`, `SUBSCRIBE`) were found in the binaries, so *how* it controls Discord is undocumented and unverified.
`.userVolumeControl` is nevertheless highly suggestive of per-user/per-stream volume control.

### 4.7 Profile (`.sdProfile`) format, and how a "system.open" button is added

`[local]` A profile is a **directory** named `<GUID>.sdProfile` containing `manifest.json`, an `Images\` folder and a
`profiles\` subfolder (child profiles). Root of `profiles\MRX4M90L-GH25-1C1J-QU4E-HBQZCSII3GQA.sdProfile\manifest.json`
(19 191 bytes) has keys:

```
Actions, AppIdentifier, AppIdentifier0, AppIdentifier1, AppIdentifier2,
DeviceModel, DeviceSerialNumber, DeviceUUID, Name, Pages, Version
```

with values `Name = "DikGun Stream"`, `Version = "1.0"`, `DeviceUUID = "AKP153E"`,
`DeviceModel = "20GBA9901"`, `DeviceSerialNumber = "355499441494"`.

`Actions` is an object keyed by **"row,col"** grid position; each value is:

```json
"0,0": {
  "ActionID": "rm30zy6k-xz1u-vi5e-rf8f-ly6gpqx715ul",   // random GUID per placed button
  "Controller": "",
  "Name": "GO LIVE",
  "Settings": { "Coalesce": true,
                "Hotkeys": [ { "KeyCmd": false, "KeyCtrl": true, "KeyModifiers": 65536,
                               "KeyOption": true, "KeyShift": true, "NativeCode": -1,
                               "QTKeyCode": -1, "RKeyCmd": false, …, "VKeyCode": 112 } ] },
  "State": 0,
  "States": [ { "FontFamily": "Arial", "FontSize": 10, "Image": "admin_0.png",
                "Title": "", "TitleAlignment": "middle", "TitleColor": "#ffffff" } ],
  "UUID": "com.hotspot.streamdock.system.hotkey"
}
```

**Correction to the brief's premise (`[local]`, important):** the *active* AKP153E profile on this machine
(`StreamDockConfig.ini` → `sdProfileName=MRX4M90L-GH25-1C1J-QU4E-HBQZCSII3GQA.sdProfile`) does **not** contain any
`com.hotspot.streamdock.system.open` action. Its 12 hotkey buttons all use `com.hotspot.streamdock.system.hotkey` with
`VKeyCode` 112/113/114/… (= F1, F2, F3 …) plus `KeyCtrl`, `KeyShift`, `KeyOption` — i.e. **Ctrl+Shift+Alt+F1, F2, F3, F4…** —
and the profile also uses `com.gabilan.obs.studio.*` (OBS), `com.hotspot.streamdock.page.change` and `.page.indicator`.
A `Select-String` for `system\.open` across **all 26** `.sdProfile\manifest.json` files returned **0 hits**, though the
`system.open` UUID certainly exists in the host binary (§4.6).

To add a `system.open` button you would add an `Actions` entry at `"<row>,<col>"` with a fresh GUID `ActionID` and
`"UUID": "com.hotspot.streamdock.system.open"`, with `Settings` carrying the target `path` (per the brief; the exact key
name could not be confirmed from this machine because no existing profile uses that action — verify by creating one button
in the StreamDock UI and reading the resulting `manifest.json` back).

---

## 5. Streamer.bot: hotkey → script/HTTP, and Discord state

### 5.1 It can run a local script / C# / HTTP payload on a hotkey — yes

- **Hotkey** exists both as a **trigger** ("Core → Hotkey") — <https://docs.streamer.bot/api/triggers/hotkey> — and as a
  **sub-action** (`Core → Hotkey`) so actions can *send* key presses:
  <https://docs.streamer.bot/api/sub-actions/core/hotkey>. (Both pages are stubs marked "Documentation Needed", but both
  exist in the product and in the docs tree.)
- **Execute C# Code / Execute C# Method** sub-actions: <https://docs.streamer.bot/api/sub-actions/core/execute-c-sharp-code>.
  A sub-action can therefore shell out with `System.Diagnostics.Process.Start` — the standard "run my local program" hook.
- **Execute Scripts** example (Python / JS / node via the `Run a Program`-style sub-action, with `%output0%` variables fed
  back into the action): <https://docs.streamer.bot/examples/execute-scripts>. The same page notes a real limitation:
  "Streamer.bot ships with a **Fetch URL** sub-action, but it can only send **GET** requests" — POST needs a script.
- **HTTP server** with a `DoAction` request: <https://docs.streamer.bot/api/http> (request list includes `DoAction`,
  `GetActions`, `TestCredits`, …). Community CLI wrapper confirming the pattern: "serves as a local interface for executing
  actions within Streamer.bot via its HTTP Server … utilising the DoAction API endpoint" —
  <https://github.com/Maahz/LocalActionHandler>. So `POST http://127.0.0.1:<port>/DoAction` with an action name is a
  supported way to trigger Streamer.bot actions from the tool.
- **WebSocket** and **UDP** servers also exist (same nav): <https://docs.streamer.bot/api/websocket>.
- Developer quickstart (v1.0.0) for arguments/variables/sub-actions:
  <https://whazzittoya.github.io/StreamerBot/StreamerbotForDevelopers.html>.

### 5.2 Can it receive Discord voice-state / "who is streaming" events? — No

- Its Discord support is **outbound only**. Under Sub-Actions → Integrations → Discord the entire offering is "Send
  messages to Discord via **webhook**" / "Basic Webhook":
  <https://docs.streamer.bot/api/sub-actions/integrations>. There is no voice-state, stream, or member-state integration.
- The trigger catalogue (Core 58, Custom 3, Elgato 141, Integrations 120, Kick 26, Meld Studio 9, OBS Studio 10,
  Streamlabs Desktop 8, Twitch 152, YouTube 31) contains **no Discord voice/stream trigger group** —
  <https://docs.streamer.bot/api/triggers>. A `/api/triggers/discord` page does exist but is an empty
  "Documentation Needed" stub, and the `Integrations → Discord` trigger content is likewise undocumented:
  <https://docs.streamer.bot/api/triggers/discord>.
- "Voice Control" triggers are **microphone voice commands to Streamer.bot** (`Command`, `Dictation`, `Log`), not Discord
  audio: <https://docs.streamer.bot/api/triggers/core/voice-control>.
- It does have deep **Elgato** integration (141 triggers incl. `elgato/stream-deck/connected|disconnected|info`,
  Wave Link 3, Studio, Camera Hub): <https://docs.streamer.bot/api/triggers/elgato>. This is how it usually receives
  hardware button presses — via Elgato's own Stream Deck software, not via a StreamDock host.

### 5.3 Bottom line for Streamer.bot

It is a viable **generic hotkey → run-anything bridge** (hotkey trigger + Execute C# Code + HTTP `DoAction` + local
WebSocket), and it is already installed. It is **not** a source of Discord stream/voice state, so it cannot detect "who
started streaming". Discord state must come from the tool (CDP) or from the user pressing a key.

---

## What this means for the tool design

1. **Do not try to make Discord produce N windows natively — it cannot.** Native pop-out is a single window; multistream is a
   single grid view. Requirement (a) "each stream in its own window" must be **built by the tool** (e.g. N always-on-top
   borderless windows showing DOM-cropped regions, or by driving Discord's one pop-out and re-pointing it), and it is the
   highest-risk requirement. Realistically, ship (b)+(c)+(e) first — they are native and automatable — and treat (a) as
   best-effort. Cite the two feature requests (`#1097`, Discord community 2024-08-18) when explaining why.

2. **CDP is the right and only sane integration point for stock Discord**, so the tool should own the Discord launch:
   cold-start `Discord.exe --remote-debugging-port=0 --remote-allow-origins=*` (fully quit first — single-instance lock),
   read `%APPDATA%\discord\DevToolsActivePort` (2 lines), **verify** `http://127.0.0.1:<port>/json/version`, then
   `puppeteer.connect`. Always fall back to `--remote-debugging-port=9333` if `0` proves flaky, and never trust a stale port
   file — this machine already has a dead one (port 9333, written 10:08:32 today, nothing listening).

3. **Do the CDP work in the tool's own process, not in the StreamDock plugin.** A `.sdPlugin` page is a Chromium renderer
   and *does* send an `Origin` header, which Chrome 111+ rejects for CDP unless `--remote-allow-origins` is set. Keep the
   plugin dumb: it calls the tool's localhost HTTP endpoint (which also gives the plugin a place to show live state).

4. **Prefer built-in StreamDock actions over a custom plugin** — the trigger chain can be shipped with zero plugin code:
   `system.open` (Settings.path → tool's exe/lnk), `system.website` (URL → localhost endpoint), or `network.udp` (fire and
   forget), optionally wrapped in `multiactions.*` for delay/chaining. A custom `.sdPlugin` is only needed if the key must
   display live state, and then it is a small HTML/greybox plugin talking to the tool over `fetch`, with the host handshake
   `connectElgatoStreamDeckSocket(port, uuid, "registerPlugin", appInfo, actionInfo)` → send
   `{event:"registerPlugin", uuid}` on `ws://127.0.0.1:<port>`.

5. **Fix the premise about the existing button.** The installed active profile uses `system.hotkey` (Ctrl+Shift+Alt+F1/F2/F3/
   F4…), not `system.open`, and no profile on the machine contains `system.open`. Simplest zero-plugin trigger today:
   have the tool register a **global hotkey** matching a key the user already has (or rebind one button) — no manifest
   editing, no plugin, no restart.

6. **Audio requirement (e) is natively satisfiable** via per-participant **Stream Volume → 0** from the stream tile's
   context menu (voice stays audible), which is exactly the "mute streams, keep voice" split. Prefer that over "Mute user",
   whose scope (stream-only vs. user-wide) is unconfirmed. This is a DOM operation on the live page, so it needs stable
   selectors — read them from the live DOM (localized strings rule out text matching).

7. **Hide-self (d) has no native switch.** It must be a DOM/CSS hide of the local user's own tile. Keep it reversible and
   re-applied on channel change, the same way the BetterDiscord plugin does it.

8. **Streamer.bot is optional glue, not a sensor.** It can run C#/scripts on a hotkey and accepts `POST /DoAction`, so it can
   chain "press key → run tool → do other stuff", but it cannot report who is streaming. Don't design around it for state;
   use it only if the user wants one central action hub. Its Elgato integration is Elgato-software-specific, so it will not
   see StreamDock keys directly.

9. **Version fragility is the main long-term cost.** Everything DOM-level breaks when Discord ships a new client; everything
   CDP-level breaks if Discord ever disables the debugging switch. Pin behaviour behind feature detection at startup
   (find the eyeball/⋯ controls; if missing, degrade to "watch all + volume 0" and surface a clear error), and log the
   client version (`resources\build_info.json`, currently `1.0.9270`, `releaseChannel: stable`) so bug reports are
   actionable.

10. **Open items to verify on the live client before committing** (all cheap, all read-only): exact aria-labels/selectors for
    the eyeball, "⋯", pop-out and per-participant "Stream Volume" controls on 1.0.9270; whether the "Mute" item mutes only
    the stream; whether multistream survives a channel switch; and the exact `Settings` key used by
    `com.hotspot.streamdock.system.open` (create one button in the StreamDock UI and diff the profile `manifest.json`).
