# Ramble

**Talk. Watch it become text. Polish it with AI. Paste it anywhere.**

Ramble is a floating, always-on-top writing overlay you narrate into. You ramble, it transcribes as you pause, one AI pass cleans it up, you edit, and Done copies it and pastes it into the window you came from.

Named after the sentence that inspired it, produced by its own polish pipeline:

> "So I can ramble and ramble, and then rewrite it. That's kind of cool."

<p align="center"><img src="docs/screenshot.jpg" alt="Ramble overlay: dictated text with a bullet list, live waveform, and Polish / List / Discard / Clear / Done buttons" width="700"></p>

## What it does

- **Live narration.** Text lands in the editor at natural pauses, with an optional dim preview line of words as you speak (when your Hex model supports partials).
- **One-pass Polish.** A local OpenCode model turns spoken word salad into clean prose. Selection-aware: select a paragraph and only that is polished. Revert undoes it.
- **List.** Turns spoken enumerations ("first... second... finally...") into markdown bullets.
- **Done = paste.** Copies the text, closes the overlay, and pastes into the window you came from (Ctrl+Shift+V for terminals). The clipboard is read back to verify, and a notification fires.
- **Your vocabulary.** Hex's custom dictionary is applied to every segment, so names and jargon come out right.
- **Local and dependency-free.** Python 3 stdlib proxy plus one HTML file. No npm, no pip, no accounts, no cloud.

## Requirements

| Need | Notes |
| --- | --- |
| Linux + Wayland, Hyprland | Built on [Omarchy](https://omarchy.org). Other Hyprland setups work with small tweaks. |
| [Hex](https://github.com/anomalyco/hex) | Local dictation app (Linux beta) with its local API running and a transcription model installed. The `hex` CLI must be on `PATH`. |
| Python 3 | Stdlib only. |
| Chromium-based browser | For the chromeless app window. `scripts/open.sh` uses `omarchy-launch-webapp`; elsewhere use `brave --app=http://127.0.0.1:7341` or `chromium --app=...`. |
| `wl-clipboard`, `wtype`, `libnotify` | Copy and verify, auto-paste, notifications. |
| `paplay` (pulseaudio-utils or pipewire-pulse) | Small UI chimes. |
| [OpenCode](https://opencode.ai) (optional) | Needed for Polish and List only. Uses `opencode-go/gpt-6-luna`. |
| `just` (optional) | Convenience runner; the commands are one-liners without it. |

## Install

```sh
git clone https://github.com/desireco/ramble.git <path-to-ramble>
cd <path-to-ramble>
just open        # starts the proxy on 127.0.0.1:7341 and opens the overlay
```

Without `just`: `python3 server.py` to run the proxy, then open `http://127.0.0.1:7341` in a Chromium `--app` window (or run `scripts/open.sh`).

On first run the browser asks for **microphone permission**; allow it. Use the proxy URL, not `file://`, or the mic is blocked.

## Omarchy setup

Ramble never edits your config. To summon it with **Hyper+T**, append two things to your Hyprland config. Examples use Omarchy's Lua config helpers; match the style of your own files.

1. **Keybind.** Add to `~/.config/hypr/bindings.lua`:

   ```lua
   o.bind("MOD3 + T", "Ramble", { focus = "Ramble", launch = "<path-to-ramble>/scripts/open.sh" })
   ```

   `MOD3` is Hyper (for example Caps Lock remapped to Hyper). No Hyper key? Use another free combo, such as `"SUPER + SHIFT + T"`.

   The bind raises the window if it is open; otherwise `open.sh` starts the proxy (if it is not running) and launches the overlay.

2. **Window rule.** Add to a file Hyprland loads after the defaults (for example the end of `~/.config/hypr/looknfeel.lua`, or your `hyprland.lua`):

   ```lua
   o.window({ title = "^Ramble$" }, {
     float = true,
     pin = true,
     size = { 700, 480 },
     move = { 40, 40 },
   })
   ```

   Ramble finds and closes its own window by the title "Ramble", so keep the title match. The window also grows with your text (it re-anchors at the top-left).

3. **Reload** Hyprland (`hyprctl reload`, or log out and in) and press Hyper+T.

Your regular Hex dictation binds are untouched, and keep working alongside Ramble.

## Using it

| Key / control | Action |
| --- | --- |
| Hyper+T | Open, or focus if already open. Recording starts immediately. |
| `●` button or `Esc` | Pause / resume recording |
| `Alt+P` | **Polish** (the selection if there is one, otherwise everything) |
| `Alt+L` | **List**: turn enumerations into bullets |
| `↺` | Revert the last Polish/List (hidden once you edit) |
| `Alt+X` | Clear (two steps: press again to confirm) |
| `Ctrl+Enter` | **Done**: copy, close, paste into the previous window |
| `Ctrl+Shift+Enter` | Copy and stay open |
| Discard button, `Ctrl+W`, or `Esc` `Esc` | Throw away and close without pasting |
| say "new line" | Paragraph break |

Good to know:

- **Typing in the middle of the document pauses dictation**; press `●` to resume. Typing at the very end keeps recording.
- **Drafts autosave.** A discarded draft, or one from a window that died, is offered for restore on the next open (within 24 hours). Done clears it.
- Dictation inserts plain text; Polish and List return rendered markdown. The markdown source is what Done ships.

## How it works

```mermaid
flowchart LR
    subgraph Browser["Browser page (app window)"]
        mic["Mic 16 kHz PCM"]
        ed["Editor + vocabulary"]
    end
    proxy["Ramble proxy<br/>server.py :7341"]
    hex["Hex local API<br/>/streams<br/>/transcriptions (fallback)"]
    oc["OpenCode<br/>/api/experimental/generate"]
    sys["wl-copy / wtype /<br/>hyprctl / notify-send"]

    mic -->|"250 ms PCM POSTs"| proxy
    proxy -->|"segments (SSE)"| ed
    proxy <--> hex
    proxy -->|"Polish / List"| oc
    proxy --> sys
```

**Streaming.** The page captures the mic at 16 kHz and uploads s16le PCM in ~250 ms sequential POSTs through the proxy. Hex segments speech at natural pauses with its own VAD, and the proxy relays Hex's server-sent events back; each `segment` lands in the editor. If the loaded model supports live partials on your device, a dim preview line shows words as you speak (with Parakeet Unified on Vulkan, partials are currently off).

**Fallback.** If a stream can't be opened (for example Hex is busy), Ramble automatically falls back to chunk mode: it cuts WAV chunks at pauses and POSTs them to Hex's `/transcriptions`. The status line says "chunks (live unavailable...)".

**Vocabulary.** Hex's API returns raw text, without its dictionary biasing. Ramble reads your dictionary (`hex vocabulary list --json`) and applies it client-side after every segment: case-insensitive, word-boundary matching of `sounds_like` forms to the canonical term.

**Polish.** The proxy sends the text to a local OpenCode server's `/api/experimental/generate` with the model `opencode-go/gpt-6-luna`; the result replaces the document (or just your selection).

**Security.** Tokens (Hex bearer, stream owner token, OpenCode password) stay server-side: the proxy re-reads the discovery files on every request (they rotate on restart) and injects auth itself. The page never sees them. The proxy binds to `127.0.0.1`, rejects requests whose `Host`/`Origin` isn't its own, and doesn't log transcript text. Hex's settings are never modified.

| Path | What it is |
| --- | --- |
| `server.py` | Proxy + static serving + stream relay + clipboard/paste/window helpers |
| `static/index.html` | The entire front-end (CSS + JS inline) |
| `scripts/open.sh` | Start the proxy if down, then open the overlay window |
| `justfile` | `run` / `open` / `stop` |

## Troubleshooting

- **No text appears.** Is Hex running? Check `hex status`, and that a transcription model is installed. The proxy reads `~/.local/share/hex/local-api.json`. Check `server.log` in the repo directory.
- **Status says "chunks (live unavailable...)".** Hex refused a live stream (busy or unsupported), so Ramble is using chunk mode. It works; text just arrives per chunk. Stop other Hex dictation and reopen.
- **Polish / List disabled or failing.** OpenCode isn't running or its service file (`~/.local/state/opencode/service.json`) is missing. Start it and retry.
- **Done copied but didn't paste.** Auto-paste needs `wtype` and a focused target window; check `wl-paste` to confirm the text is on the clipboard and paste manually. Terminals get Ctrl+Shift+V.
- **Port 7341 busy / stale server.** Run `just stop` (or `fuser -k 7341/tcp`) and open again.
- **Mic blocked.** Open via `http://127.0.0.1:7341`, never `file://`, and allow the mic prompt.

## Development notes

Ramble is a consumer of Hex's local API; it never changes Hex.

**Technical reality (verified):**

- Hex discovery: `~/.local/share/hex/local-api.json` (`port`, `token`). OpenCode: `~/.local/state/opencode/service.json` (`url`, `password`).
- Hex's API sends no CORS headers, hence the proxy. `POST /transcriptions` needs WAV and a `Content-Length` (no chunked encoding); empty or invalid bodies return `415 unsupported-audio`.
- The model id comes from Hex settings' `transcription.model` if installed, else an imported/custom model, else the first `installed: true` in `GET /models`. Don't hardcode.
- `/api/experimental/generate` is strict: `additionalProperties: false`, and the model must be `{"providerID", "id"}`. Some models 502 or prepend junk; stick to `opencode-go/gpt-6-luna`.
- `getUserMedia` works on `http://127.0.0.1` but not `file://`. AudioWorklet code is inlined via a Blob URL.
- No dependencies: stdlib Python, one vanilla-JS HTML file.

**Front-end stability contract** (the editor must never jump or lose the caret):

1. **The DOM is the document.** Dictation appends DOM nodes and never re-renders. `rawMd` is a one-way projection (DOM → markdown) recomputed after each mutation. Markdown → DOM happens only in `replaceDoc()`: Polish, List, Revert, Clear, Restore.
2. **The caret rides the tail.** Dictation appends at the end and every insert re-pins the caret there. Typing mid-document pauses dictation rather than fighting for the caret.
3. **Generations.** `replaceDoc()` bumps `docGen`; in-flight typewriters abort if it changed. `waitForDoc()` lets Copy/Polish await the queue, animations and a pending stream finish before reading `rawMd`.
4. **The queue applies results strictly in order** (reserved slots; failures skip but keep order). `insertChunk` is the only dictation writer. Clear/Discard bump `queueEpoch` so late results are dropped.
5. **Fragments (chunk mode):** a ≤2-char chunk stashes and merges into the next; a 2.5 s timer flushes orphans. Filler-only chunks are dropped.
6. Stream mode: segments are resolved queue items, entering the editor exactly like chunk results. Partials are preview only and never enter the editor DOM.

**Later ideas:** if Hex reports `partials: true` for your model, the live preview line lights up on its own.

## License

MIT, see [LICENSE](LICENSE).
