#!/usr/bin/env bash
# OPTIONAL. Night sleep: suspend to RAM at night, wake up by itself in the morning
# (RTC alarm). Saves power and disk wear when nobody is watching. Runs as root
# from the systemd units that scripts/install-night-sleep.sh creates.
#
#   night-sleep.sh        (timer, 10 min before SLEEP_AT): warn, wait, then sleep
#   night-sleep.sh boot   (every boot): if the server came on during the night
#                         (power came back after a cut), go back to sleep
#
# Skip one night:   touch ~/.night-sleep-skip     (checked right before sleeping)
# Waits (5-minute steps, max 1 hour) while someone is playing something in Jellyfin.
set -u
MODE=${1:-timer}
ROOT=$(cd "$(dirname "$(readlink -f "$0")")/.." && pwd)
envv() { grep -m1 "^$1=" "$ROOT/.env" 2>/dev/null | cut -d= -f2- | tr -d "\"'"; }
OWNER_HOME=$(stat -c %U "$ROOT" | xargs getent passwd | cut -d: -f6)
SKIP=$OWNER_HOME/.night-sleep-skip
TZN=$(envv TZ);              TZN=${TZN:-UTC}
WAKE_AT=$(envv WAKE_AT);     WAKE_AT=${WAKE_AT:-07:30}
IFACE=$(envv NET_IFACE)
JKEY=$(envv JELLYFIN_API_KEY)
LOG=/var/log/night-sleep.log
log() { echo "$(TZ=$TZN date '+%F %T') [$MODE] $*" >> "$LOG"; }
hm() { TZ=$TZN date -d "@$1" '+%H:%M'; }

notify() {   # notify "text" [tries]  (retries: the router may still be booting)
  local url tries=${2:-6} i
  url=$(envv DISCORD_WEBHOOK_URL); [ -n "$url" ] || return 0
  for i in $(seq 1 "$tries"); do
    python3 -c 'import json,sys;print(json.dumps({"username":"Media Server","content":sys.argv[1]}))' "$1" \
      | curl -sf -m 15 -A media-server-scripts -H 'Content-Type: application/json' -d @- "$url" >/dev/null && return 0
    sleep 10
  done
  log "could not send: $1"
}

next_wake() {   # next WAKE_AT that is at least 30 min away
  local w; w=$(TZ=$TZN date -d "today $WAKE_AT" +%s)
  [ "$w" -le $(( $(date +%s) + 1800 )) ] && w=$(TZ=$TZN date -d "tomorrow $WAKE_AT" +%s)
  echo "$w"
}

exec 9>/run/night-sleep.lock
flock -n 9 || { log "another copy is running"; exit 0; }

if [ "$MODE" = boot ]; then
  SLEEP_AT=$(envv SLEEP_AT); SLEEP_AT=${SLEEP_AT:-23:00}
  mins() { echo $(( 10#${1%%:*} * 60 + 10#${1##*:} )); }
  now=$(mins "$(TZ=$TZN date +%H:%M)")
  start=$(( $(mins "$SLEEP_AT") - 10 ))   # night window: 10 min before SLEEP_AT ...
  end=$(( $(mins "$WAKE_AT") - 30 ))      # ... until 30 min before WAKE_AT (wraps midnight)
  if [ "$now" -lt "$start" ] && [ "$now" -ge "$end" ]; then exit 0; fi
  notify "🌙 Server came on during the night ($(TZ=$TZN date +%H:%M)), probably after a power cut. Going back to sleep in 10 minutes until $WAKE_AT. To keep it on: touch ~/.night-sleep-skip" 30
else
  if [ -e "$SKIP" ]; then rm -f "$SKIP"; notify "☀️ Night sleep skipped tonight, server stays on."; exit 0; fi
  notify "🌙 Server going to sleep in 10 minutes (wakes at $WAKE_AT). To keep it on tonight: touch ~/.night-sleep-skip"
fi
sleep 600
if [ -e "$SKIP" ]; then rm -f "$SKIP"; notify "☀️ Night sleep cancelled, server stays on."; exit 0; fi

# Someone watching? Wait for them (needs JELLYFIN_API_KEY in .env).
if [ -n "$JKEY" ]; then
  for i in $(seq 1 12); do
    n=$(curl -s -m 10 -H "Authorization: MediaBrowser Token=\"$JKEY\"" http://127.0.0.1:8096/Sessions \
        | python3 -c 'import json,sys
try: print(sum(1 for s in json.load(sys.stdin) if s.get("NowPlayingItem") and not s.get("PlayState",{}).get("IsPaused")))
except Exception: print(0)')
    [ "${n:-0}" -eq 0 ] && break
    [ "$i" -eq 1 ] && notify "🎬 Someone is watching Jellyfin: sleep postponed (checking every 5 min, max 1 hour)."
    sleep 300
  done
fi

wake=$(next_wake)
if [ $(( wake - $(date +%s) )) -gt $(( 12 * 3600 )) ]; then log "too close to morning, staying up"; exit 0; fi
notify "😴 Server is going to sleep now. Back at $(hm "$wake")." 3
log "sleeping, wake at $(TZ=$TZN date -d @"$wake" '+%F %T')"
if [ -n "$IFACE" ]; then   # allow Wake-on-LAN (magic packet) as a manual way to wake it
  ethtool -s "$IFACE" wol g 2>/dev/null
  echo enabled > "/sys/class/net/$IFACE/device/power/wakeup" 2>/dev/null
fi
sync
if ! rtcwake -m mem -t "$wake" >> "$LOG" 2>&1; then
  log "rtcwake failed"; notify "⚠️ Night sleep failed (suspend did not work). Server stays on."; exit 1
fi

early=$(( wake - $(date +%s) ))
for i in $(seq 1 60); do ping -c1 -W2 1.1.1.1 >/dev/null 2>&1 && break; sleep 2; done
if [ "$early" -gt 120 ]; then
  notify "☀️ Server woken early at $(TZ=$TZN date +%H:%M). It stays on until tonight." 30
else
  notify "☀️ Server is awake. Jellyfin, downloads and everything else are back." 30
fi
