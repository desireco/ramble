# Ramble

A floating, always-on-top writing surface you **narrate into**. Talk → your words appear in the editor as you go → one AI pass to polish → edit as much as you like → one button puts it on the clipboard to paste anywhere.

Named after the sentence that inspired it, produced by the polish pipeline on 2026-11-04:
> "So I can ramble and ramble, and then rewrite it. That's kind of cool."

![What it does](docs/screenshot.png)

*(No screenshot yet — the window is a ~700×480 floating editor with a record button, a level meter, and Polish/Revert/Copy buttons.)*

## What is this?

Ramble is a small local web app for **voice-first writing**. Instead of dictating directly into another app, you ramble into a floating overlay while reading whatever you're working on. Text materializes in clumps as you finish sentences; a single "Polish" pass runs the whole thing (or just your selection) through a local LLM to turn spoken word salad into clean prose; then Done puts it on your clipboard for pasting anywhere.

It is built for **Omarchy / Hyprland on Linux** and rides on top of two things already running on your machine:

- **[Hex](https://hexOS.example)** — a local dictation tool exposing a local transcription API (Parakeet, fully offline). Ramble is a pure consumer of its public local API; Hex is never modified or reconfigured.
- **OpenCode** — a local agent service whose `generate` endpoint powers the polish pass.

Everything runs on your machine: no accounts, no cloud, no npm/pip dependencies. The server is Python 3 stdlib only; the front-end is a single vanilla-JS HTML file.

## How it works

```
Browser (brave --app)              Local proxy (python3 stdlib)          Hex (running)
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

The browser records your mic itself (`AudioWorklet`) and sends **completed audio chunks** — cut on detected speech pauses, with ~300 ms overlap into the next chunk to protect boundary words — to a local proxy on port 7341. The proxy transcribes each chunk through Hex, applies Hex's vocabulary dictionary client-side, and appends results into the editor in order.

**Why a proxy?** Hex's API sends no CORS headers, and its bearer token plus the OpenCode password must never reach page JavaScript. The proxy injects auth per request, re-reading the discovery files each time (the tokens rotate whenever Hex or OpenCode restart).

**Why chunked, not streaming?** Hex deliberately exposes finals only (`partialTranscripts: false`). On a modern iGPU a 2-second chunk transcribes in ~150 ms, so the pipeline keeps up with speech: sentences materialize as you finish them, not letter-by-letter.

## Requirements

- Linux + Hyprland (built for Omarchy; the concepts port easily to other WMs)
- Python 3 (stdlib only)
- [Hex](https://hexos.example) running locally, with at least one installed transcription model
- [OpenCode](https://opencode.ai) service running locally, with a model for the polish pass
- `wl-copy`, `wl-paste`, and `notify-send` (clipboard + notifications)
- Brave or any Chromium-based browser (`--app` mode gives the chromeless overlay)

## Setup

1. Clone the repo and start the server:

   ```sh
   just run     # foreground server on port 7341
   # or
   just open    # server + app window
   ```

2. Add the window rule and keybinding. In `~/.config/hypr/windows.lua`, following your file's style:

   ```lua
   hl.window_rule("Ramble overlay", { float = true, pin = true, sticky = true, size = "700 480", position = "top right" }, { title = "Ramble" })
   ```

   And in `~/.config/hypr/bindings.lua`, a **Hyper+T** bind that runs `scripts/open.sh` (starts the server if it isn't running, then opens the overlay):

   ```lua
   o.bind({ "SUPER", "M" }, "T", "Ramble", function() shell("scripts/open.sh") end)
   ```

   *(Exact syntax depends on your config's helpers — match your file's existing `o.bind` / `hl.window_rule` style.)*

3. Ensure Hex and OpenCode are running. Ramble discovers them at request time from:
   - `~/.local/share/hex/local-api.json` → `{port, token, …}`
   - `~/.local/state/opencode/service.json` → `{url, password, …}`

No configuration file, no environment variables, no secrets in the repo.

## Usage

- **Hyper+T** opens the overlay (starts the proxy automatically if it isn't running; pressing again focuses the existing window). Recording starts immediately; the caret rides the dictated text.
- **Typing mid-document pauses dictation** (● to resume); typing at the very end keeps recording.
- **Alt+P** Polish — the selection if there is one, else everything · **Alt+L** Listify (turn enumerations into bullets) · **↺** Revert (hidden once you edit) · **Alt+X** Clear (two-step). Say "new line" for a paragraph break.
- **Ctrl+Enter** Done: copy → close → paste into the previously focused window (`Ctrl+V`, or `Ctrl+Shift+V` when it's a terminal). **Ctrl+Shift+Enter** copies and keeps the window open. The clipboard is read back to verify, and a notification fires.
- **Discard** (red button, `Ctrl+W`, or `Esc` twice): stop, clear, close without pasting. The first `Esc` only pauses recording.
- **Drafts** autosave to localStorage. A discarded draft — or one from a window that died — is offered for restore on the next open (within 24 h). Done clears it.
- **Markdown:** dictation inserts plain text (jump-free); Polish/List return rendered markdown (bold/italic/lists). The markdown source is what Done ships.

Commands: `just run` (foreground server) · `just open` (server + window) · `just stop`.

## Files

| Path | What it is |
| --- | --- |
| `server.py` | The entire backend: static serving + `/api/transcribe`, `/api/vocab`, `/api/polish`, `/api/copy`, `/api/status`. Stdlib only, port 7341. |
| `static/index.html` | The whole front-end (CSS + JS inline): AudioWorklet chunker, editor, vocabulary application, polish/copy flows. |
| `scripts/open.sh` | Launcher used by the Hyper+T bind: start server if down, then open the app window. |
| `justfile` | `run` / `open` / `stop`. |

## Design notes

- **Vocabulary is applied client-side.** Service transcriptions are raw — Hex's custom-dictionary biasing lives only in Hex's own dictation path. Ramble fetches your dictionary and applies case-insensitive, word-boundary replacement (`sounds_like` forms → canonical term) after every chunk.
- **Credentials never touch the page.** The proxy re-reads both discovery files per request and injects `Bearer`/Basic auth there.
- **Caret safety:** dictation appends DOM nodes directly and never re-renders; markdown→DOM swaps happen only for deliberate whole-document replacements (Polish/List/Revert/Clear). Results are applied strictly in order, with fragment-stitching for chunks split mid-word by fast cuts.

## Privacy

All audio, transcription, and text polishing happen on your machine. Nothing leaves localhost. The clipboard write is verified locally; no telemetry anywhere.

## License

MIT — see [LICENSE](LICENSE).
