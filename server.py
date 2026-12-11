#!/usr/bin/env python3
"""Ramble — local proxy between the overlay page, Hex's transcription API,
and OpenCode's generate endpoint. Stdlib only. Tokens stay server-side."""

import base64
import http.client
import json
import os
import subprocess
import threading
import time
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

PORT = 7341
STATIC_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "static")
HEX_SETTINGS = os.path.expanduser("~/.local/share/hex/settings.json")
HEX_DISCOVERY = os.path.expanduser("~/.local/share/hex/local-api.json")
OPENCODE_DISCOVERY = os.path.expanduser("~/.local/state/opencode/service.json")
POLISH_MODEL = {"providerID": "opencode-go", "id": "gpt-6-luna"}
POLISH_PROMPT = (
    "Polish this voice-dictation transcript into clear, natural text. "
    "Preserve the speaker's meaning and voice; keep roughly the same length. "
    "Output only the rewritten text, nothing else. Transcript: "
)
LISTIFY_PROMPT = (
    "Find enumerations in this voice-dictation transcript — sequences of "
    "items introduced by words like first/second/next/finally, or comma/and "
    "separated lists of things — and rewrite each enumeration as a markdown "
    "bullet list using \"- \" (one item per line). Keep every other word of "
    "the text exactly as it is. Output only the rewritten text, nothing else. "
    "Transcript: "
)

_vocab_cache = {"t": 0.0, "data": []}
_model_cache = {"t": 0.0, "id": None}
TERMINALS = ("alacritty", "kitty", "foot", "ghostty", "wezterm", "konsole",
             "terminal", "xterm", "tmux")


def _read_json(path):
    try:
        with open(path) as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def _http(url, data=None, headers=None, timeout=30, method=None):
    req = urllib.request.Request(url, data=data, headers=headers or {}, method=method)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.status, r.read()


def _hex_call(path, data=None, timeout=60, method=None, token=None):
    disc = _read_json(HEX_DISCOVERY)
    if not disc:
        raise RuntimeError("hex-down")
    if token is None:
        token = disc.get("token")
    headers = {"Authorization": "Bearer " + str(token or "")}
    if data is not None:
        headers["Content-Type"] = "audio/wav"
    status, body = _http(
        f"http://127.0.0.1:{disc['port']}{path}", data, headers, timeout, method
    )
    return json.loads(body) if body else {}


def hex_health():
    try:
        _hex_call("/health", timeout=3)
        return "ok"
    except Exception:
        return "down"


def hex_model():
    """The transcription model id, cached 60s. Prefers Hex settings'
    transcription.model if it is installed per /models; otherwise the
    imported/custom model, otherwise the first installed one."""
    now = time.time()
    if _model_cache["id"] and now - _model_cache["t"] < 60:
        return _model_cache["id"]
    chosen = None
    try:
        data = _hex_call("/models", timeout=5)
        models = data if isinstance(data, list) else data.get("models", [])
        installed = [m for m in models if m.get("installed")]
        settings = _read_json(HEX_SETTINGS)
        pref = ((settings or {}).get("transcription") or {}).get("model")
        if pref and any(m.get("id") == pref for m in installed):
            chosen = pref
        if not chosen:
            for m in installed:
                if m.get("source") == "imported" or str(m.get("id", "")).startswith("custom-"):
                    chosen = m.get("id")
                    break
        if not chosen and installed:
            chosen = installed[0].get("id")
    except Exception:
        pass
    if chosen:
        _model_cache.update(t=now, id=chosen)
    return chosen


def _invalidate_model():
    _model_cache.update(t=0.0, id=None)


def transcribe(wav_bytes):
    model = hex_model()
    if not model:
        raise RuntimeError("no transcription model available")
    try:
        out = _hex_call(
            f"/transcriptions?model={urllib.request.quote(model)}",
            data=wav_bytes, timeout=90,
        )
    except urllib.error.HTTPError as e:
        err = e.read().decode(errors="replace")
        if "model" in err:
            _invalidate_model()
        if "model-not-ready" in err:
            _hex_call(f"/models/{urllib.request.quote(model)}/prepare", timeout=35,
                      method="POST")
            time.sleep(1)
            out = _hex_call(
                f"/transcriptions?model={urllib.request.quote(model)}",
                data=wav_bytes, timeout=90,
            )
        else:
            raise
    return out.get("transcript", out.get("text", ""))


def opencode_health():
    disc = _read_json(OPENCODE_DISCOVERY)
    return "ok" if disc and disc.get("url") else "down"


def polish(text, prompt=POLISH_PROMPT):
    disc = _read_json(OPENCODE_DISCOVERY)
    if not disc or not disc.get("url"):
        raise RuntimeError("opencode-down")
    auth = base64.b64encode(f"opencode:{disc['password']}".encode()).decode()
    body = json.dumps({
        "model": POLISH_MODEL,
        "prompt": prompt + text,
    }).encode()
    req = urllib.request.Request(
        disc["url"].rstrip("/") + "/api/experimental/generate",
        data=body,
        headers={
            "Content-Type": "application/json",
            "Authorization": "Basic " + auth,
        },
    )
    with urllib.request.urlopen(req, timeout=45) as r:
        out = json.load(r)
    # tolerate {"text"} | {"data":{"text"}} | {"content"} shapes
    data = out.get("data") if isinstance(out.get("data"), dict) else {}
    return (out.get("text") or data.get("text") or out.get("content")
            or out.get("message") or "")


def vocab():
    now = time.time()
    if now - _vocab_cache["t"] < 60:
        return _vocab_cache["data"]
    try:
        out = subprocess.run(
            ["hex", "vocabulary", "list", "--json"],
            capture_output=True, timeout=10, check=True,
        ).stdout.decode()
        entries = json.loads(out).get("entries", [])
        data = [
            {"term": e["term"], "sounds_like": e.get("sounds_like", [])}
            for e in entries
        ]
    except Exception:
        return _vocab_cache["data"]
    _vocab_cache.update(t=now, data=data)
    return data


def play_sound(name):
    """Synthesized UI chimes, generated once at startup, played via paplay.
    Server-side on purpose: browser autoplay policy silences page audio
    until a gesture, and Done/Polish feedback must never be flaky."""
    path = SOUNDS.get(name)
    if path:
        subprocess.Popen(["paplay", path],
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def _make_sound(name, segments):
    import wave, struct, math
    rate = 22050
    frames = bytearray()
    for freq, ms in segments:
        n = int(rate * ms / 1000)
        fade_in = max(1, int(rate * 0.008))
        fade_out = max(1, int(rate * 0.03))
        for i in range(n):
            env = min(1.0, i / fade_in, (n - i) / fade_out)
            frames += struct.pack(
                "<h", int(11000 * env * math.sin(2 * math.pi * freq * i / rate)))
    path = f"/tmp/ramble_{name}.wav"
    with wave.open(path, "w") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(bytes(frames))
    return path


SOUNDS = {
    "open": _make_sound("open", [(660, 150)]),
    "polish": _make_sound("polish", [(520, 110), (780, 150)]),
    "done": _make_sound("done", [(780, 110), (1040, 180)]),
}


# ---- Hex live streams (/streams) -------------------------------------------
_stream = None                      # {id, ownerToken, port, token, partials}
_stream_lock = threading.Lock()


def _log(msg):
    print(f"[{time.strftime('%H:%M:%S')}] {msg}", flush=True)


def _hex_stream_req(method, path, body=b"", headers=None, timeout=30, st=None):
    """One request to Hex with its own connection. Returns (status, bytes).
    Uses the held stream's port/token when given, else fresh discovery."""
    if st is None:
        disc = _read_json(HEX_DISCOVERY)
        if not disc:
            raise RuntimeError("hex-down")
        port, token = disc["port"], disc.get("token")
    else:
        port, token = st["port"], st["token"]
    h = {"Authorization": "Bearer " + str(token or ""),
         "Content-Length": str(len(body))}
    if st is not None:
        h["X-Hex-Stream-Token"] = st["ownerToken"]
    h.update(headers or {})
    c = http.client.HTTPConnection("127.0.0.1", port, timeout=timeout)
    try:
        c.request(method, path, body=body, headers=h)
        r = c.getresponse()
        return r.status, r.read()
    finally:
        c.close()


def _hex_code(status, body):
    try:
        return json.loads(body).get("code") or f"hex-{status}"
    except Exception:
        return f"hex-{status}"


def _stream_get():
    with _stream_lock:
        return _stream


def _stream_drop(st):
    global _stream
    with _stream_lock:
        if _stream is st:
            _stream = None


def stream_cancel_held():
    """Cancel + forget whatever stream the proxy holds. Never raises."""
    global _stream
    with _stream_lock:
        st, _stream = _stream, None
    if st:
        try:
            _hex_stream_req("POST", f"/streams/{st['id']}/cancel", st=st, timeout=5)
        except Exception:
            pass
        _log(f"stream {st['id']} cancel (partials={st['partials']})")


def hex_streams_capable():
    try:
        disc = _read_json(HEX_DISCOVERY)
        if not disc:
            return False
        c = http.client.HTTPConnection("127.0.0.1", disc["port"], timeout=3)
        try:
            c.request("GET", "/capabilities",
                      headers={"Authorization": "Bearer " + str(disc.get("token") or "")})
            r = c.getresponse()
            data = json.loads(r.read())
        finally:
            c.close()
        return bool(data.get("streams")) if r.status == 200 else False
    except Exception:
        return False


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt, *args):
        pass

    def _send(self, code, obj, raw=None, ctype="application/json"):
        body = raw if raw is not None else json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _err(self, code, msg):
        self._send(code, {"error": msg})

    def _origin_ok(self):
        """Reject cross-site/DNS-rebinding requests: only our own page may call."""
        hosts = (f"127.0.0.1:{PORT}", f"localhost:{PORT}")
        origin = self.headers.get("Origin")
        ok = self.headers.get("Host") in hosts and (
            origin is None or origin in tuple("http://" + h for h in hosts))
        if not ok:
            self._err(403, "forbidden-origin")
        return ok

    def do_GET(self):
        if self.path in ("/", "/index.html"):
            try:
                with open(os.path.join(STATIC_DIR, "index.html"), "rb") as f:
                    self._send(200, None, raw=f.read(), ctype="text/html; charset=utf-8")
            except OSError:
                self._err(404, "no-index")
        elif self.path == "/api/status":
            self._send(200, {
                "hex": hex_health(),
                "opencode": opencode_health(),
                "model": hex_model(),
                "streams": hex_streams_capable(),
            })
        elif self.path == "/api/stream/events":
            if not self._origin_ok():
                return
            self._stream_events()
        elif self.path.startswith("/api/sound"):
            if not self._origin_ok():
                return
            # audible feedback: n=open|polish|done (server-side paplay)
            play_sound(self.path.split("n=")[-1].split("&")[0])
            self._send(200, {"ok": True})
        elif self.path == "/api/vocab":
            self._send(200, {"entries": vocab()})
        else:
            self._err(404, "not-found")

    def do_POST(self):
        if not self._origin_ok():
            return
        length = int(self.headers.get("Content-Length") or 0)
        if self.path == "/api/transcribe":
            wav = self.rfile.read(length)
            if not wav:
                return self._err(400, "empty-body")
            try:
                t0 = time.time()
                text = transcribe(wav)
                print(f"[{time.strftime('%H:%M:%S')}] chunk {len(wav)}B -> "
                      f"{len(text)} chars in {int((time.time() - t0) * 1000)}ms",
                      flush=True)
                self._send(200, {"text": text})
            except urllib.error.HTTPError as e:
                self._err(502, f"hex-{e.code}")
            except RuntimeError as e:
                self._err(503, str(e))
            except Exception as e:
                self._err(502, f"transcribe-failed: {e}")
        elif self.path == "/api/polish":
            try:
                req = json.loads(self.rfile.read(length) or b"{}")
                text = (req.get("text") or "").strip()
            except ValueError:
                return self._err(400, "bad-json")
            if not text:
                return self._err(400, "empty-text")
            try:
                self._send(200, {"text": polish(text)})
            except RuntimeError as e:
                self._err(503, str(e))
            except Exception as e:
                self._err(502, f"polish-failed: {e}")
        elif self.path == "/api/listify":
            try:
                req = json.loads(self.rfile.read(length) or b"{}")
                text = (req.get("text") or "").strip()
            except ValueError:
                return self._err(400, "bad-json")
            if not text:
                return self._err(400, "empty-text")
            try:
                self._send(200, {"text": polish(text, LISTIFY_PROMPT)})
            except RuntimeError as e:
                self._err(503, str(e))
            except Exception as e:
                self._err(502, f"listify-failed: {e}")
        elif self.path == "/api/copy":
            try:
                req = json.loads(self.rfile.read(length) or b"{}")
                text = req.get("text") or ""
            except ValueError:
                return self._err(400, "bad-json")
            try:
                subprocess.run(["wl-copy"], input=text.encode(), check=True,
                               timeout=5)
                time.sleep(0.15)
                # read the clipboard back so we can prove what actually landed
                back = subprocess.run(["wl-paste", "--no-newline"],
                                      capture_output=True, timeout=5
                                      ).stdout.decode(errors="replace")
            except Exception as e:
                return self._err(502, f"copy-failed: {e}")
            words = len(text.split())
            print(f"[{time.strftime('%H:%M:%S')}] copy {len(text)} chars, "
                  f"{words} words, verified={back == text}", flush=True)
            try:
                subprocess.Popen(["notify-send", "Ramble", f"Copied {words} words"])
            except Exception:
                pass
            self._send(200, {"ok": True, "verified": back == text})
        elif self.path.startswith("/api/close"):
            # browsers block window.close() for CLI-opened windows; the
            # compositor closes it instead (match by title "Ramble").
            # ?paste=1 → after closing, give focus back to the previous
            # window and inject Ctrl+V so the text lands where you were.
            paste = "paste=1" in self.path
            try:
                out = subprocess.run(["hyprctl", "clients", "-j"],
                                     capture_output=True, timeout=5, check=True
                                     ).stdout.decode()
                for c in json.loads(out):
                    if (c.get("title") or "").lower() == "ramble":
                        subprocess.run(
                            ["hyprctl", "dispatch",
                             'hl.dsp.window.close({ window = "address:%s" })'
                             % c["address"]],
                            capture_output=True, timeout=5)
                if paste:
                    time.sleep(0.45)   # let focus return to the target window
                    cls = ""
                    try:
                        aw = subprocess.run(["hyprctl", "activewindow", "-j"],
                                            capture_output=True, timeout=5
                                            ).stdout.decode()
                        cls = (json.loads(aw).get("class") or "").lower()
                    except Exception:
                        pass
                    term = any(t in cls for t in TERMINALS)
                    keys = (["-M", "ctrl", "-M", "shift", "-k", "v",
                             "-m", "shift", "-m", "ctrl"] if term
                            else ["-M", "ctrl", "-k", "v", "-m", "ctrl"])
                    subprocess.run(["wtype"] + keys, timeout=5)
                    print(f"[{time.strftime('%H:%M:%S')}] pasted "
                          f"({'ctrl+shift+v' if term else 'ctrl+v'}) into "
                          f"class={cls!r}", flush=True)
                self._send(200, {"ok": True})
            except Exception as e:
                self._err(502, f"close-failed: {e}")
        elif self.path == "/api/resize":
            # window grows with the text: page reports desired height
            try:
                req = json.loads(self.rfile.read(length) or b"{}")
                h = max(280, min(1600, int(req.get("height", 480))))
                out = subprocess.run(["hyprctl", "clients", "-j"],
                                     capture_output=True, timeout=5, check=True
                                     ).stdout.decode()
                for c in json.loads(out):
                    if (c.get("title") or "").lower() == "ramble":
                        subprocess.run(
                            ["hyprctl", "dispatch",
                             'hl.dsp.window.resize({ window = "address:%s",'
                             ' x = 700, y = %d })' % (c["address"], h)],
                            capture_output=True, timeout=5)
                        # growing floats anchors at center → re-pin to top-left
                        subprocess.run(
                            ["hyprctl", "dispatch",
                             'hl.dsp.window.move({ window = "address:%s",'
                             ' x = 40, y = 40 })' % c["address"]],
                            capture_output=True, timeout=5)
                self._send(200, {"ok": True})
            except Exception as e:
                self._err(502, f"resize-failed: {e}")
        elif self.path == "/api/log":
            # client-side beacon: page errors + click trail, lands in server.log
            try:
                msg = json.loads(self.rfile.read(length) or b"{}").get("msg", "")
                print(f"[{time.strftime('%H:%M:%S')}] page: {msg}", flush=True)
            except Exception:
                pass
            self._send(200, {"ok": True})
        elif self.path.startswith("/api/stream/"):
            self._stream_post(length)
        else:
            self._err(404, "not-found")

    # ---- /api/stream/* ----------------------------------------------------
    def _stream_post(self, length):
        global _stream
        body = self.rfile.read(length) if length else b""
        action = self.path[len("/api/stream/"):]
        if action == "start":
            stream_cancel_held()
            try:
                disc = _read_json(HEX_DISCOVERY)
                if not disc:
                    return self._err(503, "hex-down")
                st, out = _hex_stream_req(
                    "POST", "/streams",
                    json.dumps({"sampleFormat": "s16le", "sampleRate": 16000}).encode(),
                    {"Content-Type": "application/json"}, timeout=30)
            except RuntimeError as e:
                return self._err(503, str(e))
            except Exception as e:
                return self._err(502, f"stream-start-failed: {type(e).__name__}")
            if st not in (200, 201):
                return self._err(st, _hex_code(st, out))
            try:
                info = json.loads(out)
                held = {"id": info["id"], "ownerToken": info["ownerToken"],
                        "port": disc["port"], "token": disc.get("token"),
                        "partials": bool(info.get("partials"))}
            except Exception:
                return self._err(502, "hex-bad-stream-reply")
            with _stream_lock:
                _stream = held
            _log(f"stream {held['id']} start (partials={held['partials']})")
            self._send(200, {"ok": True, "partials": held["partials"],
                             "model": info.get("model")})
            return
        st = _stream_get()
        if action == "cancel":
            stream_cancel_held()
            return self._send(200, {"ok": True})
        if not st:
            return self._err(409, "no-stream")
        if action == "audio":
            try:
                code, out = _hex_stream_req(
                    "POST", f"/streams/{st['id']}/audio", body,
                    {"Content-Type": "application/octet-stream"}, st=st, timeout=15)
            except Exception as e:
                return self._err(502, f"stream-audio-failed: {type(e).__name__}")
            if code in (200, 204):
                return self._send(200, {"ok": True})
            err = _hex_code(code, out)
            if err in ("lease-expired", "not-found"):
                _stream_drop(st)
            self._err(code, err)
        elif action == "finish":
            try:
                code, out = _hex_stream_req(
                    "POST", f"/streams/{st['id']}/finish", st=st, timeout=130)
            except Exception as e:
                _stream_drop(st)
                return self._err(502, f"stream-finish-failed: {type(e).__name__}")
            _stream_drop(st)
            if code != 200:
                return self._err(code, _hex_code(code, out))
            try:
                j = json.loads(out)
                _log(f"stream {st['id']} finish (partials={st['partials']}, "
                     f"{len(j.get('text') or '')} chars, {j.get('durationMs')}ms)")
            except Exception:
                pass
            self._send(200, None, raw=out)
        else:
            self._err(404, "not-found")

    def _stream_events(self):
        """Relay Hex's SSE to the browser until it ends or the client leaves."""
        self.close_connection = True
        st = _stream_get()
        if not st:
            return self._err(409, "no-stream")
        conn = http.client.HTTPConnection("127.0.0.1", st["port"], timeout=40)
        try:
            try:
                conn.request("GET", f"/streams/{st['id']}/events", headers={
                    "Authorization": "Bearer " + str(st["token"] or ""),
                    "X-Hex-Stream-Token": st["ownerToken"],
                    "Accept": "text/event-stream"})
                r = conn.getresponse()
            except Exception as e:
                return self._err(502, f"stream-events-failed: {type(e).__name__}")
            if r.status != 200:
                return self._err(r.status, _hex_code(r.status, r.read()))
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Connection", "close")
            self.end_headers()
            self.wfile.flush()
            try:
                while True:
                    line = r.readline()
                    if not line:
                        break
                    self.wfile.write(line)
                    self.wfile.flush()
                    if line.startswith(b"data:"):
                        try:
                            t = json.loads(line[5:]).get("type")
                        except Exception:
                            t = None
                        if t in ("final", "cancelled", "error"):
                            # flush the trailing blank line, then stop
                            self.wfile.write(b"\n")
                            self.wfile.flush()
                            break
            except (BrokenPipeError, ConnectionResetError, TimeoutError, OSError):
                pass
        finally:
            conn.close()


if __name__ == "__main__":
    server = ThreadingHTTPServer(("127.0.0.1", PORT), Handler)
    print(f"ramble proxy on http://127.0.0.1:{PORT}")
    server.serve_forever()
