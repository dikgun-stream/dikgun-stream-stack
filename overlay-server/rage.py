"""Rage meter -> power level -> Super Saiyan.

Reads the microphone level OBS already measures (`InputVolumeMeters`, emitted by
obs-websocket 5.x for every active audio input) and turns it into a "rage"
value. Loud, sustained input builds rage; quiet input decays it. Crossing the
tiers fires transformation effects on the overlay.

Nothing here touches OBS directly - `feed()` is called from the websocket reader
loop and only does arithmetic, and `run()` owns the timers and broadcasting.
"""

from __future__ import annotations

import asyncio
import time

# dBFS landmarks. A normal speaking voice on a decent mic sits around -30..-18;
# a genuine yell hits -8..-3.
FLOOR_DB = -40.0
FULL_DB = -10.0

RISE_PER_SEC = 62.0    # rage/second at full loudness
DECAY_PER_SEC = 15.0   # rage/second lost in silence
SUPER_SECONDS = 14.0   # how long the golden form holds after a burst

# rage thresholds -> tier
TIERS = ((88.0, "ss2"), (58.0, "z"), (26.0, "charging"))


class RageDetector:
    def __init__(self, mic: str = "Mic/Aux") -> None:
        self.mic = mic
        self.rage = 0.0
        self.tier = "base"
        self.db = -99.0
        self.peak_db = -99.0
        self.super_until = 0.0
        self.super_started = 0.0
        self.transforms = 0
        self.muted: bool | None = None
        self.seen_inputs: set[str] = set()
        self.events: list[dict] = []
        self._last_emit = 0.0
        self._last_state: dict | None = None
        self._was_super = False
        self._last_level_ts = 0.0

    # ------------------------------------------------------------------ input
    def feed(self, data: dict) -> None:
        """Handle an InputVolumeMeters payload (called per OBS audio callback)."""
        inputs = (data or {}).get("inputs") or []
        best = None
        for item in inputs:
            name = str(item.get("inputName") or "")
            if name:
                self.seen_inputs.add(name)
            if name != self.mic:
                continue
            levels = item.get("inputLevelsMul") or []
            db = item.get("inputVolumeDb")
            if db is None and levels:
                peak = 0.0
                for ch in levels:
                    if isinstance(ch, list):
                        peak = max([peak, *[float(x or 0) for x in ch]])
                db = 20.0 * __import__("math").log10(peak) if peak > 0 else -99.0
            best = float(db if db is not None else -99.0)
        if best is None:
            return
        self.db = best
        self.peak_db = max(self.peak_db, best)
        self._last_level_ts = time.time()

        now = time.time()
        if self.super_until and now < self.super_until:
            return  # already transformed; hold the form

        loud = max(0.0, min(1.0, (best - FLOOR_DB) / (FULL_DB - FLOOR_DB)))
        if loud > 0.05:
            self.rage = min(100.0, self.rage + RISE_PER_SEC * loud * 0.032)
        if self.rage >= 100.0:
            self._transform()

    def _transform(self) -> None:
        now = time.time()
        if self._was_super:
            return
        self.rage = 100.0
        self.super_until = now + SUPER_SECONDS
        self.super_started = now
        self.transforms += 1
        self._was_super = True
        self.tier = "ss"
        self.events.append({"kind": "transform", "tier": "ss", "power": self.power_level()})

    # ------------------------------------------------------------------ manual
    def trigger(self, action: str) -> dict:
        now = time.time()
        if action in ("ss", "z", "ss2"):
            self.rage = 100.0 if action == "ss" else self.rage
            if action != "ss":
                self.rage = min(100.0, self.rage + 70.0)
                self.tier = action
                self.events.append({"kind": "transform", "tier": action,
                                    "power": self.power_level()})
            else:
                self._transform()
        elif action in ("charge", "charging"):
            self.rage = max(self.rage, 60.0)
        elif action in ("reset", "revert", "off"):
            self._revert(manual=True)
        elif action == "peak":
            self.peak_db = -99.0
            self.transforms = 0
        return self.snapshot()

    def _revert(self, manual: bool = False) -> None:
        if self.rage or self.super_until:
            self.events.append({"kind": "revert", "manual": manual})
        self.rage = 0.0
        self.tier = "base"
        self.super_until = 0.0
        self._was_super = False

    # ------------------------------------------------------------------ output
    def power_level(self) -> int:
        now = time.time()
        if self.super_until and now < self.super_until:
            # "it's over 9000" - starts at 9001 and climbs while it holds
            gain = 900 + int((now - self.super_started) * 220)
            return 9001 + gain
        return 4000 + int(self.rage * 50)

    def snapshot(self) -> dict:
        now = time.time()
        super_left = max(0.0, self.super_until - now) if self.super_until else 0.0
        return {
            "rage": round(self.rage, 1),
            "tier": self.tier,
            "db": round(self.db, 1),
            "peakDb": round(self.peak_db, 1),
            "power": self.power_level(),
            "super": super_left > 0,
            "superLeft": round(super_left, 1),
            "transforms": self.transforms,
            "mic": self.mic,
            "micMuted": self.muted,
            "ts": now,
        }

    # ------------------------------------------------------------------ timers
    async def run(self, hub, interval: float = 0.1) -> None:
        """Decay rage in the gaps between loud audio, and broadcast state."""
        while True:
            await asyncio.sleep(interval)
            now = time.time()
            if self.super_until and now >= self.super_until:
                self._revert()
            elif not self.super_until:
                # no meter event for a moment? treat it as silence
                if now - self._last_level_ts > 0.35:
                    self.db = -99.0
                self.rage = max(0.0, self.rage - DECAY_PER_SEC * interval)
            self.tier = self._tier_for(now)

            state = self.snapshot()
            events, self.events = self.events, []
            changed = (self._last_state is None
                       or abs(state["rage"] - self._last_state["rage"]) >= 1.0
                       or state["tier"] != self._last_state["tier"]
                       or state["super"] != self._last_state["super"])
            if events or changed or state["super"]:
                payload = {"kind": "rage", "state": state, "events": events}
                await hub.to_overlays("rage", payload)
                await hub.to_controls(payload)
                self._last_state = state

    def _tier_for(self, now: float) -> str:
        if self.super_until and now < self.super_until:
            return "ss"
        for threshold, name in TIERS:
            if self.rage >= threshold:
                return name
        return "base"
