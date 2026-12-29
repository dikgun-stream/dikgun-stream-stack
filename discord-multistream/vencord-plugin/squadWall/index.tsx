/*
 * Squad Wall - Vencord userplugin
 *
 * One-button stream wall for squad play:
 *  - starts your Go Live stream if you are not streaming
 *  - pops every friend's stream out into its own live window
 *  - mutes the stream audio of those friends (STREAM context) while keeping
 *    their voice audible
 *  - re-syncs while people join/leave/start/stop streaming
 *
 * Triggered by the local helper (deck button -> helper -> window.__squadWall),
 * which also tiles the popout windows on the wall monitor.
 */

import { definePluginSettings } from "@api/Settings";
import definePlugin, { OptionType } from "@utils/types";
import {
    ApplicationStreamingStore,
    ChannelStore,
    FluxDispatcher,
    MediaEngineStore,
    SelectedChannelStore,
    UserStore,
    VoiceStateStore
} from "@webpack/common";

const settings = definePluginSettings({
    startStream: {
        type: OptionType.BOOLEAN,
        description: "Start Go Live on the game if you are not streaming",
        default: true
    },
    muteStreams: {
        type: OptionType.BOOLEAN,
        description: "Mute displayed streams (keeps voice chat audible)",
        default: true
    },
    gameMatch: {
        type: OptionType.STRING,
        description: "Game to stream (matched against running games)",
        default: "Escape from Tarkov"
    },
    streamMatch: {
        type: OptionType.STRING,
        description: "Window title to prefer for Go Live (the OBS gamma projector); falls back to gameMatch",
        default: "Projector"
    }
});

const participants = () => {
    const channelId = SelectedChannelStore.getVoiceChannelId();
    if (!channelId) return { channelId: null, guildId: null, peers: [] as any[], me: null as any };
    const me = UserStore.getCurrentUser();
    const channel = ChannelStore.getChannel(channelId);
    const guildId = channel?.guild_id ?? null;
    const states = VoiceStateStore.getVoiceStatesForChannel(channelId) ?? {};
    const activeStreams = ApplicationStreamingStore.getAllActiveStreamsForChannel(channelId) ?? [];
    const streamingIds = new Set(activeStreams.map((s: any) => String(s.ownerId ?? s.userId)));
    const peers: any[] = [];
    for (const [userId, state] of Object.entries<any>(states)) {
        if (!state || state.userId === me?.id) continue;
        const streaming = state.selfStream || streamingIds.has(String(userId));
        if (streaming) peers.push({ userId: state.userId, stream: activeStreams.find((s: any) => String(s.ownerId ?? s.userId) === String(userId)) ?? null });
    }
    return { channelId, guildId, peers, me };
};

const sleep = (ms: number) => new Promise(r => setTimeout(r, ms));

const waitFor = async <T,>(fn: () => T | null | undefined | false, timeout = 6000, step = 200): Promise<T | null> => {
    const end = Date.now() + timeout;
    while (Date.now() < end) {
        try {
            const v = fn();
            if (v) return v as T;
        } catch { }
        await sleep(step);
    }
    return null;
};

// ---- audio: per-user stream context ----------------------------------------
// MediaEngineContextType is "default" | "stream"; volume 0 on the stream
// context mutes the Go Live audio while leaving the same user's voice alone.
const savedVolumes = new Map<string, number>();
const mutedUsers = new Set<string>();

function muteStream(userId: string) {
    try {
        if (!savedVolumes.has(userId)) {
            const prev: number = MediaEngineStore.getLocalVolume(userId, "stream");
            savedVolumes.set(userId, typeof prev === "number" ? prev : 18);
        }
        FluxDispatcher.dispatch({
            type: "AUDIO_SET_LOCAL_VOLUME",
            context: "stream",
            userId,
            volume: 0
        } as any);
        mutedUsers.add(userId);
        return true;
    } catch (e) {
        console.warn("[SquadWall] mute failed", e);
        return false;
    }
}

function unmuteStream(userId: string) {
    try {
        const prev = savedVolumes.get(userId) ?? 18;
        FluxDispatcher.dispatch({
            type: "AUDIO_SET_LOCAL_VOLUME",
            context: "stream",
            userId,
            volume: prev
        } as any);
    } catch { }
    savedVolumes.delete(userId);
    mutedUsers.delete(userId);
}

// ---- call view / DOM helpers -----------------------------------------------
const STREAM_TILE = '[aria-label^="Call tile, stream, "]';

function ownUsername(): string {
    return UserStore.getCurrentUser()?.username ?? "";
}

function ensureCallView(): boolean {
    if (document.querySelector('button[aria-label="Share Your Screen"]')) return true;
    // The voice panel's channel link opens the voice channel's call view.
    const channelId = SelectedChannelStore.getVoiceChannelId();
    if (!channelId) return false;
    const link = [...document.querySelectorAll<HTMLAnchorElement>('a[href^="/channels/"]')]
        .find(a => (a.getAttribute("href") || "").endsWith(channelId));
    if (!link) return false;
    link.click();
    return true;
}

function streamTiles(): { el: HTMLElement; name: string; tile: HTMLElement }[] {
    const out: { el: HTMLElement; name: string; tile: HTMLElement }[] = [];
    for (const el of document.querySelectorAll<HTMLElement>(STREAM_TILE)) {
        const aria = el.getAttribute("aria-label") || "";
        const name = aria.slice("Call tile, stream, ".length);
        let tile: HTMLElement | null = el;
        for (let i = 0; i < 6 && tile; i++) {
            if (tile.querySelector('[aria-label="Options"]')) break;
            tile = tile.parentElement;
        }
        if (tile) out.push({ el, name, tile });
    }
    return out;
}

async function clickOptionsPopout(tile: HTMLElement): Promise<boolean> {
    const opts = tile.querySelector<HTMLButtonElement>('[aria-label="Options"]');
    if (!opts) return false;
    opts.click();
    await sleep(300);
    for (const menu of document.querySelectorAll('[role="menu"]')) {
        for (const item of menu.querySelectorAll<HTMLElement>('[role="menuitem"]')) {
            if ((item.textContent || "").includes("Pop Out Stream")) {
                item.click();
                return true;
            }
        }
    }
    document.dispatchEvent(new KeyboardEvent("keydown", { key: "Escape", bubbles: true, code: "Escape" }));
    return false;
}

// ---- start our own stream ---------------------------------------------------
// Discord's Go Live modal starts an application stream as soon as the app card
// is clicked (no separate "Go Live" press for application sources).
async function startOwnStream(): Promise<boolean> {
    if (selfStreaming()) return true;
    ensureCallView();
    await sleep(900);
    const share = document.querySelector<HTMLButtonElement>('button[aria-label="Share Your Screen"]');
    if (!share) return false;
    share.click();
    const dialog = await waitFor(() => document.querySelector('[role="dialog"]'), 6000);
    if (!dialog) return selfStreaming();

    const pickCards = (re: RegExp) => [...dialog.querySelectorAll<HTMLElement>('[role="button"]')]
        .filter(e => {
            const r = e.getBoundingClientRect();
            return r.width > 60 && r.height > 40 && re.test(e.innerText || "");
        })
        .sort((a, b) => {
            const ra = a.getBoundingClientRect(), rb = b.getBoundingClientRect();
            return ra.width * ra.height - rb.width * rb.height;
        });
    // The OBS gamma projector (windowed Program projector opened by gamma_match.py)
    // carries the RivaTuner screen-match filter; prefer it over the raw game window.
    // The dialog animates in; measure the cards only once they have a real size.
    let cards: HTMLElement[] = [];
    for (let i = 0; i < 25 && !cards.length; i++) {
        await sleep(200);
        const preferred = settings.store.streamMatch ? pickCards(new RegExp(settings.store.streamMatch, "i")) : [];
        cards = preferred.length ? preferred : pickCards(new RegExp(settings.store.gameMatch, "i"));
    }
    if (cards.length) {
        cards[0].click();
        await sleep(2000);
    }
    if (!selfStreaming()) {
        const d2 = document.querySelector('[role="dialog"]');
        const go = d2 && [...d2.querySelectorAll<HTMLButtonElement>("button")]
            .find(b => /go live/i.test(b.innerText || "") && !b.disabled);
        if (go) {
            go.click();
            await sleep(2000);
        }
    }
    return !!(await waitFor(() => selfStreaming(), 8000));
}

function selfStreaming(): boolean {
    const me = UserStore.getCurrentUser();
    const channelId = SelectedChannelStore.getVoiceChannelId();
    if (!me || !channelId) return false;
    try {
        const state: any = VoiceStateStore.getVoiceStateForUser(me.id);
        return !!(state?.selfStream ?? state?.self_stream);
    } catch { return false; }
}

// ---- the wall ---------------------------------------------------------------
const openedKeys = new Map<string, string>(); // userId -> window key
let active = false;

async function openPopouts(channelId: string, guildId: string | null, peers: { userId: string }[]) {
    ensureCallView();
    await sleep(700);
    // Discord's own popout action is deterministic and idempotent: an existing
    // window for the same key is focused instead of duplicated, and this does
    // not depend on tile DOM that re-renders after each popout.
    for (const p of peers) {
        try {
            FluxDispatcher.dispatch({
                type: "CALL_TILE_POPOUT_WINDOW_OPEN",
                channelId,
                participantId: `guild:${guildId}:${channelId}:${p.userId}`
            } as any);
        } catch (e) {
            console.warn("[SquadWall] popout dispatch failed", e);
        }
        await sleep(450);
    }
    // Fallback: any stream tile still in the call view means the popout store
    // was not loaded yet, so drive its menu once.
    const me = ownUsername();
    for (const t of streamTiles()) {
        if (t.name === me) continue;
        await clickOptionsPopout(t.tile);
        await sleep(650);
    }
}

function closeUserPopup(userId: string) {
    const channelId = SelectedChannelStore.getVoiceChannelId();
    const guildId = ChannelStore.getChannel(channelId ?? "")?.guild_id;
    const key = `DISCORD_CALL_TILE_POPOUT_${channelId}_guild:${guildId}:${channelId}:${userId}`;
    try {
        FluxDispatcher.dispatch({ type: "POPOUT_WINDOW_CLOSE", key } as any);
    } catch { }
    openedKeys.delete(userId);
}

async function sync(): Promise<any> {
    const { channelId, guildId, peers, me } = participants();
    if (!channelId) return { ok: false, error: "not in a voice channel" };

    if (settings.store.startStream && !selfStreaming()) {
        try {
            await startOwnStream();
        } catch (e) {
            console.warn("[SquadWall] start stream failed", e);
        }
    }

    if (settings.store.muteStreams) {
        const ids = new Set(peers.map(p => p.userId));
        for (const p of peers) muteStream(p.userId);
        for (const id of [...mutedUsers]) if (!ids.has(id)) unmuteStream(id);
    }

    const names = peers.length ? peers.map(p => UserStore.getUser(p.userId)?.username ?? p.userId) : [];
    const peerIds = new Set(peers.map(p => p.userId));
    for (const userId of [...openedKeys.keys()]) {
        if (!peerIds.has(userId)) closeUserPopup(userId);
    }
    if (peers.length) {
        await openPopouts(channelId, guildId, peers);
        for (const p of peers) {
            openedKeys.set(p.userId, `DISCORD_CALL_TILE_POPOUT_${channelId}_guild:${guildId}:${channelId}:${p.userId}`);
        }
    }
    active = true;
    return {
        ok: true, channelId, guildId, selfStreaming: selfStreaming(),
        streamers: names, windowKeys: [...openedKeys.values()]
    };
}

async function stopWall(): Promise<any> {
    for (const id of [...openedKeys.keys()]) closeUserPopup(id);
    for (const id of [...mutedUsers]) unmuteStream(id);
    active = false;
    return { ok: true, stopped: true };
}

const runExclusive = (() => {
    let running: Promise<any> | null = null;
    return (fn: () => Promise<any>) => {
        running = (running ?? Promise.resolve()).then(fn, fn);
        return running;
    };
})();

export default definePlugin({
    name: "SquadWall",
    description: "One-button squad stream wall: pops out and mutes friends' Go Live streams, starts your stream if needed.",
    authors: [{ name: "deepseek", id: 0n }],
    settings,
    start() {
        (window as any).__squadWall = {
            sync: () => runExclusive(sync),
            stop: () => runExclusive(stopWall),
            toggle: () => runExclusive(() => (active ? stopWall() : sync())),
            status: () => runExclusive(() => Promise.resolve({
                active,
                channelId: SelectedChannelStore.getVoiceChannelId() ?? null,
                selfStreaming: selfStreaming(),
                muted: [...mutedUsers],
                opened: [...openedKeys.keys()]
            }))
        };
        console.log("[SquadWall] ready");
    },
    stop() {
        delete (window as any).__squadWall;
        runExclusive(stopWall);
    }
});
