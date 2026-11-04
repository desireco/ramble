#!/usr/bin/env bash
# Ramble launcher: start the proxy if it's down, then open the overlay window.
# Used by the Hyper+T bind and `just open`.
set -u
dir="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
url="http://127.0.0.1:7341"

if ! curl -sf "$url/api/status" >/dev/null 2>&1; then
  setsid nohup python3 "$dir/server.py" >> "$dir/server.log" 2>&1 &
  for _ in $(seq 1 30); do
    curl -sf "$url/api/status" >/dev/null 2>&1 && break
    sleep 0.1
  done
fi

exec omarchy-launch-webapp "$url"
