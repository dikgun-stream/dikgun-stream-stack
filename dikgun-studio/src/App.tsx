import { useEffect, useState } from "react";
import { invoke } from "@tauri-apps/api/core";
import { listen } from "@tauri-apps/api/event";

type Log = { t: string; text: string; kind?: "ok" | "err" };

function now() {
  return new Date().toTimeString().slice(0, 8);
}

export default function App() {
  const [tab, setTab] = useState<"live" | "clips" | "display" | "log">("live");
  const [log, setLog] = useState<Log[]>([]);
  const [stack, setStack] = useState<any>(null);
  const [cc, setCc] = useState<any>(null);
  const [scenes, setScenes] = useState<string[]>([]);
  const [currentScene, setCurrentScene] = useState("");
  const [obsOut, setObsOut] = useState<any>(null);
  const [tlScenes, setTlScenes] = useState<string[]>([]);
  const [clips, setClips] = useState<any[]>([]);
  const [clipDir, setClipDir] = useState("Q:\\Game Clips");
  const [camera, setCamera] = useState(true);
  const [watch, setWatch] = useState(false);
  const [goLive, setGoLive] = useState({ twitch: false, tiktok: true, title: "DikGun LIVE", tlScene: "" });
  const [busy, setBusy] = useState("");
  const [screen, setScreen] = useState<any>(null);
  const [screenMon, setScreenMon] = useState(0);
  const [screenMatch, setScreenMatch] = useState(true);
  const [screenTikTok, setScreenTikTok] = useState(false);

  const refreshScreen = async () => {
    try {
      const v: any = await invoke("screen_list");
      setScreen(v);
    } catch (e) {
      addLog(`screen list failed: ${e}`, "err");
    }
  };

  const addLog = (text: string, kind?: "ok" | "err") =>
    setLog((l) => [...l.slice(-300), { t: now(), text, kind }]);

  const refresh = async () => {
    try {
      const s: any = await invoke("stack_status");
      setStack(s);
      setCc(s?.cc ?? null);
    } catch (e) {
      addLog(`stack status failed: ${e}`, "err");
    }
    try {
      const v: any = await invoke("obs_request", {
        requestType: "GetSceneList",
        data: {},
      });
      const names = (v?.scenes ?? []).map((x: any) => x.sceneName ?? x);
      setScenes(names);
      const cur: any = await invoke("obs_request", {
        requestType: "GetCurrentProgramScene",
        data: {},
      });
      setCurrentScene(cur?.currentProgramSceneName ?? "");
      const st: any = await invoke("obs_request", {
        requestType: "GetStreamStatus",
        data: {},
      });
      const vc: any = await invoke("obs_request", {
        requestType: "GetVirtualCamStatus",
        data: {},
      });
      const rb: any = await invoke("obs_request", {
        requestType: "GetReplayBufferStatus",
        data: {},
      });
      setObsOut({ stream: st, vcam: vc, replay: rb });
    } catch {
      /* OBS not connected yet */
    }
  };

  const refreshClips = async () => {
    try {
      const v: any = await invoke("scan_clips", { dir: clipDir });
      setClips(v?.clips ?? []);
    } catch (e) {
      addLog(`scan clips failed: ${e}`, "err");
    }
  };

  useEffect(() => {
    refresh();
    refreshClips();
    refreshScreen();
    const t = setInterval(refresh, 4000);
    const t2 = setInterval(refreshClips, 8000);
    const un1 = listen("clip-converted", (ev: any) => {
      addLog(
        ev.payload?.error
          ? `autoclip FAILED ${ev.payload.input}: ${ev.payload.error}`
          : `autoclip → ${ev.payload.output}`,
        ev.payload?.error ? "err" : "ok",
      );
      refreshClips();
    });
    const un2 = listen("clip-watch-state", (ev: any) => {
      setWatch(!!ev.payload?.running);
    });
    return () => {
      clearInterval(t);
      clearInterval(t2);
      un1.then((f) => f());
      un2.then((f) => f());
    };
  }, [clipDir]);

  const run = async (label: string, fn: () => Promise<any>, ok?: string) => {
    setBusy(label);
    try {
      const v = await fn();
      addLog(ok ?? `${label}: ${JSON.stringify(v).slice(0, 200)}`, "ok");
      refresh();
    } catch (e) {
      addLog(`${label} failed: ${e}`, "err");
    } finally {
      setBusy("");
    }
  };

  const ccPost = (path: string, body: any) => invoke("cc_post", { path, body });
  const ccGet = (path: string) => invoke("cc_get", { path });

  const ports = stack?.ports ?? {};

  return (
    <div className="app">
      <aside className="side">
        <div className="brand">DikGun Studio</div>
        <nav>
          <button className={tab === "live" ? "active" : ""} onClick={() => setTab("live")}>
            🎛️ Live
          </button>
          <button className={tab === "clips" ? "active" : ""} onClick={() => setTab("clips")}>
            ✂️ Clips & Edit
          </button>
          <button className={tab === "display" ? "active" : ""} onClick={() => { setTab("display"); refreshScreen(); }}>
            🖥 Display
          </button>
          <button className={tab === "log" ? "active" : ""} onClick={() => setTab("log")}>
            📜 Log
          </button>
        </nav>
        <div className="ports">
          {Object.entries(ports).map(([k, v]) => (
            <div key={k} className="port">
              <span className={v ? "dot on" : "dot"} />
              {k.replace(/_/g, " ")}
            </div>
          ))}
        </div>
      </aside>

      <main>
        {tab === "live" && (
          <div className="grid">
            <section className="card wide">
              <h2>Stack</h2>
              <div className="row">
                <button disabled={!!busy} onClick={() => run("start stack", () => invoke("start_stack"))}>
                  ▶ Start stack
                </button>
                <button disabled={!!busy} onClick={() => run("STREAM MODE", () => ccPost("/api/streammode/start", { camera, launch: true }))}>
                  🎬 STREAM MODE
                </button>
                <span className="muted">CC: {cc ? "online" : "offline"} · tunnel: {cc?.tunnel?.reachable ? "reachable" : "—"}</span>
              </div>
            </section>

            <section className="card">
              <h2>OBS</h2>
              <div className="row">
                <select value={currentScene} onChange={(e) => setCurrentScene(e.target.value)}>
                  <option value="">scene…</option>
                  {scenes.map((s) => (
                    <option key={s} value={s}>
                      {s}
                    </option>
                  ))}
                </select>
                <button
                  disabled={!!busy || !currentScene}
                  onClick={() =>
                    run(
                      `OBS scene -> ${currentScene}`,
                      () => invoke("obs_set_scene", { name: currentScene }),
                      "scene switched",
                    )
                  }
                >
                  Switch
                </button>
              </div>
              <div className="row">
                <button
                  disabled={!!busy}
                  onClick={() =>
                    run(
                      obsOut?.stream?.outputActive ? "stop stream" : "start stream",
                      () =>
                        invoke("obs_request", {
                          requestType: obsOut?.stream?.outputActive ? "StopStream" : "StartStream",
                          data: {},
                        }),
                    )
                  }
                >
                  {obsOut?.stream?.outputActive ? "■ Stop stream" : "▶ Start stream"}
                </button>
                <button
                  disabled={!!busy}
                  onClick={() =>
                    run(
                      "toggle vcam",
                      () =>
                        invoke("obs_request", {
                          requestType: obsOut?.vcam?.outputActive ? "StopVirtualCam" : "StartVirtualCam",
                          data: {},
                        }),
                    )
                  }
                >
                  {obsOut?.vcam?.outputActive ? "VCam ON" : "VCam OFF"}
                </button>
                <button disabled={!!busy} onClick={() => run("save clip", () => invoke("obs_save_clip"))}>
                  ⭘ Save clip
                </button>
              </div>
              <div className="muted">
                streaming: {obsOut?.stream?.outputActive ? "yes" : "no"} · replay: {obsOut?.replay?.outputActive ? "on" : "off"}
              </div>
            </section>

            <section className="card">
              <h2>TikTok LIVE Studio</h2>
              <div className="row">
                <select value={goLive.tlScene} onChange={(e) => setGoLive({ ...goLive, tlScene: e.target.value })}>
                  <option value="">TL scene…</option>
                  {[
                    "GAME_Tarkov",
                    "GAME_Deadlock",
                    "GAME_Apex",
                    "CODE_Live",
                    "JC_Talking",
                    "SCREEN_Work",
                    "SHOW_BRB",
                    "SHOW_Clips",
                    "SHOW_Ending",
                    "SHOW_StartingSoon",
                  ].map((s) => (
                    <option key={s} value={s}>
                      {s}
                    </option>
                  ))}
                </select>
                <button
                  disabled={!!busy || !goLive.tlScene}
                  onClick={() => run(`TL scene -> ${goLive.tlScene}`, () => ccPost("/api/tl/scene", { name: goLive.tlScene }))}
                >
                  Switch
                </button>
              </div>
              <div className="row">
                <button disabled={!!busy} onClick={() => run("TL launch", () => ccPost("/api/tl/launch", {}))}>
                  ▶ Launch
                </button>
                <button
                  disabled={!!busy}
                  onClick={() => run("TL pre-live panel", () => ccPost("/api/tl/golive/prepare", { title: goLive.title }))}
                >
                  Panel + title
                </button>
                <button
                  className="danger"
                  disabled={!!busy}
                  onClick={() => run("TL GO LIVE", () => ccPost("/api/tl/golive/start", {}))}
                >
                  🔴 GO LIVE
                </button>
              </div>
            </section>

            <section className="card wide">
              <h2>Unified GO LIVE</h2>
              <div className="row">
                <label>
                  <input type="checkbox" checked={goLive.twitch} onChange={(e) => setGoLive({ ...goLive, twitch: e.target.checked })} />
                  Twitch H
                </label>
                <label>
                  <input type="checkbox" checked={goLive.tiktok} onChange={(e) => setGoLive({ ...goLive, tiktok: e.target.checked })} />
                  TikTok
                </label>
                <input
                  style={{ flex: 1 }}
                  value={goLive.title}
                  onChange={(e) => setGoLive({ ...goLive, title: e.target.value })}
                  placeholder="LIVE title"
                />
                <button
                  className="go"
                  disabled={!!busy}
                  onClick={() =>
                    run(
                      "GO LIVE",
                      () =>
                        ccPost("/api/golive", {
                          obs_scene: currentScene,
                          tl_scene: goLive.tlScene,
                          twitch: { h: goLive.twitch, v: false },
                          youtube: { h: false, v: false },
                          tiktok: goLive.tiktok,
                          camera,
                          title: goLive.title,
                        }),
                      "GO LIVE started - watch the log",
                    )
                  }
                >
                  🚀 GO LIVE
                </button>
                <button className="danger" disabled={!!busy} onClick={() => run("stop all", () => ccPost("/api/golive/stop-all", {}))}>
                  ■ STOP ALL
                </button>
              </div>
            </section>
          </div>
        )}

        {tab === "clips" && (
          <div className="grid">
            <section className="card wide">
              <h2>Clip folder</h2>
              <div className="row">
                <input style={{ flex: 1 }} value={clipDir} onChange={(e) => setClipDir(e.target.value)} />
                <button disabled={!!busy} onClick={() => refreshClips()}>
                  ↻ Scan
                </button>
                <button disabled={!!busy} onClick={() => run("convert all", () => invoke("convert_all_clips", { dir: clipDir, camera }))}>
                  Convert all
                </button>
                <label>
                  <input
                    type="checkbox"
                    checked={camera}
                    onChange={(e) => setCamera(e.target.checked)}
                  />{" "}
                  facecam
                </label>
                <label>
                  <input
                    type="checkbox"
                    checked={watch}
                    onChange={(e) => {
                      const on = e.target.checked;
                      setWatch(on);
                      invoke("set_clip_watch", { dir: clipDir, on }).then(() => addLog(`autoclip watch ${on ? "ON" : "OFF"}`));
                    }}
                  />{" "}
                  auto-convert new clips
                </label>
              </div>
              <table>
                <thead>
                  <tr>
                    <th>clip</th>
                    <th>MB</th>
                    <th>vertical</th>
                    <th />
                  </tr>
                </thead>
                <tbody>
                  {clips.slice(0, 40).map((c) => (
                    <tr key={c.path}>
                      <td>{c.name}</td>
                      <td>{c.size_mb.toFixed(1)}</td>
                      <td>{c.vertical ? "✓" : ""}</td>
                      <td>
                        {!c.vertical && (
                          <button
                            disabled={!!busy}
                            onClick={() =>
                              run(
                                `convert ${c.name}`,
                                () => invoke("clip_to_vertical", { input: c.path, outDir: clipDir, camera, bitrate: "12M", preset: "p4" }),
                              )
                            }
                          >
                            → vertical
                          </button>
                        )}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </section>
          </div>
        )}

        {tab === "display" && (
          <div className="grid">
            <section className="card wide">
              <h2>Monitors — screen presets (dikgun-display)</h2>
              <div className="row">
                {(screen?.monitors ?? []).map((m: any) => (
                  <button
                    key={m.index}
                    className={screenMon === m.index ? "active" : ""}
                    onClick={() => setScreenMon(m.index)}
                    title={m.device}
                  >
                    <b>{m.name}</b> · {m.vendor} {m.code} · {m.width}×{m.height} @ {m.hz} Hz
                    {m.primary ? " · primary" : ""}
                    {m.active ? ` · ${m.active}` : ""}
                  </button>
                ))}
                {!screen && <span className="muted">loading…</span>}
              </div>
              <div className="row">
                {(screen?.presets ?? []).map((p: any) => (
                  <button
                    key={p.id}
                    disabled={!!busy}
                    onClick={() =>
                      run(
                        `screen ${p.id}`,
                        async () => {
                          const r = await invoke("screen_apply", { preset: p.id, monitor: screenMon });
                          if (screenMatch) {
                            await invoke("screen_match", { preset: p.id, tiktok: screenTikTok });
                          }
                          refreshScreen();
                          return r;
                        },
                        `${p.name} applied${screenMatch ? " + stream match" : ""}`,
                      )
                    }
                  >
                    {p.name} <span className="muted">{p.hint}</span>
                  </button>
                ))}
              </div>
              <div className="row">
                <label>
                  <input type="checkbox" checked={screenMatch} onChange={(e) => setScreenMatch(e.target.checked)} />
                  Match stream when a preset is applied (OBS RT Gamma)
                </label>
                <label>
                  <input type="checkbox" checked={screenTikTok} onChange={(e) => setScreenTikTok(e.target.checked)} />
                  also TikTok LIVE Studio colour adjust
                </label>
                <button
                  disabled={!!busy}
                  onClick={() =>
                    run(
                      "screen match",
                      () =>
                        invoke("screen_match", {
                          preset: screen?.monitors?.[screenMon]?.active ?? "night",
                          tiktok: screenTikTok,
                        }),
                    )
                  }
                >
                  Re-apply stream match
                </button>
              </div>
              <div className="muted">
                The monitor preset is a gamma ramp on the display itself — a capture never sees it. “Match stream” lifts the
                OBS game-capture colour filter (RT Gamma) to the same look; Gamma 1 uses your known-good day-lift values.
              </div>
            </section>
          </div>
        )}

        {tab === "log" && (
          <section className="card wide">
            <h2>Log</h2>
            <div className="log">
              {log.map((l, i) => (
                <div key={i} className={l.kind === "err" ? "err" : ""}>
                  <span className="muted">{l.t}</span> {l.text}
                </div>
              ))}
            </div>
          </section>
        )}
      </main>
    </div>
  );
}
