# Ramble

A floating, always-on-top writing surface you **narrate into**. Talk → your words appear in the editor as you go → one AI pass to polish → edit as much as you like → one button puts it on the clipboard to paste anywhere.

Named after the sentence that inspired it, produced by the polish pipeline on 2026-11-04:
> "So I can ramble and ramble, and then rewrite it. That's kind of cool."

## Goals

1. **Overlay editor** — small always-on-top window over whatever is on screen. Summoned by **Hyper+T** (Caps Lock is remapped to Hyper / MOD3 on this machine; no HYPER binds exist yet — verified free).
2. **Live narration** — press record, talk, and text lands in the editor *while speaking* (arrives in ~1–2s clumps — see Technical Reality). Regular Hex dictation (mouse button / Alt+Space / Backspace-cancel / Super+R polish) is **completely untouched** — this is a separate capture with a separate trigger.
3. **One AI polish pass** — a button runs the whole text (or selection, open question) through `gpt-6-luna` via the local OpenCode. Revert button to compare. Re-polish freely.
4. **Edit loop** — it's a real little editor: fix words between chunks, after chunks, after polish.
5. **Ship it anywhere** — Copy button → text on clipboard (wl-copy) + notification → Ctrl+V wherever you want it. No auto-paste in v1.

## Non-goals (v1)

- No auto-paste at cursor (ydotool injection — jank; revisit later).
- No letter-by-letter streaming (see Technical Reality — the API sells finals only).
- No replacing or reconfiguring Hex. Ramble is a *consumer* of Hex's public local API.
- No accounts, no cloud, no dependencies.

## Technical reality (all verified on this machine, 2026-11-04)

### Hex transcription API
- Discovery: `~/.local/share/hex/local-api.json` → `{apiVersion: 2, pid, port, token}` (port+token rotate per Hex restart — re-read per request).
- `GET /health`, `GET /capabilities` → `{"audioFormats":["audio/wav"], "partialTranscripts":false, "serviceCapture":true, "streams":true}`.
- `GET /models` — ready model on this machine: **`custom-4b50b6dd862bf6e3`** (Parakeet Unified EN, `installed: true`, warm — it's the dictation model).
- `POST /transcriptions?model=<id>` — body = complete PCM WAV (16-bit or float32, 8–192 kHz, ≤64 MiB, ~5.8 min @48 kHz). Returns final text only. No chunked transfer. `model-not-ready` if cold → `POST /models/{id}/prepare` first (SSE progress).
- Auth: `Authorization: Bearer <token>` on every request. No CORS headers — hence the local proxy.

### What "live" means here
`partialTranscripts: false` is a deliberate Hex API decision — word-level partials (what the HUD shows) are not exposed. So: the app records the mic itself and sends **completed chunks** to `/transcriptions`. Cadence ~1–2s: cut on detected speech pause (trailing RMS below threshold) with a hard cap ~4s, carrying ~300ms of audio overlap into the next chunk to protect boundary words. On this GPU (680M, Vulkan) a 2s chunk transcribes in ~150ms, so it keeps up with speech. Expect "sentences materialize as you finish them," not a teleprompter.

### Vocabulary must be client-side
Service transcriptions are **raw** — Hex's vocabulary biasing (our 20-term dictionary) lives only in Hex's own dictation path. The app must fetch the dictionary (`hex vocabulary list --json` → terms + `sounds_like` arrays) and apply case-insensitive, word-boundary replacement after every chunk: any sounds-like form → the canonical term spelling.

### Polish pass
- OpenCode discovery: `~/.local/state/opencode/service.json` → `{url, password, pid, version}`; HTTP Basic auth (`opencode:<password>`).
- `POST /api/experimental/generate` — body `{"model": {"providerID": "opencode-go", "id": "gpt-6-luna"}, "prompt": "…"}` (`additionalProperties: false`; model as an object, not a string). ~2.2s for a paragraph.
- Prompt (same as `~/.local/bin/hex-polish`, keep them in sync or source it):
  > Polish this voice-dictation transcript into clear, natural text. Preserve the speaker's meaning and voice; keep roughly the same length. Output only the rewritten text, nothing else. Transcript: …
- Benchmarked alternatives: `zai-coding-plan/glm-5.3-flash` 6.7s (free), `opencode/claude-haiku-5-5` and `glm-5.3-highspeed` → 502 on this org, `mimo-v2.6-flash` adds "Here's the rewritten version:" preamble junk.

### Overlay window
- `brave --app=http://127.0.0.1:<port>` (brave at `/usr/bin/brave`) → chromeless window; add Hyprland window rule: float, pin (always-on-top), sticky, ~700×480, top-right. Match by class/title.
- Mic via `getUserMedia` — works on `http://127.0.0.1` (secure context). Brave asks once.
- While Ramble records, normal Hex dictation still works — independent PipeWire captures coexist.

## Architecture

```
Browser (brave --app)              Local proxy (python3 stdlib)         Hex (running)
┌────────────────┐                ┌──────────────────────────┐       ┌──────────────┐
│ getUserMedia   │  WAV chunks    │ serve static/index.html  │       │ local API v2 │
│ AudioWorklet → │ ────────────▶  │ /api/transcribe  ──────────────▶ │ /transcriptions
│ chunker (RMS   │                │ /api/vocab       ◀── `hex        │ (finals only)
│ pause-cut)     │                │ /api/polish      ────────────┐   └──────────────┘
│ editor + vocab │                │ /api/copy        → wl-copy  │        OpenCode
│ apply + polish │                └──────────────────────────┘       ┌──────────────┐
└────────────────┘                   tokens stay server-side          │ /api/        │
                                     (never in the page)              │ experimental │
                                                                      │ /generate    │
                                                                      └──────────────┘
```

Why a proxy: Hex's API sends no CORS headers (browser can't call it directly) and tokens should never live in page JS.

## MVP scope

- [ ] `server.py` — stdlib-only: serve `static/index.html`; endpoints `/api/transcribe`, `/api/vocab`, `/api/polish`, `/api/copy`, `/api/status`; re-read both discovery files per request.
- [ ] `static/index.html` — single file (CSS+JS inline): record/pause, level meter, chunked capture (pause-cut + overlap), sequential chunk appends with smart spacing, client-side vocabulary, editor, Polish/Revert/Copy/Clear, word count, per-chunk latency in a status line.
- [ ] Hyprland: window rule (float/pin/sticky/size/position) + **Hyper+T** bind that starts the server if down and opens the app window. Nothing else in the config changes.
- [ ] `justfile`: `run`, `open`, `stop`.
- [ ] README usage section once built.

## Later ideas

- Selection-only polish. Per-paragraph polish.
- Auto-paste at cursor (ydotool) as an explicit second button.
- Session history (save narrations to disk).
- If Hex ever exposes `partialTranscripts: true`, swap chunking for the real stream and keep everything else.

## Open questions (decide while building)

1. ~~Recording start/stop~~ — Rec/Pause button + Esc stops recording (never closes the window).
2. ~~Polish default scope~~ — selection if one exists, else whole text.
3. ~~Corner/size~~ — middle-left, 700×480.

## Usage

- **Hyper+T** opens the overlay (starts the proxy automatically if it isn't running; presses again focus the existing window). Recording starts immediately; the caret rides the typing text.
- **Typing mid-document pauses dictation** (● to resume); typing at the very end keeps recording.
- **Alt+P** Polish — the selection if there is one, else everything (scan-line, recording auto-resumes) · **Alt+L** List (enumerations → bullets) · **↺** Revert (hidden once you edit) · **Alt+X** Clear (two-step). Say "new line" for a paragraph break.
- **Ctrl+Enter** Done: copy → close → paste into the previously focused window (Ctrl+V, or Ctrl+Shift+V when it's a terminal). **Ctrl+Shift+Enter** copies and keeps the window open. The clipboard is read back to verify, and a notification fires.
- **Discard** (red button, Ctrl+W, or Esc twice): stop, clear, close without pasting. The first Esc only pauses recording.
- **Drafts** autosave to localStorage. A discarded draft, or one from a window that died, is offered for restore on the next open (within 24h), placed ahead of anything already dictated. Done clears it.
- Markdown: dictation inserts plain DOM text (jump-free); Polish/List return rendered markdown (bold/italic/lists). `rawMd` (markdown) is what Done ships.

Commands: `just run` (foreground server) · `just open` (server + window) · `just stop`.

Files: `server.py` (proxy, port 7341) · `static/index.html` (the whole app) · `scripts/open.sh` (launcher used by the Hyper+T bind) · Hyprland: one window rule in `~/.config/hypr/windows.lua` (matches `title = "Ramble"`), one bind in `~/.config/hypr/bindings.lua`.

## Front-end stability contract (index.html, 2026-11-04)

Do not break these — every caret/jump bug we hit traces back to violating one:

1. **DOM is the document.** Dictation appends DOM nodes directly and never re-renders. `rawMd` is a one-way projection (DOM→md) recomputed after each mutation. Markdown→DOM happens only in `replaceDoc()`: Polish, List, Revert, Clear — deliberate whole-document replacements.
2. **Caret has one state: on the tail.** Dictation appends at the end; every typewriter tick and every insert re-pins the caret to the newest text and scrolls it into view. No pinning, no restore, no exceptions — predictable beats clever (the pin experiment was tried and removed; it confused more than it helped). AI passes also end caret-at-end.
3. **Generations.** `replaceDoc()` bumps `docGen`; in-flight typewriters capture it and abort if it changed. `waitForDoc()` lets Copy/Polish await queue + animations before reading `rawMd` (Copy reads it *after* settling — this was a real bug).
4. **The queue applies results strictly in order** (reserved slots; failures skip but keep order). `insertChunk` is the only dictation writer.
5. **Fragments:** a ≤2-char chunk (a letter split off a word by fast cuts) stashes and merges into the next chunk; a 2.5s timer flushes orphans. Fillers-only chunks are dropped.
