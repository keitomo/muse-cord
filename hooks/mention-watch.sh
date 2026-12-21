#!/usr/bin/env bash
# muse-cord wake hook: poll the queue file, wake the worker only when
# unleased items exist. Runs inside Muse's hook runtime (min 5s interval,
# no credentials, no LLM cost while silent).
set -euo pipefail
source "$HATCH_HOOK_RUNTIME"

BASE="${MUSE_CORD_DIR:-$HOME/muse-cord}"
QUEUE="${MUSE_CORD_QUEUE:-$BASE/data/queue.json}"

# Watchdog: if the monitor heartbeat is stale, wake Muse to restart it.
if [ -f "$BASE/bot_token" ]; then
  HB_AGE=$(python3 -c "import os,time; p='$BASE/data/heartbeat'; print(int(time.time()-os.path.getmtime(p)) if os.path.exists(p) else 99999)" 2>/dev/null || echo 99999)
  if [ "$HB_AGE" -gt 180 ]; then
    wake "monitor heartbeat stale" "{\"restart_monitor\": true, \"heartbeat_age_secs\": $HB_AGE}"
    exit 0
  fi
fi

if [ ! -f "$QUEUE" ]; then
  silent "no queue file yet" '{}'
  exit 0
fi

# Lease unleased items for 10 minutes so a second wake does not redo them,
# then hand them to the worker as the wake payload.
PAYLOAD="$(python3 - "$QUEUE" <<'PY'
import json, sys, time
path = sys.argv[1]
try:
    queue = json.load(open(path))
except Exception:
    print("")
    raise SystemExit
now = time.time()
ready = [i for i in queue if i.get("leased_until", 0) <= now]
if not ready:
    print("")
    raise SystemExit
for item in ready:
    item["leased_until"] = now + 600
tmp = path + ".tmp"
json.dump(queue, open(tmp, "w"), ensure_ascii=False)
import os
os.replace(tmp, path)
print(json.dumps({"items": ready}, ensure_ascii=False))
PY
)"

if [ -z "$PAYLOAD" ]; then
  silent "queue empty or all leased" '{}'
else
  wake "new discord messages" "$PAYLOAD"
fi
