# Discord Desktop 1.0.9270 — client internals for multi-stream popout automation

Read-only inspection of a stock Discord install. Nothing under `%LOCALAPPDATA%\Discord` or
`%APPDATA%\discord` was written, and no Discord process was started or stopped. All extracted
copies live under `discord-multistream\scratch\`.

Investigated: 2026-11-29. Host: Windows, Discord running (6 processes), no debug port open.

---

## 0. TL;DR

| Question | Answer |
|---|---|
| Is the UI code local or remote? | **Remote, but cached locally in plaintext.** `resources\app.asar` (4.2 MB) is only a bootstrapper + splash screen. The actual React/Redux web client is downloaded from `https://discord.com/assets/web.<hash>.js` and sits in `%APPDATA%\discord\Cache\Cache_Data\` as plain, uncompressed JavaScript (two copies, ~13 MB each, pure ASCII, no gzip/brotli). |
| How are popout windows created? | Web app: `window.open("/popout", "DISCORD_<KEY>", "width=…,height=…,left=…,top=…")`, one BrowserWindow per window **key**. Main process allow-lists it: window name must start with `DISCORD_`, URL origin must be the web app endpoint, and the sanitized path must be exactly `/popout`. Everything else is denied and shelled out to the OS browser. |
| Per-stream mute/volume? | **Yes, at the media-engine level, and it is keyed by (userId, context) where context is `DEFAULT` or `STREAM`.** Stream audio defaults to 18 % while voice defaults to 100 %. There is **no** `streamVolume` / `setStreamVolume` store, and no "Stream Volume" UI string in the cached bundle — the per-user volume/mute control is the surface, and choosing `STREAM` context targets stream audio only. |
| Would anything block `--remote-debugging-port`? | Not directly, **but** it cannot be enabled through `settings.json` (`chromiumSwitches` is filtered through a 14-entry GPU/codec allow-list), and the single-instance lock means the flag only takes effect on a **full restart** of every Discord process. Stable builds also run the main window with `devTools:false` unless one settings key is set. |
| Would anything block popup windows? | No. Popouts are the app's own mechanism. The only gate is the `DISCORD_` prefix + same-origin + `/popout` check in the main process. Chromium's popup blocker applies to `window.open` **without user activation** — relevant for a CDP-driven implementation. |

---

## 1. Versions and build identity (task 4)

| Component | Version | Evidence |
|---|---|---|
| Discord | **1.0.9270** (stable) | `resources\build_info.json`, `Discord.exe` PE `FileVersion`/`ProductVersion` |
| Electron | **44.11.4** | literal `Electron/44.11.4` inside `Discord.exe` |
| Chromium | **152.0.7977.169** | literal `Chrome/152.0.7977.169` inside `Discord.exe` |
| Node.js | **24.22.3** | literal `node.js/v24.22.3` inside `Discord.exe` |
| V8 | 8520 | literal `v8/8520` inside `Discord.exe` |
| sentry release / commit | `discord-desktop-dcbb79e1f531effaec169ad1d77c64e93126ac26` | `build_info.json` |

`C:\Users\JR\AppData\Local\Discord\app-1.0.9270\resources\build_info.json`

```json
{
  "releaseChannel": "stable",
  "sentryDist": "stable-win-x64",
  "sentryRelease": "discord-desktop-dcbb79e1f531effaec169ad1d77c64e93126ac26",
  "version": "1.0.9270"
}
```

Note: `app.asar\package.json` declares `"electron": "44.9.3"` under `devDependencies` — that is the
build-time constraint, **not** the shipped runtime (44.11.4). An older install tree
`app-1.0.9044\` still exists next to `app-1.0.9270\`.

### Install tree shape

```
C:\Users\JR\AppData\Local\Discord\app-1.0.9270\   1,615 files total
  Discord.exe                          234,774,456   (Electron 44.11.4 host binary)
  resources\app.asar                     4,208,116   bootstrapper + splash (9 files)
  resources\bootstrap\manifest.json            209   module version pins
  resources\build_info.json                    106
  modules\discord_desktop_core-1\discord_desktop_core\core.asar   2,096,456  main process (5 files)
  modules\discord_voice-1\...\discord_voice.node                 22,627,768  native RTC/WebRTC
  modules\discord_krisp-1\ ... krisp .node + .kef models         15,069,112
  modules\discord_dispatch-1\...\discord_dispatch.node           10,428,344
  modules\discord_utils-1\...\discord_utils.node                  2,022,840
  modules\discord_overlay2-1\...\overlayPreload.js                1,573,725
  modules\discord_media-1, discord_rpc-1, discord_game_utils-1, discord_cloudsync-1, ...
  locales\*.pak  (162 MB of ICU locale packs; contains the Chromium/discord UI translations)
  resources.pak 12,434,278   icudtl.dat 10,824,576   snapshot_blob.bin / v8_context_snapshot.bin
```

`resources\bootstrap\manifest.json` only pins native-module versions:

```json
{"discord_desktop_core":0,"discord_erlpack":0,"discord_notifications":0,
 "discord_premap":0,"discord_spellcheck":0,"discord_utils":0,"discord_voice":0,"discord_zstd":0}
```

### Extracted main-process artifacts

| Path (extracted copy) | Size | Role |
|---|---|---|
| `scratch\app_asar\bundle.js` | 3,822,768 | bootstrapper: argv handling, `app.commandLine` switches, splash window, single-instance lock |
| `scratch\app_asar\splashScreenPreload.js` | 9,110 | splash preload |
| `scratch\core_asar\bundle.js` | 493,527 | **main process core**: main window, popout window manager, frame views, IPC |
| `scratch\core_asar\mainScreenPreload.js` | 1,575,847 | preload bridging `DiscordNative` into the web client |
| `scratch\core_asar\frameViewPreload.js` | 22,896 | offscreen frame-view preload (Go Live app-streaming / activity frames) |

All extracted with `scratch\asar.py` (custom parser, ~90 lines; asar header is
`uint32 4`, `uint32 header_size`, `uint32 json_len`, JSON directory tree, then a flat data blob at
`data_offset = 8 + header_size`).

### User data layout

```
C:\Users\JR\AppData\Roaming\discord\
  Cache\Cache_Data\          162 files, 77,964,267 bytes   <-- the web client JS lives here
  Code Cache\js\             645 files, ~608 KB            V8 code cache
  Service Worker\CacheStorage\  blocked_domains + experiments (mobile experiment snapshot only)
  Local Storage\ (7.2 MB), IndexedDB\ (7.9 MB), Network\Cookies, Session Storage\
  logs\renderer_js.log   5,984,019 bytes   plaintext renderer console log
  logs\discord-webrtc_0, discord_media_rCURRENT.log, Discord_updater_rCURRENT.log
  settings.json   DevToolsActivePort   Local State   Preferences
  discord_asset_cache\  4 files, 512,240,564 bytes  (h264/openh264 + binary assets)
  1.0.9270\  (single 4-byte marker file)
```

**`DevToolsActivePort` contains `9333` + `/devtools/browser/648d553a-…` but nothing is listening on
9333** (verified with `Get-NetTCPConnection -LocalPort 9333 -State Listen`). It is a stale file from a
past run; this install currently exposes **no** CDP endpoint.

---

## 2. Task 1 — where the web client JavaScript actually lives

### Verdict: **the UI is remote code, cached locally as plaintext JS.** Not in `app.asar`, not in `modules\`, not `Code Cache` (that is V8 bytecode).

`app.asar` is only 9 files, and none of them is the app:

```
   3822768  bundle.js                      <- bootstrapper (main process #1)
       410  data/quotes_copy.json
       678  package.json                   <- "Discord Client for Desktop - Bootstrapper"
     29668  splash/fonts/ggsans-400-normal.woff2
     30600  splash/fonts/ggsans-500-medium.woff2
      3178  splash/index.css
       198  splash/index.html
    309074  splash/videos/connecting.webp
      9110  splashScreenPreload.js
```

The main process then loads a **remote** document. From `core_asar\bundle.js`:

```js
let WEBAPP_PATH = (()=>{ let explicit=settings?.get("WEBAPP_PATH",null); if(null!=explicit) return explicit;
  let isConferenceModeEnabled = settings?.get("enableConferenceMode",!1);
  return `${isConferenceModeEnabled?Constants_1.WEBAPP_PATHS.CONFERENCE_MODE:Constants_1.WEBAPP_PATHS.APP}?_=${Date.now()}`; })(),
  URL_TO_LOAD = `${exports.WEBAPP_ENDPOINT}${WEBAPP_PATH}`;
```

and the endpoint resolution:

```js
exports.WEBAPP_ENDPOINT=(()=>{
  if(null!=envVariables.webappEndpoint) return console.log(`Using DISCORD_WEBAPP_ENDPOINT override: …`), envVariables.webappEndpoint;
  let endpoint = settings?.get("WEBAPP_ENDPOINT");
  if(!1===endpoint||null==endpoint)
    if("stable"===buildInfo.releaseChannel){ … endpoint = canMigrate||alreadyMigrated ? "https://discord.com" : "https://discordapp.com" }
    else endpoint = … ;
  return endpoint })()
```

Confirmed the real URL loaded by this install — the cache key/index block contains:

```
https://discord.com/app?_=1795920340565
```

(`scratch\cache_raw\data_1`, offset ~4,740,200 — the Chromium cache-key record.)

### The bundle itself, in the HTTP cache

Chromium's simple-cache entries here are stored **uncompressed, body-first, key at the tail** (so a
naive `open()` works once you defeat the file lock; the tail holds
`//# sourceMappingURL=web.<hash>.js.map`). macOS-style "trailer" entries; the URL is at the end.

| Cache file | Bytes | Bundle | Notes |
|---|---|---|---|
| `Cache\Cache_Data\f_00000b` | 12,906,397 | **`web.fce32372e0848f7d.js`** | newest entry chunk |
| `Cache\Cache_Data\f_000090` | 13,038,228 | **`web.4d3b6015e03beace.js`** | previous entry chunk (app self-updated; both retained) |
| `Cache\Cache_Data\data_1` | 4,988,928 | — | block file holding **6,776 cache keys**, i.e. the full lazy-chunk URL list `https://discord.com/assets/<id>.<hash>.js` |
| `Cache\Cache_Data\data_3` | 4,202,496 | — | app HTML/CSP-ish metadata; lists `https://*.discord.com`, `support.discord.com`, … |
| `Cache\Cache_Data\data_2` | 30,416,896 | — | mixed blob: quest-decision requests, sticker JSON, large binary asset |

Both bundle copies start identically, as a webpack/rspack IIFE with the sprite chunk map:

```js
(()=>{var e,t,n,i,r,a,s,l,o,d,c,u,_,E,A,f,h={12303(e,t,n){var i={"./spritesheet--40.png.js":"125371",
"./spritesheet--48.png.js":"875891","./spritesheet--16.png.js":…,"./spritesheet-1f3fc-48.png.js":"325362",…
```

and end with:

```js
…()=>p(329563));N=p.O(N)})();
//# sourceMappingURL=web.fce32372e0848f7d.js.map
```

**Files locked by the running app.** `open()` fails with `PermissionError`; successful method is a
`CreateFileW` with `FILE_SHARE_READ|WRITE|DELETE` (`scratch\cache_copy.py` implements it via
`ctypes`, then copies to `scratch\cache_raw\` for analysis). 162 files / 78 MB copied.

### Rest of the cache

- `Code Cache\js\` (645 files, 608 KB) — V8 bytecode only, not readable source.
- `Service Worker\CacheStorage\` — a `blocked_domains` cache and an `experiments` cache. The
  experiments payload is a **libdiscore/mobile** snapshot (`https://libdiscore.discordapp.com/experiments_snapshot`:
  `2026-11-android-telecom`, `2026-10-ios-jank-per-screen`, …). Desktop experiments are **not** on disk in
  plaintext; they arrive over the gateway.
- `discord_asset_cache\` 512 MB — OpenH264/ffmpeg-ish binary assets, no JS.
- `logs\renderer_js.log` (5.98 MB) is a plaintext renderer console log; it contains Go Live RTC lines
  (e.g. `[RTCConnection(1573912348161478897, stream)] Go Live Media sink wants: {"2478":100,…}`) but
  no popout or i18n text.

Extraction commands that were used:

```powershell
$py  # C:\Users\JR\.dsh\dsh-runtimes\dsh-primary-runtime\dependencies\python\python.exe
& $py scratch\asar.py tree     C:\Users\JR\AppData\Local\Discord\app-1.0.9270\resources\app.asar
& $py scratch\asar.py extract  C:\…\app.asar  scratch\app_asar
& $py scratch\asar.py extract  C:\…\modules\discord_desktop_core-1\discord_desktop_core\core.asar  scratch\core_asar
& $py scratch\cache_copy.py    # share-mode copy + inventory -> scratch\cache_raw\, scratch\cache_inventory.txt
```

---

## 3. Task 2 — stream-viewer code, popout mechanism, per-stream audio

### 3.1 Requested strings: what exists, what does not

Searched both cached bundle copies (`f_00000b` = newest). Counts are for `f_00000b`.

| String | Count | Comment |
|---|---|---|
| `Watch Stream` | **0** | not present |
| `WATCH_STREAM` | 4 | message/action **key**, used by quests (`WATCH_STREAM`, `WATCH_STREAM_CONFIRM`) |
| `popout` | 253 | window manager, keys, analytics, IPC |
| `POPOUT_WINDOW_OPEN` | 25 | flux action type |
| `popoutStream` | **0** | does not exist |
| `openStream` | **0** | does not exist |
| `streamVolume` | **0** | does not exist |
| `Stream Volume` | **0** | no such English label in the bundle |
| `STREAM_VOLUME` | 5 | only (a) notice enum `VOICE_PANEL_STREAM_VOLUME_MOVED_NOTICE`, (b) interaction enum `SET_STREAM_VOLUME` |
| `muteStream` | **0** | does not exist |
| `StreamStore` | 2 | both are *not* the stream store: `VideoStreamStore` and `RequestToStreamStore` (a rate-limit location string) |
| `VideoStreamStore` | 2 | **the real store** (`static displayName="VideoStreamStore"`) |
| `getStreamForUser` | 15 | core accessor |
| `ChannelStream` | **0** | does not exist |
| `stream layout` | **0** | — |
| `grid` | 98 | includes the call-layout enum below |

Why no English labels: the bundles ship an **empty** message table and resolve text lazily.
`f_00000b` contains `messages:{},defaultMessages:{},locale:D` (19 × `messages:{`), and UI text is
referenced as hashed ids, e.g. `f.intl.string(f.t["2DP8cR"])`, `tS.intl.string(tS.t.wCrzut)`. The
actual en-US strings are fetched separately and are not in this cache. **So "Watch Stream" cannot be
confirmed or refuted from local artifacts** — the semantics are provable, the label text is not.

### 3.2 Stream data model (`VideoStreamStore`)

`f_00000b` @11,849,747:

```js
class _ extends i.Ay.Store{
  static displayName="VideoStreamStore";
  getStreamId(e,t){…}                       // (userId, guildId, context=DEFAULT) -> streamId
  getUserStreamData(e,t){…}
```

Accessors used by the viewer and by the Go Live RPC surface: `getStreamForUser(userId, guildId)`,
`getActiveStreamForUser`, `getAllActiveStreamsForChannel(channelId)`,
`getAllApplicationStreamsForChannel(channelId)`, `isStreamMarkedFull(streamKey)`,
`getViewerIds(streamKey)`, `getSelectedParticipantId(channelId)`, `getPrimaryActivity(userId, guildId)`.

Stream state enum is in use as `CONNECTING` / `ENDED` / `FAILED` (e.g. `i.state===V.XYD.ENDED`).

### 3.3 The action that actually starts watching a stream

`f_00000b` @2,759,553 — this is the internal `watchStream` helper (module-local name `D`):

```js
function D(e,t){
  … let {guildId:n, channelId:i}=e;
  let r=(0,d._z)(e),                                    // stream key
      a = t?.forceMultiple || f.A.getAllActiveStreamsForChannel(i)
                                .filter(e=>e.ownerId!==h.default.getId()).length>=2;
  l.h.dispatch({type:"STREAM_WATCH", streamKey:r, allowMultiple:a, analyticsLocations:t?.analyticsLocations});
  null!=n && (0,u.c6)(!0,n,i);
  t?.forceFocus!==!0 && (a||t?.noFocus) || O.A.selectParticipant(e.channelId,r)
}
```

Exported action creator `A9(stream, {forceMultiple, forceFocus, noFocus, analyticsLocations})`
is called from many places, including three that matter here:

```js
(0,r.A9)(t,{forceMultiple:!0,forceFocus:!0});            // auto-watch voice-state handler
i.A9(_,{forceMultiple:!0,noFocus:!0});                   // "request to stream" handler
(0,u.A9)(t.stream,{forceMultiple:!0});                   // <eye-plus> button on a stream preview
```

There is even a dormant **auto-watch** feature (`f_00000b` @6,052,122) gated by a local flag store:

```js
945041(e,t,n)=>{"use strict";let i=(0,n(196765).v)(()=>({isEnabled:!1,settings:{}}));…}
…
handleVoiceChannelSelect(e){let{channelId:t}=e;c.Uq.getState().isEnabled&&null!=t&&this.findAndWatchStream()}
handleVoiceStateUpdates(e){ … if(!c.Uq.getState().isEnabled)return;
  …let t=o.A.getStreamForUser(e.userId,e.guildId), a=o.A.getActiveStreamForUser(e.userId,e.guildId);
  if(null!=t&&null==a){ if(o.A.isStreamMarkedFull((0,l._z)(t)))return; (0,r.A9)(t,{forceMultiple:!0,forceFocus:!0}); return } … }
findAndWatchStream(){ let e=d.Ay.getVoiceChannelId(); if(null==e)return;
  let t=o.A.getAllApplicationStreamsForChannel(e).find(e=>!o.A.isStreamMarkedFull((0,l._z)(e)));
  null!=t && (0,r.A9)(t) }
```

i.e. Discord already has code that auto-watches every stream in the current voice channel; it is
switched off (`isEnabled:!1`) unless something enables that store. **There is no "watch every friend's
stream" feature**, only "every stream in *my* voice channel".

### 3.4 Popout window mechanism (the important part)

#### Window keys (web bundle @2,569,470)

```js
ri = ((tu={}).CHANNEL_CALL_POPOUT="DISCORD_CHANNEL_CALL_POPOUT",
      tu.CALL_TILE_POPOUT="DISCORD_CALL_TILE_POPOUT",
      tu.SOUNDBOARD="DISCORD_SOUNDBOARD",
      tu.RTC_DEBUG_POPOUT="DISCORD_RTC_DEBUG_POPOUT",
      tu.CHANNEL_POPOUT="DISCORD_CHANNEL_POPOUT",
      tu.ACTIVITY_POPOUT="DISCORD_ACTIVITY_POPOUT",
      tu.DEVTOOLS_POPOUT="DISCORD_DEVTOOLS_POPOUT",
      tu.STATS_POPOUT="DISCORD_STATS_POPOUT", tu)
```

**Per-participant keys are dynamic** — this is the closest thing to a "per-stream window"
(web bundle @5,040,556, module `958005`):

```js
958005(e,t,n)=>{"use strict";var i=n(652215);
  n.d(t,{},{A:function(e,t){return `${i.MLl.CALL_TILE_POPOUT}_${e}_${t}`}})}
```

→ `DISCORD_CALL_TILE_POPOUT_<channelId>_<participantId>`.

There is **no** stream-specific window key. `STREAM_VIEWER_POPOUT` exists only as an *analytics
section* name (`eo.STREAM_VIEWER_POPOUT="Stream Viewer Popout"` alongside `STREAM_SETTINGS`,
`STREAM_QUALITY_INDICATOR`) — not a window.

#### Dispatch API (web bundle @9,149,614, module `574172`)

```js
let r={menubar:!1,toolbar:!1,location:!1,directories:!1};
{ close: e      => dispatch({type:"POPOUT_WINDOW_CLOSE", key:e}),
  d8:  channel  => dispatch({type:"CHANNEL_CALL_POPOUT_WINDOW_OPEN", channel}),
  eQ:  (channelId, participantId) => dispatch({type:"CALL_TILE_POPOUT_WINDOW_OPEN", channelId, participantId}),
  ho:  (key, render, features)    => dispatch({type:"POPOUT_WINDOW_OPEN", key, features:{...r, ...features}, render}),
  kN:  (url, integrity)           => dispatch({type:"POPOUT_WINDOW_ADD_STYLESHEET", url, integrity}),
  uR:  (key, alwaysOnTop)         => dispatch({type:"POPOUT_WINDOW_SET_ALWAYS_ON_TOP", key, alwaysOnTop}) }
```

Handlers with their default geometry (web bundle @3,588,800):

```js
handleOpenChannelCallPopout(e){let{channel:t}=e;
  nt.ho(V.MLl.CHANNEL_CALL_POPOUT, e=>(0,b.jsx)(Rl,{windowKey:e,channelId:t.id}),
        {defaultWidth:854,defaultHeight:480})}
handleOpenCallTilePopout=e=>{let{channelId:t,participantId:n}=e, i=(0,Ri.A)(t,n);
  nt.ho(i, e=>(0,b.jsx)(Rs,{windowKey:e,channelId:t,participantId:n}),
        {defaultWidth:854,defaultHeight:480})}
```

`PopoutWindowCallTile` is a **lazy webpack chunk** (`webpackId:403254`, dozens of `n.e(...)` chunk ids
in its `createPromise`) — its component code is *not* in the cached entry chunk, so it is not
available locally (only the two entry chunks are cached).

#### The actual `window.open` (web bundle @9,139,283)

```js
let O = function(e){ let t=""; for(let[n,i] of Object.entries(e)){ let e=i;
    void 0!==e && ("boolean"==typeof e && (e = e?"yes":"no"), t += `${n}=${e},`) } return t }(E);
p.info("Opening popout window",{key:t,encodedFeatures:O});
let R = window.open(I.BVt.POPOUT_WINDOW, t, O);      //  I.BVt.POPOUT_WINDOW === "/popout"
if(null==R) return !1;
try { R.windowKey = t } catch(e){ … }
… T[t]=R; N[t]=i;
```

and the route constant (web bundle @9,765,438):

```js
…, POPOUT_WINDOW:"/popout", UPCOMING_STAGES:…
```

**So: URL = `/popout` (relative → `https://discord.com/popout`), no query string at all; the target
window name is the window key; the third `window.open` argument is a comma-separated feature string
(`width=…,height=…,left=…,top=…,resizable=yes` …).** Identity travels in the *window name*, not in the
query. Content is not loaded by the popout renderer — the **opener** renders React into the guest
window through a portal (`guestWindow` / `data-popout-root` / `in-popout` class machinery at
`f_00000b` @9,140,000–9,150,000).

#### Main-process allow-list (core `bundle.js` @193,374)

```js
mainWebContents.setWindowOpenHandler(details=>{
  let {url, frameName, features} = details,
      frameViewResponse = (0,frameView_1.handleFrameViewWindowOpen)(details, mainWebContents);
  return null != frameViewResponse
    ? frameViewResponse
    : frameName.startsWith(DISCORD_NAMESPACE)
      && (0,securityUtils_1.checkUrlOriginMatches)(url, exports.WEBAPP_ENDPOINT)
      && "/popout" === getSanitizedPath(url)
        ? popoutWindows.openOrFocusWindow(url, frameName, features)
        : ((0,securityUtils_1.shouldOpenExternalUrl)(url) && (0,securityUtils_1.saferShellOpenExternal)(url),
           {action:"deny"})
})
```

with

```js
DISCORD_NAMESPACE = "DISCORD_";
function getSanitizedPath(path){ return new url_1.default.URL(path, exports.WEBAPP_ENDPOINT).pathname }
```

and the window factory (core `bundle.js` @231,861 / @232,184 / @226,805):

```js
ALLOWED_FEATURES=["width","height","left","top","resizable","movable","alwaysOnTop","frame",
 "transparent","hasShadow","closable","skipTaskbar","backgroundColor","menubar","toolbar","location",
 "directories","titleBarStyle","outOfProcessOverlay","outOfProcessOverlaySharedTexture",
 "outOfProcessOverlayNVOverlay","focusable"],
DEFAULT_POPOUT_OPTIONS={ title:"Discord Popout", backgroundColor:"#2f3136", minWidth:320, minHeight:180,
 transparent:!1, frame:!1, resizable:!0, show:!0,
 titleBarStyle:"darwin"===process.platform?"hidden":void 0,
 trafficLightPosition:"darwin"===process.platform?{x:12,y:5}:void 0,
 webPreferences:{nodeIntegration:!1, nativeWindowOpen:!0, enableRemoteModule:!1, contextIsolation:!0} },
…
exports.openOrFocusWindow=function(windowURL,key,features){
  let {outOfProcessOverlaySharedTexture, outOfProcessOverlayNVOverlay, …parsedFeatures} =
        parseFeaturesFilteredByAllowList(features);
  let windowOptions = {...DEFAULT_POPOUT_OPTIONS, ...parsedFeatures};
  if("number"==typeof parsedFeatures.left) windowOptions.x = parsedFeatures.left;
  if("number"==typeof parsedFeatures.top)  windowOptions.y = parsedFeatures.top;
  let existingWindow = popoutWindows[key];
  if(null != existingWindow)               // one window per key: focus, never duplicate
    return …(existingWindow.setAlwaysOnTop(!0), existingWindow.focus(), existingWindow.setAlwaysOnTop(!1)),
           {action:"deny"};
  …
  return {action:"allow", overrideBrowserWindowOptions:windowOptions};
}
```

Feature parsing: `features.split(",")` → `k=v`, with `"yes"/"no"` → booleans and numeric strings →
ints, filtered by `ALLOWED_FEATURES`. Later, `setupPopout(...)` registers the window under its key,
blocks navigation off-origin, and installs a **second** `setWindowOpenHandler` on the popout that
always denies (popouts cannot spawn popouts).

**Window title:** `"Discord Popout"` for every normal popout (`frame:false` on Windows → no title bar,
so the title only shows in taskbar/alt-tab). Only the special offscreen-overlay popout is retitled
`"Discord Overlay"` and gets `type:"toolbar", skipTaskbar:!0, transparent:!0, frame:!1`. The main
window's title does track the page (`mainWindow.on("page-title-updated",(e,title)=>{e.preventDefault();setMainWindowTitle(title)})`).

#### Related: frame views (do not confuse these with popouts)

`handleFrameViewWindowOpen(details, mainWebContents)` runs **before** the popout branch and handles
`frameView` shells used for Go Live *application streaming* / embedded activities:
`c.create(t,n).then(e=>{ … I.shell = window.open(e.url, e.name) … })` driven by
`frameViewPreload.js`, with offscreen rendering into a shared texture for the overlay. Not the normal
stream-viewer path — noted so it is not mistaken for the popout mechanism.

### 3.5 Per-stream volume / mute

**No `setStreamVolume`, no `streamVolume`, no per-stream volume store.** What exists is a **per-user**
volume/pan/mute, **parameterised by audio context** (`DEFAULT` = voice, `STREAM` = Go Live), where the
`STREAM` context has its own default gain. Web bundle @11,628,585 (voice store facade):

```js
getLocalVolume(e){
  let t = arguments.length>1 && void 0!==arguments[1] ? arguments[1] : e$.x.DEFAULT,
      n = t===e$.x.STREAM,
      i = t3(t).localVolumes[e];
  return null!=i ? i : (n ? 18 : 100)
}
getLocalPan(e){ … }   getInputVolume(){…} getOutputVolume(){…} getMode(){…}
```

Media-engine connection (web bundle @1,057,513 / @1,138,533):

```js
getLocalVolume(e){ let n=this.localVolumes[e];
  return null==n && (n = this.context===D.x.DEFAULT ? 100 : 18), (n??100)/100 }
setLocalVolume(e,t){ this.localVolumes[e]=t; try{ this.conn.setLocalVolume(e,this.getLocalVolume(e)) }
                     catch{ this.logger.warn(`Failed to set volume for user: ${e}: ${t}`) } }
setLocalPan(e,t,n){ this.localPans[e]={left:t,right:n}; this.conn.setLocalPan(e,t,n) }
computeLocalVolume(e){ let t=this.outputVolume*this.getLocalVolume(e)/100;
  return this.prioritySpeakers.size>0 && !this.prioritySpeakers.has(e) ? .1*t : t }
```

Mute, same shape (`f_00000b` @1,000,426 / @1,056,429 / @1,134,080):

```js
localMutes = {};   getLocalMute(e){ return this.localMutes[e]||!1 }
setLocalMute(e,t){ this.localMutes[e]=t; this.conn.setLocalMute(e,t); this.emit(u.y.LocalMute,e,t) }
// WebRTC impl:  setLocalMute(e,t){ this.localMutes[e]=t; null!=this.outputs[e] && (this.outputs[e].mute=this.selfDeaf||t); … }
// output creation:  n.volume = this.computeLocalVolume(e); n.mute = this.selfDeaf || this.localMutes[e]
```

Flux side (web bundle @2,587,507):

```js
setLocalVolume(e,t){ let n=…?! …:S.x.DEFAULT,
  i=(0,d.z)(t,n);
  a.h.dispatch({type:"AUDIO_SET_LOCAL_VOLUME", context:n, userId:e, volume:i}), L(e,n,i) }
```

and RPC exposure (web bundle @3,775,977) — the desktop RPC commands `SET_USER_VOICE_SETTINGS` /
`SET_USER_VOICE_SETTINGS_2` validate `{user_id, volume: 0..200, mute: boolean}` and call
`im.default.setLocalVolume(t,i)` / `im.default.toggleLocalMute(t)` (DEFAULT context).

Read-only accessor used by the RPC/video layer: `getUserOptions()` returns
`{id, ssrc, videoSsrc, videoSsrcs, rtxSsrc, mute:this.getLocalMute(e), volume:this.getLocalVolume(e)}`.

**Consequence for "mute that stream's audio":** the supported primitive for stream audio is
`setLocalVolume(streamerUserId, volume, STREAM)` / `setLocalMute(streamerUserId, STREAM)` — a
*per-user* control that can be aimed at the `STREAM` audio context, whose default is already 18/100.
It is **not** an independent slider per simultaneous stream; if the same user is both talking and
streaming, voice and stream audio are still two distinct contexts with two distinct volumes, which is
exactly what is needed. Whether the popout window's audio is rendered by the popout's own renderer or
by the opener (portal!) determines if muting must go through the media engine (likely) or could be
done per-window — see the open questions in §7.

### 3.6 Stream layout / grid

Call layout enum (web bundle @2,145,657, module `917550`):

```js
a = ((i={})[i.PLAY=0]="PLAY", i[i.SPECTATE=1]="SPECTATE", i),
s = ((r={})[r.FOCUSED=0]="FOCUSED", r[r.PIP=1]="PIP", r[r.GRID=2]="GRID", r);
```

Driven by flux (web bundle @2,619,761):

```js
updateLayout(e,t){let n=arguments.length>2?arguments[2]:l.BRT.APP;
  a.default.track(l.HAw.VIDEO_LAYOUT_TOGGLED,{video_layout:t,…(0,r.QS)(e)}),
  i.h.dispatch({type:"CHANNEL_RTC_UPDATE_LAYOUT", channelId:e, layout:t, appContext:n})}
popoutParticipant(e,t){ i.h.dispatch({type:"CHANNEL_RTC_POPOUT_PARTICIPANT", channelId:e, participantId:t}) }
returnParticipant(e,t){ i.h.dispatch({type:"CHANNEL_RTC_RETURN_PARTICIPANT", channelId:e, participantId:t}) }
```

`appContext` enum (`BRT`): `{APP:0, OVERLAY:1, POPOUT:2, CALL_TILE_POPOUT:3}` with string names
`{app, overlay, popout, call-tile-popout}` (module `8062`). Analytics sections include
`CHANNEL_CALL_VIDEO_GRID`, `CHANNEL_CALL_VIDEO_GRID_VIEW`, `CALL_TILE_CONTEXT_MENU`,
`CALL_TILE_POPPED_OUT`, `HD_STREAMING_POPOUT`, `STREAM_FEEDBACK_MODAL`.

---

## 4. Task 3 — main process: windows, open handling, Chromium switches

### 4.1 Main window (core `bundle.js` @188,393)

```js
mainWindowOptions = { width:…, height:…, minWidth:MIN_WIDTH, minHeight:MIN_HEIGHT,
  transparent:!1, frame:!1, resizable:!0, show:isVisible,
  webPreferences:{ enableBlinkFeatures:MAIN_WINDOW_BLINK_FEATURES,   // "EnumerateDevices,AudioOutputDevices"
    nodeIntegration:!1, sandbox:!1, preload:path.join(__dirname,"mainScreenPreload.js"),
    spellcheck:!0, contextIsolation:!0, additionalArguments, devTools:ENABLE_DEVTOOLS } }
```

```js
ENABLE_DEVTOOLS = "stable"!==buildInfo.releaseChannel
               || settings?.get("DANGEROUS_ENABLE_DEVTOOLS_ONLY_ENABLE_IF_YOU_KNOW_WHAT_YOURE_DOING", !1)
```

On stable (this install) that is **false**, so `webPreferences.devTools === false` for the main window
and the application menu's DevTools items are compiled out:

```js
let enableDevtoolsSetting = global.appSettings.get("DANGEROUS_ENABLE_DEVTOOLS_ONLY_ENABLE_IF_YOU_KNOW_WHAT_YOURE_DOING",!1),
    enableDevtools = "stable"!==buildInfo.releaseChannel || enableDevtoolsSetting,
    createApplicationMenu = __webpack_require__(3122);
electron_1.Menu.setApplicationMenu(createApplicationMenu(enableDevtools))
```

Also present: `tryLoadStaffDevToolsModule(mainWindow, WEBAPP_ENDPOINT)` behind
`_STAFF_DEV_TOOLS_KEY` (staff-only devtools injection), and `mainWindow.webContents.on("devtools-opened"/"devtools-closed")`
forwarding `WINDOW_DEVTOOLS_OPENED/CLOSED` to the renderer.

### 4.2 Chromium switches Discord sets (bootstrapper `app_asar\bundle.js` @17,414–20,079)

```js
app.commandLine.appendSwitch("autoplay-policy","no-user-gesture-required");

let disabledFeatures = ["WinRetrieveSuggestionsOnlyOnDemand","HardwareMediaKeyHandling",
  "MediaSessionService","UseEcoQoSForBackgroundProcess","IntensiveWakeUpThrottling",
  "AllowAggressiveThrottlingWithWebSocket"];
// darwin<24: += ScreenCaptureKitMac*, WarmScreenCaptureSonoma, UseSCContentSharingPicker
// linux:      += WaylandWpColorManagerV1
// win32:       appendSwitch("disable-background-timer-throttling");
//              appendSwitch("disable-renderer-backgrounding");
app.commandLine.appendSwitch("disable-features", disabledFeatures.join(","));

if(win32 && settings.get("DESKTOP_FULLSCREEN_POPUP_OCCLUSION",!1)===!0){
  let enabledFeatures = app.commandLine.getSwitchValue("enable-features");
  app.commandLine.appendSwitch("enable-features",
    [enabledFeatures,"DiscordFullscreenPopupOcclusion"].filter(f=>""!==f).join(",")) }

if(settings.get("DESKTOP_TTI_REMOVE_V8_CACHE_CLEAR",!1)===!0)
  app.commandLine.appendSwitch("js-flags","--verify-snapshot-checksum");

if(win32){ app.commandLine.appendSwitch("enable-h264-mf");
           app.commandLine.appendSwitch("enable-h264-mf-zero-copy") }

// linux only: enable-libopenh264 + openh264-library-path
// GPU workaround table: appendSwitch(<gpu workaround switch>,"1") for matched vendor/device ids
// Sentry integration: appendSwitch("enable-features","DocumentPolicyIncludeJSCallStacksInCrashReports")
```

### 4.3 The `settings.json` switch allow-list — **this is what stops you**

```js
let settings1 = appSettings.getSettings(),
    validSwitches = { disable_accelerated_h264_decode:1, disable_accelerated_h264_encode:1,
      disable_accelerated_hevc_decode:1, disable_d3d11:1, disable_d3d11_video_decoder:1,
      disable_decode_swap_chain:1, disable_dxgi_zero_copy_video:1,
      disable_dynamic_video_encode_framerate_update:1, disable_media_foundation_clear_playback:1,
      disable_media_foundation_frame_size_change:1, disable_metal:1, disable_nv12_dxgi_video:1,
      force_high_performance_gpu:1, force_low_power_gpu:1 },
    rawSwitches = settings1?.get("chromiumSwitches",[]), switches=[];
for(let s of (Array.isArray(rawSwitches) ? switches=rawSwitches
              : "object"==typeof rawSwitches && null!==rawSwitches && (switches=Object.keys(rawSwitches)),
              switches))
  0 !== validSwitches[s] && app.commandLine.appendSwitch(s);
```

Only 14 GPU/codec switches. `chromiumSwitches: {"remote-debugging-port": 9222}` is **silently
discarded** (`0 !== validSwitches["remote-debugging-port"]` → `0 !== undefined` → `true` → the
condition is false → not appended; note it also uses `appendSwitch(s)` with **no value**, so it
could not carry a port anyway). This install's `settings.json` currently has `"chromiumSwitches": {}`.

### 4.4 Nothing explicitly blocks `--remote-debugging-port`

`remote-debugging` / `remote_debugging` do **not** appear anywhere in `app_asar\bundle.js`,
`core_asar\bundle.js`, `mainScreenPreload.js` or `frameViewPreload.js` (0 occurrences each). Chromium
parses `--remote-debugging-port` from the real process command line before app code runs, so passing
it to `Discord.exe` is not intercepted. The practical blockers are:

1. **Single-instance lock** (bootstrapper @22,362):

   ```js
   let allowMultipleInstances = hasArgvFlag("--multi-instance"),
       isFirstInstance = !!allowMultipleInstances || app.requestSingleInstanceLock();
   …
   allowMultipleInstances || app.on("second-instance", (_event,args,_cwd)=>{
     if(null!=args && args.indexOf("--squirrel-uninstall")>-1) return void app.quit();
     let url = extractUrlFromArgs(args); null!=url ? openOrQueueUrl(url) : … })
   ```

   A second launch **exits and forwards only the URL argument** to the running instance. The port flag
   is therefore ignored until every Discord process (all 6 here) has exited.

2. **`devTools:false`** on the main window's `webPreferences` (stable default). Electron's remote
   debugging surfaces targets regardless, but per-WebContents DevTools is disabled; the safest
   combination is the settings key below **plus** the port flag.

3. Recognised argv flags (whitelist-ish, for reference): `--localdev`, `--multi-instance`,
   `--exit-immediately`, `--start-minimized`, `--start-inactive`, `--overlay-host`,
   `--url <url>`, `discord://…`. Squirrel's `Update.exe` launches `Discord.exe` without args, so the
   flag must go on `Discord.exe` directly.

4. Environment overrides that exist: `DISCORD_WEBAPP_ENDPOINT`, `DISCORD_NETWORK_DEBUG_LOG`,
   `DISCORD_DISABLE_RESTART`. `--exit-immediately`, `--start-minimized`, `--start-inactive`,
   `--url` behave as named.

### 4.5 Nothing blocks popup windows

The only gate is the `DISCORD_` prefix + same-origin `discord.com` + `pathname === "/popout"` check
shown in §3.4, and it **allows** (`action:"allow"`), it does not block. Outbound navigation is blocked
inside both main and popout windows (`will-navigate` origin check), and any preload/native bridge is
`contextIsolation:true` with `nodeIntegration:false`.

Chromium's own popup blocker still applies to `window.open` calls **without transient user
activation** — programmatic `window.open` from a CDP `Runtime.evaluate` needs `userGesture:true`
(or a `--disable-popup-blocking` style approach).

---

## 5. Feature flags visible locally

`settings.json` (read-only copy) contains **no** stream/popout/grid experiment flags. Relevant keys:

```json
{ "IS_MAXIMIZED": true, "WINDOW_BOUNDS": {"x":2240,"y":139,"width":1280,"height":720},
  "enableHardwareAcceleration": false, "chromiumSwitches": {}, "audioSubsystem": "experimental",
  "useLegacyAudioDevice": false, "BACKGROUND_COLOR": "#121214", "offloadAdmControls": true,
  "openH264Enabled": true, "asyncVideoInputDeviceInit": true,
  "DESKTOP_FULLSCREEN_POPUP_OCCLUSION": true,
  "DESKTOP_TTI_REMOVE_V8_CACHE_CLEAR": false, "DESKTOP_TTI_*": "…" }
```

Notable settings keys read by the code (not present in this file, so defaults apply):

| Key | Effect |
|---|---|
| `DANGEROUS_ENABLE_DEVTOOLS_ONLY_ENABLE_IF_YOU_KNOW_WHAT_YOURE_DOING` | sets `webPreferences.devTools` for the main window **and** enables DevTools in the app menu on stable |
| `chromiumSwitches` | filtered through the 14-switch GPU/codec allow-list |
| `WEBAPP_ENDPOINT`, `WEBAPP_PATH`, `enableConferenceMode` | override the loaded URL (`https://discord.com` + `/app?_=<ts>`) |
| `MIN_WIDTH`/`MIN_HEIGHT` | main window minimums (940×500 default) |
| `DESKTOP_FULLSCREEN_POPUP_OCCLUSION` | appends Chromium feature `DiscordFullscreenPopupOcclusion` |
| `enableHardwareAcceleration` | calls `app.disableHardwareAcceleration()` when false |

App-side feature/experiment names in the cached bundle related to streaming/popouts:

```
2026-04-overlay-streamer-mode            2026-10-web-streaming-optimizations
2026-05-global-soundboard-wheel-popout   2026-11-stream-drawing
2026-06-clickstream-analytics            2026-11-stream-drawing-guild
2026-09-mobile-request-to-stream
2026-09-request-to-stream-go-live-modal  native-module feature "popout_windows"
2026-09-request-to-stream-new-entry-point (BYE.POPOUT_WINDOWS, gated by isPlatformEmbedded)
2026-10-request-to-stream-non-games
```

The one hard popout gate in the web client:

```js
// web bundle @4,513,248
n.d(t,{},{G:function(){ let e=i.isPlatformEmbedded && r.Ay.supportsFeature(a.BYE.POPOUT_WINDOWS);
                      return !i.isPlatformEmbedded || e }})
// @9,138,479, POPOUT_WINDOW_OPEN handler:
if(A.isPlatformEmbedded && !f.Ay.supportsFeature(I.BYE.POPOUT_WINDOWS))
  throw Error("Popout windows not supported on this native module version!");
```

`discord_desktop_core` on this install does advertise the `popout_windows` native feature (the popout
manager exists and `handleOpenChannelCallPopout` etc. are wired), so popouts are available.

The only on-disk experiment payload (`Service Worker\CacheStorage\…\experiments`) is a
**libdiscore/mobile** snapshot and is irrelevant to desktop streaming.

---

## 6. Implications for automation

### 6.1 What cannot work

- **Patching the UI is not viable.** The UI is remote code; the local copy is a Chromium HTTP-cache
  artifact that Discord revalidates/re-fetches, is not loaded from `app.asar`, and carries no integrity
  to exploit from the file side either. Editing `Cache_Data` is fragile, unversioned, and would be
  overwritten; `app.asar` contains no UI to patch.
- **`settings.json` cannot enable a debug port.** `chromiumSwitches` is filtered by a 14-entry
  GPU/codec allow-list and appends switches without values.
- **No supported "watch stream in popout" command exists.** There is no CLI, no deep link
  (`discord://` is only used for URL/join handling), and no RPC command for popouts. The only in-app
  trigger is a flux action dispatched by UI code.
- **No literal "Watch Stream" string** exists in the cached bundle, so automation must target the
  *actions/stores*, not label text (see §6.4 on i18n).

### 6.2 The realistic control surface: CDP attached to the running client

1. Fully quit Discord (required: single-instance lock), then start `Discord.exe` directly with
   `--remote-debugging-port=<port>` (optionally also set
   `DANGEROUS_ENABLE_DEVTOOLS_ONLY_ENABLE_IF_YOU_KNOW_WHAT_YOURE_DOING: true` in `settings.json` to
   clear the `devTools:false` preference).
   *This session was not allowed to restart Discord, so this remains untested here — and
   `DevToolsActivePort` shows no listener today.*
2. Attach to the `page` target whose URL is `https://discord.com/app?_=…` (the main window).
3. All popout windows then appear as additional page targets at `https://discord.com/popout`, and each
   can be enumerated/tiled with `Browser.getWindowForTarget` + `Browser.setWindowBounds`
   (`windowState:"normal"`, `left/top/width/height`). All popouts share the title "Discord Popout"
   and are frameless, so **identify windows by target id / `window.name` (the `DISCORD_*` key)**, not
   by title.

### 6.3 Opening one popout per streaming friend

Two options, in order of robustness:

**(a) Invoke the app's own action creators** (preferred). Layout is stable and identified by string
constants, not minified names, so a small resolver can find the webpack chunk by its `webpackId` or
by the string `POPOUT_WINDOW_OPEN`, then call the action creator rather than raw `window.open`:

```
dispatch CALL_TILE_POPOUT_WINDOW_OPEN { channelId, participantId }   // -> DISCORD_CALL_TILE_POPOUT_<channelId>_<participantId>
dispatch CHANNEL_CALL_POPOUT_WINDOW_OPEN { channel }                 // -> DISCORD_CHANNEL_CALL_POPOUT
dispatch POPOUT_WINDOW_OPEN { key, features, render }                // generic
```

This matters because the popout shell is opened by the store handler while the **content** is a React
portal rendered by the opener; a bare `window.open("/popout", key, …)` creates an empty shell with no
render callback registered.

**(b) Raw `window.open` from the page** — the main process will allow it if and only if:

```
name  = "DISCORD_<anything>"                // prefix check, case sensitive
url   = relative "/popout" (resolves against https://discord.com)   // pathname must be exactly /popout
features = "width=854,height=480,left=…,top=…,resizable=yes"        // filtered by ALLOWED_FEATURES
```

`window.open` needs transient activation → evaluate with `userGesture:true`. One window per key: an
existing key is focused rather than duplicated (good for idempotent runs), so give each stream a
distinct key or reuse the app's `DISCORD_CALL_TILE_POPOUT_<channelId>_<participantId>` scheme.

Then start each stream with the flux action (web bundle @2,759,553):

```js
dispatch({type:"STREAM_WATCH", streamKey, allowMultiple:true, analyticsLocations})
```

with `streamKey` from `getStreamForUser(userId, guildId)` → `(0,dQ._z)(stream)` and `allowMultiple`
`true` when more than one non-self stream is active in the channel — i.e. the same thing the in-app
"eye" button does (`A9(stream,{forceMultiple:true})`). Note `STREAM_WATCH` is per *channel connection*:
it selects the participant on the channel's RTC connection, so "one window per friend" and "one
concurrently selected stream per voice channel" interact — the call-tile popout path
(`CALL_TILE_POPOUT`) is the one that pins a specific participant per window, which is what a tiling
tool should use.

### 6.4 Per-stream audio: what to call

- There is a real per-context audio control: `setLocalVolume(userId, volume, context)` and
  `toggleLocalMute(userId, context)` / `setLocalMute(userId, bool, context)` with
  `context ∈ {DEFAULT, STREAM}`; store action `AUDIO_SET_LOCAL_VOLUME {context,userId,volume}`;
  stream context default gain is **18 %** vs **100 %** for voice.
- To mute a stream's audio: `setLocalMute(streamerId, true, STREAM)` (or set STREAM volume to 0).
  To mute the streamer's voice as well, also use the DEFAULT context.
- There is **no** independent persisted "per-stream volume" store and no "Stream Volume" UI label in
  the cached bundle, so a tool cannot rely on a settings key or a slider element; it must call the
  media engine / store action through CDP.
- The app also exposes the same primitive over its **local RPC** bus
  (`SET_USER_VOICE_SETTINGS` / `SET_USER_VOICE_SETTINGS_2`: `{user_id, volume 0..200, mute}`, RPC
  scope `RPC_VOICE_WRITE`), but that handler uses the DEFAULT context only.
- Whether a popped-out stream's audio is produced by the popout's renderer or by the opener (because
  the DOM is portalled and the audio element is created in the opener's JS context) is **not
  determined** here; the media-engine route in §6.4 is context-keyed and therefore independent of
  that detail. A fallback worth testing is muting at the Windows audio-session level per renderer
  process.

### 6.5 Window tiling

- Enumerate CDP page targets; the popout targets all sit at `https://discord.com/popout`; read
  `window.name` (=== the `DISCORD_*` key) via CDP to map target → friend/participant.
- Use `Browser.getWindowForTarget` + `Browser.setWindowBounds` to set exact `left/top/width/height`
  (no OS-level window API needed, no `SetWindowPos` fragility).
- Popouts are `frame:false`, `minWidth:320`, `minHeight:180`, `backgroundColor:#2f3136`; pass desired
  geometry in the `window.open` feature string (`left/top/width/height/resizable/alwaysOnTop` are all
  in `ALLOWED_FEATURES`) if you want the first placement to be correct.
- A grid of N streams: the app's own `GRID` layout (`CHANNEL_RTC_UPDATE_LAYOUT`, enum
  `{FOCUSED:0,PIP:1,GRID:2}`) only tiles *within* one call window; per-window tiling is the tool's job.

### 6.6 Constraints / cautions

- Requires a Discord restart → user-visible, and would discard the current 6-process session state.
- Everything above is client-side automation of a live session; it can break on any client update
  (bundle hash changes; state/action type strings like `STREAM_WATCH`, `POPOUT_WINDOW_OPEN`,
  `CALL_TILE_POPOUT_WINDOW_OPEN` and the `/popout` route are the stable anchors).
- Read-only boundary respected here: no writes to `%APPDATA%\discord` or `%LOCALAPPDATA%\Discord`,
  no process was started or killed, no `--remote-debugging-port` attempt was made.

---

## 7. Open questions / not determined

1. **English UI labels** — the cached bundles ship an empty i18n table (`messages:{}`), so "Watch
   Stream" as a literal cannot be confirmed. Anchor automation on action/store identifiers instead.
2. **`PopoutWindowCallTile` component source** — lives in a lazy chunk (webpackId 403254) that is not
   in the local cache; its exact streaming behaviour (does it show the Go Live video, and at what
   layout) is inferred from the props `{windowKey, channelId, participantId}` and the
   `CHANNEL_RTC_POPOUT_PARTICIPANT` action, not read.
3. **Audio ownership of a popped-out stream** (popout renderer vs opener renderer) — affects whether
   media-engine muting, per-window OS muting, or both is the right tool.
4. **CDP availability on this exact build** — `webPreferences.devTools:false` on stable plus no
   explicit `remote-debugging` handling suggests `--remote-debugging-port` will work once Discord is
   restarted, but it could not be verified without restarting the client.
5. **Whether `STREAM_WATCH` can hold multiple simultaneous selections per RTC connection** — the
   `allowMultiple` flag and the separate `CALL_TILE_POPOUT` path suggest the per-participant popout
   path is the intended way to view several streams at once; the exact UI limits were not exercised.

---

## 8. Reproducibility — scripts and artifacts

All under `C:\Users\JR\Documents\deepseek-harness\default-workspace\discord-multistream\`:

| File | Purpose |
|---|---|
| `scratch\asar.py` | minimal read-only ASAR parser: `tree` / `list` / `extract` / `cat` |
| `scratch\cache_copy.py` | share-mode (`ctypes CreateFileW`) copy of locked Chromium cache files + inventory |
| `scratch\cache_scan.py` | scans cache entries for embedded URLs |
| `scratch\cache_key.py` | reports head/tail of each entry (the cache key / sourceMappingURL is at the tail) |
| `scratch\ctx.py`, `scratch\hunt.py` | term-context extractors used for the snippets above |
| `scratch\app_asar\` | extracted `resources\app.asar` (9 files) |
| `scratch\core_asar\` | extracted `modules\discord_desktop_core-1\...\core.asar` (5 files) |
| `scratch\cache_raw\` | byte copies of all 162 cache entries (78 MB) — includes `f_00000b`/`f_000090`, the two web client bundles |
| `scratch\cache_inventory.txt`, `scratch\web_ctx.txt` | generated inventories / context dumps |

Python used: `C:\Users\JR\.dsh\dsh-runtimes\dsh-primary-runtime\dependencies\python\python.exe`
(stdlib only — no third-party packages were installed).
