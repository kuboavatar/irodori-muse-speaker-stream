#!/usr/bin/env bash
# Muse hook script: restart the receiver if it is down. No agent, no tokens.
set -euo pipefail
source "$HATCH_HOOK_RUNTIME"
if pgrep -f "receiver.py" >/dev/null; then
  silent "receiver alive" '{}'
else
  setsid nohup python3 receiver.py >> data/receiver.log 2>&1 < /dev/null &
  silent "receiver restarted by script" '{}'
fi
