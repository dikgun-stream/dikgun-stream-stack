#!/usr/bin/env python3
"""Live inspection of the Discord renderer (dev tool, read-only).

Run after Discord is started with CDP:
    python probe.py
"""

from __future__ import annotations

import json
import sys

import cdp

STATE_JS = r"""
const out = { href: location.href, title: document.title, readyState: document.readyState };

// ---- webpack registry -------------------------------------------------------
out.wpGlobal = typeof webpackChunkdiscord_app;
let req = null;
try {
  webpackChunkdiscord_app.push([[Symbol('probe')], {}, (r) => { req = r; }]);
  webpackChunkdiscord_app.pop();
} catch (e) { out.wpError = String(e); }

const mods = [];
if (req && req.c) {
  for (const id of Object.keys(req.c)) {
    try {
      const mod = req.c[id];
      const e = mod && mod.exports;
      if (e) mods.push([id, e]);
    } catch (e) { /* module not initialized */ }
  }
}
out.modules = mods.length;

function findByProps(...names) {
  for (const [, e] of mods) {
    if (e == null) continue;
    let ok = true;
    for (const n of names) { if (!(n in e)) { ok = false; break; } }
    if (ok) return e;
  }
  return null;
}

// ---- current user / voice channel ------------------------------------------
try {
  const u = findByProps('getCurrentUser')?.getCurrentUser();
  out.me = u ? { id: u.id } : null;
} catch (e) { out.meErr = String(e); }

try {
  const sel = findByProps('getVoiceChannelId');
  out.voiceChannelId = sel ? (sel.getVoiceChannelId() || null) : null;
} catch (e) { out.voiceErr = String(e); }

if (out.voiceChannelId) {
  try {
    const ch = findByProps('getChannel')?.getChannel(out.voiceChannelId);
    if (ch) out.voiceChannel = { id: ch.id, name: ch.name, guildId: ch.guild_id };
  } catch (e) { out.chErr = String(e); }
  try {
    const vs = findByProps('getVoiceStatesForChannel')?.getVoiceStatesForChannel(out.voiceChannelId);
    if (vs) out.voiceStates = Object.values(vs).map(v => ({
      userId: v.userId,
      stream: v.self_stream ? true : false,
      video: v.self_video ? true : false,
      selfMute: v.self_mute,
      selfDeaf: v.self_deaf,
    }));
  } catch (e) { out.vsErr = String(e); }
}

// ---- modules that mention streams / popouts --------------------------------
const cand = [];
for (const [id, e] of mods) {
  if (e == null) continue;
  let keys;
  try { keys = Object.keys(e); } catch { continue; }
  const hit = keys.filter(k => /stream|popout/i.test(k));
  if (hit.length) cand.push({ id, keys: hit.slice(0, 12) });
}
out.candidateCount = cand.length;
out.candidates = cand.slice(0, 60);

// ---- stream-specific helpers, if present ------------------------------------
const streamApi = {};
for (const [id, e] of mods) {
  if (e == null || typeof e !== 'object') continue;
  if (typeof e.getStreamForUser === 'function') streamApi.getStreamForUser = { id, args: e.getStreamForUser.length };
  if (typeof e.getAllActiveStreams === 'function') streamApi.getAllActiveStreams = { id };
  if (typeof e.getActiveStreamForUser === 'function') streamApi.getActiveStreamForUser = { id };
  if (typeof e.popoutStream === 'function') streamApi.popoutStream = { id };
  if (typeof e.openStream === 'function') streamApi.openStream = { id };
  if (typeof e.watchStream === 'function') streamApi.watchStream = { id };
  if (typeof e.getStreamingParticipants === 'function') streamApi.getStreamingParticipants = { id };
}
out.streamApi = streamApi;

// ---- DOM -------------------------------------------------------------------
try {
  out.aria = [...document.querySelectorAll('[aria-label]')]
    .map(x => x.getAttribute('aria-label'))
    .filter(l => /stream|popout|watch|video|voice|screen/i.test(l || ''))
    .slice(0, 60);
  out.dialogs = document.querySelectorAll('[role=dialog]').length;
  out.preload = typeof window.DiscordNative + '/' + typeof window.require;
} catch (e) { out.domErr = String(e); }

return out;
"""


def main() -> int:
    try:
        t = cdp.main_target()
    except Exception as exc:
        print(f"  no Discord CDP target: {exc}")
        return 1
    print(f"  target: [{t.get('type')}] {t.get('title','')!r} {t.get('url','')[:100]}")
    res = cdp.call(STATE_JS, timeout=60)
    if not res.get("ok"):
        print("  probe failed: " + json.dumps(res)[:1500])
        return 2
    print(json.dumps(res["value"], indent=2)[:12000])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
