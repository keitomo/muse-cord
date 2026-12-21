#!/bin/sh
# Run the musegadget service (Muse connection) and the Discord monitor.
# If either exits, stop the container so Docker restarts it cleanly.
set -u

# Custom commands run with a scrubbed environment, so hand the bot
# token over as a file the tool script reads. data/ is a local volume.
mkdir -p /app/data
printf %s "$MUSE_CORD_BOT_TOKEN" > /app/data/bot_token
chmod 600 /app/data/bot_token

musegadget run --run-as root &
gadget_pid=$!

python -u monitor_gadget.py &
monitor_pid=$!

trap 'kill $gadget_pid $monitor_pid 2>/dev/null' TERM INT

while kill -0 "$gadget_pid" 2>/dev/null && kill -0 "$monitor_pid" 2>/dev/null; do
  sleep 5
done

kill "$gadget_pid" "$monitor_pid" 2>/dev/null
wait
exit 1
