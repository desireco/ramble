# Ramble — v1 build plan

All API facts below are pre-verified (README "Technical reality", 2026-11-04). No re-research against Hex needed.

## What we build (recap of your ask)

A small always-on-top overlay window summoned with **Hyper+T**. Press record, talk — your words appear in an editable text area in ~1–2s clumps (that's the API's real cadence; word-level partials aren't exposed). Pause/resume recording. **Polish** button runs the whole text through `gpt-6-luna` to clean it up (with Revert). **Copy** ends the session and puts the final text on the clipboard. History is a later idea — v1 is exactly this loop.

## Architecture (fixed)

```
Browser (brave --app)          Local proxy server.py (stdlib)      Hex / OpenCode
getUserMedia + AudioWorklet →  /api/transcribe → POST /transcriptions
chunker (RMS pause-cut)        /api/vocab      → hex vocabulary list --json
editor + vocab apply           /api/polish     → OpenCode /api/experimental/generate
                               /api/copy       → wl-copy + notify-send
                               /api/status     → health of both backends
```

- **Why proxy:** Hex sends no CORS headers, and the bearer token + OpenCode password must never reach page JS. Discovery files (`~/.local/share/hex/local-api.json`, `~/.local/state/opencode/service.json`) are re-read on every request since they rotate on restart.
- **Zero dependencies:** Python 3 stdlib (`http.server`, `ThreadingHTTPServer`, `json`, `urllib.request`, `subprocess`); one vanilla JS file. Port **7341**.
- **Never touch Hex.** Read-only consumer.

## Deliverables

| File | Contents |
|---|---|
| `server.py` | Proxy + static serving (~250 lines) |
| `static/index.html` | Entire app: CSS + JS inline, single file (~600 lines) |
| `justfile` | `run` / `open` / `stop` |
| Hyprland | 1 window rule in `windows.lua`, 1 bind in `bindings.lua` |
| `README.md` | Add usage section at the end |

## Phase 1 — `server.py` (proxy skeleton)

Endpoints (all JSON; all Hex/OpenCode calls go through here):

- `GET /` and `/index.html` → serve `static/index.html` (send with `Content-Length`, no chunked — matches Hex's own quirk and keeps stdlib simple).
- `GET /api/status` → parallel-ish health: read Hex discovery → `GET /health`; read OpenCode discovery → `GET /api/session` or just TCP-connect check. Return `{hex: ok|down, opencode: ok|down, model: <id>}`.
- `POST /api/transcribe` — body: raw WAV bytes.
  1. Re-read `local-api.json`; if missing → `503 {"error": "hex-down"}`.
  2. Model resolution: prefer `transcription.model` from Hex settings, else first `installed: true` in `GET /models`. Cache the resolved id per-process but re-validate on `model-not-ready`.
  3. `POST /transcriptions?model=<id>` with `Authorization: Bearer <token>`, exact `Content-Length`, WAV body. On `model-not-ready`: `POST /models/{id}/prepare`, poll SSE/stream until ready (with ~30s cap), retry once.
  4. Return `{"text": "..."}` — **raw**; vocabulary applied client-side so the same dictionary logic works on Revert/Re-polish too.
- `GET /api/vocab` → run `hex vocabulary list --json`, map to `[{term, sounds_like: [...]}]`, cache 60s.
- `POST /api/polish` — body `{"text": "..."}`. Re-read `service.json`; HTTP Basic `opencode:<password>`; `POST /api/experimental/generate` with **strict** body: `{"model": {"providerID": "opencode-go", "id": "gpt-6-luna"}, "prompt": "<hex-polish prompt>\n\nTranscript: <text>"}` (`additionalProperties: false`; model must be the object form — a bare string fails). Return `{"text": "..."}`. 45s timeout.
- `POST /api/copy` → body `{"text": "..."}` → `wl-copy` (stdin), then `notify-send "Ramble" "Copied N words"`. Never shell-escape — always via stdin/subprocess args, never `shell=True` with user text.

Error convention: Hex/OpenCode downstream errors → `502 {"error": "...", "detail": ...}` so the UI can show one red status line.

## Phase 2 — capture pipeline in `static/index.html`

Mic → `AudioWorklet` (code inlined as Blob URL; serve nothing extra):

1. `getUserMedia({audio: {echoCancellation: true, noiseSuppression: true}})` — works on `http://127.0.0.1`, Brave prompts once.
2. Worklet computes RMS per 128-frame block, posts level + accumulates PCM (float32 @ `audioContext.sampleRate`).
3. **Chunker (main thread):**
   - Cut when trailing RMS < silence threshold for ≥ 500 ms **and** chunk ≥ 1s, or hard cap at 4s.
   - Carry **300 ms overlap** into the next chunk to protect boundary words.
   - Convert chunk to 16-bit PCM WAV in JS (44-byte header — ~30 lines).
   - **Serial queue**: one in-flight `POST /api/transcribe` max; results appended in order regardless of network timing (audio is sequential, ~150ms transcribe for 2s chunk, keeps up easily).
4. **Append logic:** insert at end of transcript; smart spacing — capitalize first letter if previous text ends with `.`/`?`/`!`, prepend a space if needed, don't duplicate the overlap word (if first word of new chunk == last word of previous, drop one — cheap overlap-dedup, upgrade later if it misfires).
5. **Vocabulary apply** after every chunk: word-boundary, case-insensitive map of every `sounds_like` form → canonical term (e.g. "omarchy", "dakic"). Applied to the appended text only, never re-run over the whole editor (user edits are sacred).
6. Level meter (simple bar) + status line: `recording · chunk N · last 210 ms · 34 words`.

Insertion point while recording: **always at end of transcript.** If the user has clicked elsewhere mid-recording, pause auto-append? → **Decision point A below.** v1 recommendation: keep appending at end and move the caret with it; if the caret is not at end when a chunk arrives, insert at the caret position instead — a contenteditable/textarea cursor is a valid "insert here" signal. Actually simplest correct rule: **chunks insert at the live caret position**; that's your "click around and pre-fill" ask for free.

## Phase 3 — editor UI

Layout (700×480 window, middle-left):

- **Top bar:** 🔴 Record / ⏸ Pause toggle · word count · status line.
- **Body:** editable textarea (plain, monospace-ish, ~15px). Caret position survives chunk inserts (we insert before the caret, never jump-scroll unless caret is at end).
- **Bottom bar buttons:**
  - **Polish** — whole text (or selection if one exists → **Decision B**; recommendation: selection-wins) → spinner on button → replaces text, stashes previous in `lastRaw` → **Revert** appears.
  - **Copy** — `POST /api/copy` → button flashes "Copied ✓", window closes after 400 ms (session ends). Ctrl+C with focus in textarea also works natively but doesn't close — Copy button is the "finish" gesture.
  - **Clear** — confirm-less (small undo toast? no — keep v1 dumb: Clear requires a second click within 2s, "Sure?").
- Escape = stop recording if recording, else nothing (never closes window — Hyper+T focus-toggle owns closing).

## Phase 4 — overlay window + keybind

`~/.config/hypr/windows.lua` (append, matching existing style):
```lua
-- Ramble dictation overlay (brave --app on 127.0.0.1:7341)
o.window({ class = "brave", title = "Ramble" }, { float = true, pin = true, sticky = true,
         size = { 700, 480 }, position = "middle-left" })
```
(title match needs `<title>Ramble</title>` in index.html; `--app` window class is `brave` — verify with `hyprctl clients` on first open and tighten if needed.)

`~/.config/hypr/bindings.lua` (append, same pattern as the existing MOD3 raise-or-launch binds):
```lua
-- Ramble overlay: start server if down, then raise-or-launch the app window
o.bind("MOD3 + T", "Ramble", { focus = "ramble", launch = "just --dir ~/Work/ramble open" })
```
`justfile`:
- `run`: `python3 server.py` (binds 127.0.0.1:7341; refuses to double-start — check port first, or just let the bind's launch be idempotent).
- `open`: if `curl -s localhost:7341/api/status` fails → nohup `just run` in background, wait ≤2s for port; then `brave --app=http://127.0.0.1:7341`. (Shell one-liner inside justfile, or a tiny `scripts/open.sh` — prefer the script for readability; still zero deps.)
- `stop`: `pkill -f "python3 server.py"` style, targeted.

**Append-only:** exactly these two config lines change; existing mouse:277 toggle, BACKSPACE cancel, SUPER+R polish, CTRL+ALT+V untouched (verify at the end with a `git -C ~/.config/hypr diff`-style check if it's a repo, else `grep` count of our markers).

## Phase order & verification (thin slices, each testable)

1. **server.py + status/transcribe endpoints**, curl-tested: `curl -X POST --data-binary @test.wav localhost:7341/api/transcribe` returns Hex text. ✅ gate: raw transcription round-trips.
2. **index.html capture**: record 10s, see text appear in one chunk. ✅ gate: chunk → text without console errors.
3. **Chunker cadence**: talk 60s continuously, chunks land ~1–2s after each sentence; say "Omarchy" and "dakic" — vocabulary corrects them. ✅ gate = Definition-of-Done #2.
4. **Editor polish/Revert/Copy**: polish a paragraph (≤5s), Revert restores, Copy shows in `wl-paste` + notification fires. ✅ gate: DoD #3–4.
5. **Hyprland wiring**: Hyper+T opens pinned overlay over other windows; second Hyper+T focuses existing. ✅ gate: DoD #1.
6. **Coexistence check**: while Ramble records, use regular mouse-button Hex dictation in another app — both produce text; both configs byte-identical except our two additions. ✅ gate: DoD #5.
7. README usage section.

## Decision points (defaults chosen; veto any)

- **A. Chunk insertion while caret is mid-text:** insert at the caret (default) vs always-append-at-end.
- **B. Polish scope:** selection if one exists, else whole text (default) vs always whole text.
- **C. After Copy:** close the window (default) vs stay open.
- **D. Window placement:** **middle-left**, 700×480 (user-confirmed).

## Out of scope (v1, per README)

Auto-paste (ydotool), letter-level streaming, session history, any Hex modification.
