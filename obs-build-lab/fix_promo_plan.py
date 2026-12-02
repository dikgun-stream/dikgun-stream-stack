"""Rewrite the planner: put the kill on screen, ramp the build, vary the games.

Three faults, all reported and all now measured:

1. THE BIG ONE. The API's windows are padded - PLAY_PAD_BEFORE is 5.0 seconds, so
   `windows[0]` is FIVE SECONDS BEFORE the kill. The planner cut from
   `clip["start"]`, i.e. the window start, and played ~1s. The kill was always
   four seconds ahead of the end of the shot. Running the kill scanner over the
   rendered promo confirmed it: R6 0 kills, Deadlock 2, Apex 5, against 19 kill
   cuts. The kill now sits at window_start + PAD_BEFORE and the cut straddles it.

2. The build-up was flat. It now shortens progressively toward the first
   sustained drop, so the edit gets busier as the music does.

3. Consecutive cuts landed on the same game, which read as a jump within a game
   rather than a cut between them. The picker now avoids repeating the game.
"""

import io
import os

P = os.path.join(
    r"C:\Users\JR\Documents\deepseek-harness\default-workspace\obs-build\promo",
    "promo_build.py")

s = io.open(P, encoding="utf-8").read()

start = s.index("def plan(music: dict, kills: list[dict], t0: float, duration: float) -> list[dict]:")
end = s.index("def build(args) -> int:")

NEW = '''# server-side padding: the API builds windows as [moment - 5, moment + 3]
PAD_BEFORE = 5.0
KILL_LEAD = 0.45      # start this far before the kill
KILL_TAIL = 1.55      # and hold this long, so the kill and its result are shown


def plan(music: dict, kills: list[dict], t0: float, duration: float) -> list[dict]:
    """Decide, section by section, whether to show sustained play or a kill cut."""
    hops = music["hop_times"]
    onsets = music["onsets"]

    # majority-vote the loud/quiet flag over ~1.5s so a drop is a section
    raw_loud = np.asarray(music["loud"], bool)
    span = max(3, int(1.5 * SR / HOP))
    if len(raw_loud) > span:
        kern = np.ones(span, np.float32) / span
        loud = np.convolve(raw_loud.astype(np.float32), kern, mode="same") > 0.5
    else:
        loud = raw_loud

    t_end = t0 + duration

    # first sustained loud run after t0 = where the drop lands
    first_drop = None
    run = 0
    for i, v in enumerate(loud):
        if hops[i] < t0:
            continue
        if v:
            run += 1
            if run >= 4:
                first_drop = float(hops[max(0, i - run + 1)])
                break
        else:
            run = 0
    if first_drop is None or first_drop <= t0 + 1.0:
        first_drop = t0 + duration * 0.55
    first_drop = min(first_drop, t_end - 1.0)

    # cut grid, floored so the median shot stays near the measured 1.3-1.7s
    MIN_SHOT = 0.85
    grid, last = [], -99.0
    for t in onsets:
        if t - last >= MIN_SHOT:
            grid.append(float(t))
            last = float(t)
    if not grid:
        grid = [float(t) for t in np.arange(t0, t_end, 1.2)]
    grid = [t for t in grid if t0 <= t < t_end]

    def is_loud(t: float) -> bool:
        i = min(max(int(np.searchsorted(hops, t)), 0), len(loud) - 1)
        return bool(loud[i])

    def next_grid(t: float) -> float:
        for g in grid:
            if g > t + 0.05:
                return g
        return t_end

    # game-aware picker: avoid cutting from the same game twice in a row
    by_game: dict[str, list[dict]] = {}
    for c in kills:
        by_game.setdefault(c["game"], []).append(c)
    game_names = list(by_game)
    idx = {g: 0 for g in game_names}
    state = {"last": None}

    def pick() -> dict:
        order = game_names
        if len(order) > 1 and state["last"] in order:
            # rotate so the previous game is considered last
            i = order.index(state["last"])
            order = order[i + 1:] + order[:i]
        for g in order:
            pool = by_game[g]
            c = pool[idx[g] % len(pool)]
            idx[g] += 1
            state["last"] = g
            return c
        return kills[0]

    shots: list[dict] = []
    t = t0
    BUILD_START, BUILD_END = 4.6, 1.9   # shot length at the start vs at the drop

    while t < t_end - 0.25:
        clip = pick()
        remaining = t_end - t
        span = max(0.8, clip["end"] - clip["start"])

        if t >= first_drop or is_loud(t):
            # ---- drop: the kill must be ON screen, straddled by the cut
            kill_at = clip["start"] + PAD_BEFORE
            take_start = max(clip["start"], kill_at - KILL_LEAD)
            seg_end = min(next_grid(t), t + KILL_TAIL)
            seg_len = max(0.7, min(seg_end - t, KILL_TAIL, remaining))
            shots.append({"clip": clip, "start": take_start,
                          "len": max(0.7, min(seg_len, span)),
                          "mode": "kill", "at": round(t, 2)})
        else:
            # ---- build: progressively busier as the drop approaches
            p = (t - t0) / max(0.5, first_drop - t0)
            want = BUILD_START + (BUILD_END - BUILD_START) * min(1.0, p)
            seg_end = min(next_grid(t), t + want)
            seg_len = max(0.7, min(seg_end - t, want, remaining))
            take = min(seg_len, span)
            # take from the run-up to the kill, not the padded tail
            start_at = clip["start"] + max(0.0, (span - take) * 0.45)
            shots.append({"clip": clip, "start": start_at, "len": take,
                          "mode": "play", "at": round(t, 2)})
        t += seg_len

    return shots


'''

s = s[:start] + NEW + s[end:]
io.open(P, "w", encoding="utf-8", newline="\n").write(s)
print("planner rewritten: kill on screen, ramped build, game rotation")
