#!/usr/bin/env python3
"""Call the loaded Discord store module, find dispatcher/actions/audio context."""
from __future__ import annotations

import json

import cdp

JS = r"""
const out = { notes: [] };
let req = null;
try {
  webpackChunkdiscord_app.push([[Symbol('probe')], {}, (r) => { req = r; }]);
  webpackChunkdiscord_app.pop();
} catch (e) { return { err: String(e) }; }
const ids = Object.keys(req.c || {});
const loaded = [];
for (const id of ids) {
  try { const e = req.c[id] && req.c[id].exports; if (e) loaded.push([id, e]); } catch { }
}
out.loadedCount = loaded.length;
const barrel = (loaded[591] || [])[1];
out.barrelId = (loaded[591] || [])[0];
if (!barrel) return { err: 'no barrel' };
const B = barrel.default || barrel;
out.barrelKeys = Object.keys(B).slice(0, 120);

function safe(fn, label) {
  try { return { ok: true, v: fn() }; } catch (e) { return { ok: false, error: label + ': ' + String(e).slice(0, 200) }; }
}

// ---- live state -------------------------------------------------------------
const state = {};
state.me = safe(() => { const u = B.getCurrentUser(); return u ? { id: u.id } : null; }, 'me');
state.voiceChannelId = safe(() => B.getVoiceChannelId() || null, 'voiceChannelId');
if (state.voiceChannelId && state.voiceChannelId.ok && state.voiceChannelId.v) {
  const vc = state.voiceChannelId.v;
  state.channel = safe(() => { const c = B.getChannel(vc); return c ? { id: c.id, type: c.type, guildId: c.guild_id } : null; }, 'channel');
  state.voiceStates = safe(() => {
    const vs = B.getVoiceStatesForChannel(vc);
    return Object.values(vs || {}).map(v => ({ userId: v.userId, stream: !!(v.self_stream || v.stream), video: !!v.self_video }));
  }, 'voiceStates');
  state.streams = safe(() => {
    const list = B.getAllActiveStreamsForChannel ? B.getAllActiveStreamsForChannel(vc) : null;
    return Array.isArray(list) ? list.map(s => ({ ownerId: s.ownerId, channelId: s.channelId, guildId: s.guildId, state: s.state })) : list;
  }, 'streams');
} else {
  state.guilds = safe(() => Object.keys(B.getGuilds() || {}).length, 'guilds');
}
out.state = state;

// ---- dispatcher candidates --------------------------------------------------
const disp = [];
for (const [id, e] of loaded) {
  try {
    for (const slot of ['', 'default']) {
      const v = slot ? e[slot] : e;
      if (v && typeof v === 'object' && typeof v.dispatch === 'function') {
        const keys = Object.keys(v).slice(0, 16);
        disp.push({ id, slot, keys });
      }
    }
  } catch { }
}
out.dispatchers = disp.slice(0, 20);

// ---- action creator modules by stable string --------------------------------
const actionStrings = ['CALL_TILE_POPOUT_WINDOW_OPEN', 'CHANNEL_CALL_POPOUT_WINDOW_OPEN',
                       'POPOUT_WINDOW_OPEN', 'STREAM_WATCH', 'CHANNEL_RTC_UPDATE_LAYOUT',
                       'CHANNEL_RTC_POPOUT_PARTICIPANT', 'AUDIO_SET_LOCAL_VOLUME'];
out.actionModules = {};
for (const str of actionStrings) {
  const found = [];
  for (const id of ids) {
    let src = '';
    try { src = String(req.m[id]); } catch { }
    if (!src.includes('"' + str + '"') && !src.includes("'" + str + "'")) continue;
    let exported = null;
    try { exported = req(+id); } catch (e) { found.push({ id, error: String(e).slice(0, 80) }); continue; }
    let keys = [];
    try { keys = Object.keys(exported || {}).slice(0, 25); } catch { }
    const fns = [];
    for (const [k, v] of Object.entries(exported || {})) {
      try { if (typeof v === 'function') fns.push(k + '/' + v.length); } catch { }
    }
    found.push({ id, keys, fns });
    if (found.length >= 4) break;
  }
  out.actionModules[str] = found;
}

// ---- audio context enum (DEFAULT/STREAM) ------------------------------------
const ctx = [];
for (const [id, e] of loaded) {
  for (const slot of ['', 'default']) {
    try {
      const v = slot ? e[slot] : e;
      if (v && typeof v === 'object' && 'DEFAULT' in v && 'STREAM' in v &&
          typeof v.DEFAULT !== 'object' && typeof v.STREAM !== 'object') {
        ctx.push({ id, slot, DEFAULT: v.DEFAULT, STREAM: v.STREAM, keys: Object.keys(v).slice(0, 12) });
      }
    } catch { }
  }
}
out.audioContexts = ctx.slice(0, 10);

// ---- i18n key usage: which loaded modules reference the labels --------------
const i18nKeys = { 'Pop Out Stream': 'Cm4aDQ', 'Pop Out': 'JzWezz', 'Grid View': '3jrUBj',
                   'Start watching multiple streams': 'wCrzut', 'Watch Stream': '5/21FT',
                   'View all streams': 'JKGi6o', 'Stream Volume': 'pEAl4b' };
out.i18nUsage = {};
for (const [label, key] of Object.entries(i18nKeys)) {
  const hitIds = [];
  for (const [id, e] of loaded) {
    let src = '';
    try { src = req.m[id] ? String(req.m[id]) : ''; } catch { }
    if (src.includes(key)) hitIds.push(id);
  }
  out.i18nUsage[label] = hitIds.slice(0, 6);
}
return out;
"""


def main() -> int:
    res = cdp.call(JS, timeout=180)
    if not res.get("ok"):
        print(json.dumps(res, indent=2)[:3000])
        return 1
    print(json.dumps(res["value"], indent=2)[:30000])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
