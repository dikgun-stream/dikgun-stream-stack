"""Rewrite the clip player: play the highlights, not the file start.

Two problems solved here.

1. The player ignored `start` entirely and seeked to
   `duration * startFrac + random(0..30)`. Every highlight therefore opened on
   whatever happened to be 0-30s into a multi-minute recording - for R6 that was
   drone shooting in the prep phase. It now plays the `windows` the API computes.
   Silly as it is, this is the whole reason clips looked boring.

2. The transition revealed a dead frame. Swapping `src` destroys the outgoing
   picture instantly, so the slab's trailing edge uncovered black until the new
   clip painted. There are now two video elements: the incoming clip is loaded
   and seeked while the outgoing one is still on screen, and the swap happens
   entirely under the banner.
"""

import io
import os

P = os.path.join(
    r"C:\Users\JR\Documents\deepseek-harness\default-workspace\overlay-server",
    "public", "overlays", "clips.html")

s = io.open(P, encoding="utf-8").read()

open_tag = "<script>"
close_tag = "</script>"
a = s.index(open_tag) + len(open_tag)
b = s.index(close_tag, a)

SCRIPT = r"""
(() => {
  const params = new URLSearchParams(location.search);
  const vertical = params.get('v') === '1' || window.innerHeight > window.innerWidth * 1.2;
  if (vertical) document.documentElement.classList.add('v');

  const onlyGame = params.get('game') || '';
  const startFrac = Number(params.get('start') ?? 0.12);
  const fallbackLen = Number(params.get('len') ?? 45);   // only for clips with no windows
  const muted = params.get('mute') !== '0';
  const shuffle = params.get('shuffle') !== '0';

  const vids = [document.getElementById('vid'), document.getElementById('vid2')];
  let active = vids[0];
  let activeIdx = 0;

  const gameEl = document.getElementById('game');
  const titleEl = document.getElementById('title');
  const idxEl = document.getElementById('idx');
  const msgEl = document.getElementById('msg');
  const progEl = document.getElementById('prog');
  const wipeEl = document.getElementById('wipe');
  const wipeName = document.getElementById('wipeName');

  for (const v of vids) { v.muted = muted; v.volume = muted ? 0 : 1; }

  // optional headline / subline / countdown so this one player can carry the
  // Starting Soon and Ending looks
  const ovTitle = params.get('title') || '';
  const ovSub = params.get('sub') || '';
  const ovMinutes = Number(params.get('minutes') || 0);
  if (ovTitle || ovSub) {
    document.getElementById('ovTitle').textContent = ovTitle;
    document.getElementById('ovSub').textContent = ovSub;
    document.getElementById('titleblock').classList.add('on');
  }
  if (ovMinutes > 0) {
    const box = document.getElementById('ovTimer');
    const clock = document.getElementById('ovClock');
    box.classList.add('on');
    const endsAt = Date.now() + ovMinutes * 60000;
    const pad = (n) => String(n).padStart(2, '0');
    const tick = () => {
      const left = Math.max(0, endsAt - Date.now());
      const sec = Math.floor(left / 1000);
      clock.textContent = `${pad(Math.floor(sec / 60))}:${pad(sec % 60)}`;
    };
    tick();
    setInterval(tick, 500);
  }

  let clips = [];
  let order = [];
  let pos = 0;
  let firstClip = true;
  let switching = false;

  // ---------------------------------------------------------------- playback
  // The list of spans worth watching inside the current file, and which one is
  // playing. Everything below advances through these rather than through the
  // file from zero.
  let winList = [];
  let winIdx = 0;

  const WIPE_MS = 300;
  const PRELOAD_TIMEOUT = 1500;

  function encPath(clip) {
    const mount = clip.mount || 'videos';
    const rel = String(clip.rel || clip);
    return '/' + mount + '/' + rel.split('/').map(encodeURIComponent).join('/');
  }

  function shuffleInto(list) {
    const a = list.slice();
    for (let i = a.length - 1; i > 0; i--) {
      const j = Math.floor(Math.random() * (i + 1));
      [a[i], a[j]] = [a[j], a[i]];
    }
    return a;
  }

  function labelGame(name) {
    gameEl.textContent = (name || 'UNKNOWN').toUpperCase();
    gameEl.classList.toggle('is-long', (name || '').length > 16);
  }

  function idleVideo() { return vids[1 - activeIdx]; }

  /* The spans to play for a clip. Falls back to the old single-window behaviour
     for library entries that were never scanned, so this still works when the
     highlight indexes are missing. */
  function windowsFor(clip) {
    const w = clip && clip.windows;
    if (Array.isArray(w) && w.length && Array.isArray(w[0]) && w[0].length === 2) {
      return w.map((p) => [Number(p[0]) || 0, Number(p[1]) || 0])
              .filter((p) => p[1] > p[0]);
    }
    const start = Number(clip.start);
    if (Number.isFinite(start) && start > 0) {
      return [[start, start + (Number(clip.len) || fallbackLen)]];
    }
    return null;   // unknown: fall back to a random seek like before
  }

  function seekInto(video, seconds) {
    try { video.currentTime = Math.max(0, seconds); } catch (e) { /* not seekable yet */ }
  }

  function seekToWindow(i) {
    if (!winList[i]) return;
    seekInto(active, winList[i][0]);
  }

  function progress() {
    if (!winList.length) return;
    let total = 0, done = 0;
    for (let i = 0; i < winList.length; i++) {
      const len = Math.max(0.1, winList[i][1] - winList[i][0]);
      total += len;
      if (i < winIdx) done += len;
      else if (i === winIdx) done += Math.min(len, Math.max(0, active.currentTime - winList[i][0]));
    }
    if (total > 0) progEl.style.width = `${Math.min(100, (done / total) * 100)}%`;
  }

  function tickPlayback() {
    if (!winList.length || active.paused) return;
    const w = winList[winIdx];
    if (!w) return;
    progress();
    if (active.currentTime >= w[1] - 0.06) {
      if (winIdx + 1 < winList.length) {
        winIdx += 1;
        seekToWindow(winIdx);
      } else {
        advance();
      }
    }
  }
  setInterval(tickPlayback, 200);

  // ------------------------------------------------------------- transitions
  function wipeTo(xPercent, ms) {
    return new Promise((resolve) => {
      if (ms <= 0) {
        wipeEl.style.transition = 'none';
        wipeEl.style.transform = `translateX(${xPercent}%)`;
        void wipeEl.offsetWidth;
        resolve();
        return;
      }
      wipeEl.style.transition = `transform ${ms}ms cubic-bezier(.62,.05,.36,1)`;
      wipeEl.style.transform = `translateX(${xPercent}%)`;
      setTimeout(resolve, ms + 10);
    });
  }

  /* Point a video at a clip and put it on that clip's first span.
     Resolves on metadata (or the timeout) - never on 'playing', because the
     source files are hundreds of MB and waiting for playback would hold the
     banner on screen. */
  function loadInto(video, clip, timeoutMs) {
    return new Promise((resolve) => {
      const url = encPath(clip);
      const wins = windowsFor(clip);

      const arm = () => {
        if (wins && wins.length) seekInto(video, wins[0][0]);
        else {
          const dur = Number.isFinite(video.duration) && video.duration > 30 ? video.duration : 0;
          const from = Number.isFinite(startFrac) && startFrac > 0 ? startFrac : 0;
          const maxStart = Math.max(0, dur - Math.max(20, fallbackLen || 20));
          seekInto(video, Math.min(maxStart, dur * from + Math.random() * 30));
        }
        resolve();
      };

      if (video.dataset.url !== url) {
        video.dataset.url = url;
        try { video.pause(); } catch (e) { /* ignore */ }
        try { video.src = url; } catch (e) { resolve(); return; }
      }

      if (video.readyState >= 1) { arm(); return; }

      let done = false;
      const finish = () => { if (done) return; done = true; arm(); };
      video.addEventListener('loadedmetadata', finish, { once: true });
      setTimeout(finish, timeoutMs || PRELOAD_TIMEOUT);
    });
  }

  /* Load the next clip into the hidden video while the current one plays. This
     is what makes the trailing edge reveal a live frame instead of black. */
  function preloadNext() {
    if (!order.length) return;
    const next = order[(pos + 1) % order.length];
    const iv = idleVideo();
    if (!next || iv.dataset.url === encPath(next)) return;
    loadInto(iv, next, 4000);
  }

  async function play(index, opts) {
    opts = opts || {};
    if (switching) return;
    if (!order.length) {
      msgEl.textContent = 'NO CLIPS FOUND';
      msgEl.classList.remove('hide');
      return;
    }

    // The very first clip loads without a wipe: there is nothing to transition
    // from, and a sweep before the stream starts looks like a fault.
    const instant = opts.instant === true || firstClip;
    const nextPos = ((index % order.length) + order.length) % order.length;
    const clip = order[nextPos];

    try {
      if (!instant) {
        switching = true;
        // the banner carries the game that is coming in, not the one leaving
        wipeName.textContent = (clip.game || '').toUpperCase();
        await wipeTo(0, WIPE_MS);
      }

      pos = nextPos;
      labelGame(clip.game);
      titleEl.textContent = clip.title || clip.file;
      idxEl.textContent = `${pos + 1} / ${order.length}`;
      msgEl.classList.add('hide');
      progEl.style.width = '0%';

      // instant: reuse whatever is already visible. otherwise the hidden video,
      // which preloadNext has usually already pointed at this clip.
      const incoming = instant ? active : idleVideo();
      await loadInto(incoming, clip, instant ? 2500 : PRELOAD_TIMEOUT);

      incoming.play().catch(() => {
        incoming.muted = true;
        incoming.play().catch(() => {
          msgEl.textContent = 'CLICK TO PLAY';
          msgEl.classList.remove('hide');
        });
      });

      winList = windowsFor(clip) || [];
      winIdx = 0;

      if (!instant) {
        // swap visibility only now, with the frame already decoded behind the
        // banner, so the trailing edge uncovers the new clip rather than black
        active.classList.remove('live');
        incoming.classList.add('live');
        active = incoming;
        activeIdx = vids.indexOf(active);

        await wipeTo(100, WIPE_MS);
        await wipeTo(-100, 0);
      }

      firstClip = false;
      preloadNext();
    } finally {
      switching = false;
      // never leave the banner parked over the picture
      if (wipeEl && wipeEl.style.transform !== 'translateX(-100%)') {
        wipeTo(-100, 0);
      }
    }
  }

  function advance() { play(pos + 1); }

  for (const v of vids) {
    v.addEventListener('error', () => {
      if (v !== active) return;
      setTimeout(advance, 1200);      // a missing codec must not stall the loop
    });
  }

  // ---------------------------------------------------------------- clip list
  async function load() {
    try {
      const source = params.get('source') || '';
      let url = `/api/clips${onlyGame ? `?game=${encodeURIComponent(onlyGame)}` : ''}`;
      let data;
      if (source) {
        url = `/api/clips/highlights?source=${encodeURIComponent(source)}`;
        data = await (await fetch(url, { cache: 'no-store' })).json();
        clips = data.highlights || [];
        if (!clips.length) {
          data = await (await fetch(`/api/clips${onlyGame ? `?game=${encodeURIComponent(onlyGame)}` : ''}`,
                                    { cache: 'no-store' })).json();
          clips = data.clips || [];
        }
      } else {
        data = await (await fetch(url, { cache: 'no-store' })).json();
        clips = data.clips || [];
      }
      if (!clips.length) {
        msgEl.textContent = data.available === false ? 'CLIP FOLDER MISSING'
          : (source ? 'NO HIGHLIGHTS YET' : 'NO CLIPS FOUND');
        msgEl.classList.remove('hide');
        return;
      }
      const wasEmpty = !order.length;
      order = shuffle ? shuffleInto(clips) : clips.slice();
      if (wasEmpty) play(0, { instant: true });
    } catch (e) {
      msgEl.textContent = 'CLIP API UNREACHABLE';
      msgEl.classList.remove('hide');
    }
  }

  load();
  setInterval(load, 10 * 60 * 1000);   // pick up newly recorded clips

  document.addEventListener('keydown', (e) => {
    if (e.key === 'ArrowRight') advance();
    if (e.key === 'ArrowLeft') play(pos - 1);
  });
})();
"""

s = s[:a] + "\n" + SCRIPT + "\n" + s[b:]
io.open(P, "w", encoding="utf-8", newline="\n").write(s)

print("player rewritten")
print("  bytes:", len(s))
