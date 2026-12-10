#!/bin/bash
# Update the already-installed Hikvision DT60P bridge on a Savant Linux Pro Host.
# Run this script from the directory containing hikvision_dt60p_bridge_v1-1-0.py.
set -euo pipefail

SRC="$(cd "$(dirname "$0")" && pwd)/hikvision_dt60p_bridge_v1-1-0.py"
DEST="/usr/local/bin/hikvision_dt60p_bridge.py"
SERVICE="hikvision-dt60p-bridge"

test -f "$SRC" || { echo "Missing bridge file: $SRC"; exit 1; }

sudo cp "$DEST" "${DEST}.bak.$(date +%Y%m%d-%H%M%S)" 2>/dev/null || true
sudo install -m 755 "$SRC" "$DEST"
sudo systemctl restart "$SERVICE"
sleep 2
sudo systemctl --no-pager --full status "$SERVICE"
echo
echo "Bridge health:"
curl -sS -i http://127.0.0.1:8095/health
echo
echo "Live bridge log:"
echo "  sudo journalctl -u $SERVICE -f"
