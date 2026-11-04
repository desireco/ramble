# Ramble — voice-narration writing overlay. Zero dependencies.

# Start the proxy server in the foreground.
run:
    python3 server.py

# Start the server if needed, then open the overlay window.
open:
    ./scripts/open.sh

# Stop the proxy server.
stop:
    fuser -k 7341/tcp 2>/dev/null || true
