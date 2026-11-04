# Ramble — builder notes

Voice-narration writing overlay on top of Hex's local transcription API. Read `README.md` first — its "Technical reality" section is verified fact, not proposal. Do not re-verify by changing Hex.

## Hard constraints

- **Dependencies: none.** Python 3 stdlib for the server (`http.server`, `json`, `urllib`, `subprocess`), vanilla JS single file for the front-end. No npm, no bun, no pip.
- **Never modify Hex**: no settings, no binds, no versions. Ramble only reads `~/.local/share/hex/local-api.json` and calls `GET/POST` on it.
- **Tokens stay server-side.** The page never sees the Hex bearer token or the OpenCode password; the proxy injects them per request, re-reading discovery files each time (they rotate on restart).
- **Existing Hyprland config is append-only**: add exactly one window rule and one bind (**Hyper+T**). Touch nothing else. The user's dictation workflow (mouse:277 toggle, BACKSPACE cancel, SUPER+R polish, CTRL+ALT+V paste-last) must keep working untouched.
- Ports: pick one fixed high port for the proxy (e.g. 7341); no other services.

## Where things live

- `server.py` — proxy + static serving
- `static/index.html` — the entire app
- `justfile` — `run` (start server), `open` (launch `brave --app=…`), `stop`
- Hyprland additions go in `~/.config/hypr/bindings.lua` (bind) and `~/.config/hypr/windows.lua` (window rule), following the file's existing `o.bind` / `hl.window_rule` style.

## Gotchas already discovered

- `POST /transcriptions` rejects empty/invalid bodies with `415 unsupported-audio`; needs `Content-Length` (no chunked encoding); WAV only.
- Model id on this machine is `custom-4b50b6dd862bf6e3` — don't hardcode blindly; prefer Hex settings' `transcription.model`, fallback to first `installed: true` in `GET /models`.
- `/api/experimental/generate` is strict: `additionalProperties: false`, model must be `{"providerID", "id"}` — a bare string model fails.
- Some models 502 on this org (claude-haiku, glm-highspeed); `mimo` prepends junk text. Stick to `opencode-go/gpt-6-luna`.
- Service transcriptions skip Hex's vocabulary — apply the dictionary client-side after every chunk (word-boundary, case-insensitive).
- `getUserMedia` works on `http://127.0.0.1` but not on `file://` — always go through the proxy.
- AudioWorklet code can be inlined via Blob URL; serve nothing else statically.

## Definition of done (v1)

1. Hyper+T opens the pinned overlay; server starts on demand if not running.
2. Narrate ≥1 minute; text appears in ≤2s clumps; vocabulary terms render correctly (test: say "Omarchy", "dakic").
3. Polish round-trips through Luna in ≤5s with a working Revert.
4. Copy puts final text on the clipboard (`wl-paste` shows it) and fires a notification.
5. Regular Hex dictation still works during and after all of the above.
