#!/usr/bin/env bash
set -euo pipefail

public_url=${1:?public HTTPS URL is required}
local_url=${2:-http://127.0.0.1:8502}

healthy() {
  curl -fsS --connect-timeout 3 --max-time 5 -H 'Cache-Control: no-cache' "$1" 2>/dev/null |
    grep -Fxq '{"status":"ok"}'
}

# Restart only when the app responds locally and HTTPS fails repeatedly.
healthy "${local_url%/}/health" || exit 0
for attempt in 1 2 3; do
  now=$(date +%s)
  healthy "${public_url%/}/health?_xinfu_health=$now" && exit 0
  if [[ "$attempt" != 3 ]]; then sleep 2; fi
done
healthy "${local_url%/}/health" || exit 0
printf '%s\n' 'Xinfu HTTPS health check failed. Reconnecting the tunnel.'
systemctl --user try-restart xinfu-public-fixed-tunnel.service
