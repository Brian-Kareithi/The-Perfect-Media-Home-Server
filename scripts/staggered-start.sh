#!/usr/bin/env bash
# Staggered container startup after boot + crash watchdog + disk guard.
#
# WHY: after a power cut every container starts at the same moment and fights
# for the (cold) system disk. Jellyfin, the one thing people actually want, can
# take 10-15 minutes to come up. Here the non-essential containers have
# restart: "no" (docker leaves them down at boot) and this script starts them
# in waves: first wait until Jellyfin answers, then before each wave wait for
# the system disk to calm down.
#
# It then keeps running as:
#   * a watchdog: a delayed container that crashes (non-zero exit) is restarted.
#     A container you stop yourself (exit 0/137/143) stays stopped.
#   * a disk guard: if a media disk disappears, the containers that write to the
#     pool are stopped (and you get a Discord alert); when the disk is back they
#     are started again and scripts/pool-recover.sh tidies up.
#
# Installed as a systemd *user* service by scripts/install.sh.
set -u
ROOT=$(cd "$(dirname "$(readlink -f "$0")")/.." && pwd)
envv() { grep -m1 "^$1=" "$ROOT/.env" 2>/dev/null | cut -d= -f2- | tr -d "\"'"; }

# Waves, in order. Edit freely (names = container_name in docker-compose.yml).
WAVES=(
  "qbittorrent prowlarr flaresolverr"
  "sonarr radarr lidarr"
  "seerr"
)
# Containers that write to the media pool: never run while a disk is missing.
POOL_DEPENDENT="qbittorrent sonarr radarr lidarr"

DISK=$(envv SYSTEM_DISK); DISK=${DISK:-sda}   # the disk holding the OS + docker + appdata
JELLYFIN_URL=http://localhost:8096/health
JELLYFIN_MAX=900          # longest to wait for Jellyfin (s)
DISK_BUSY_PCT=40          # disk counts as "quiet" below this utilisation
DISK_MAX_WAIT=120         # longest to wait for a quiet disk before each wave (s)
WATCH_INTERVAL=60
STATE_DIR=$(envv STATE_DIR); STATE_DIR=${STATE_DIR:-$HOME/.local/state/media-server}
mkdir -p "$STATE_DIR"
POOL_STOPPED=0

log() { echo "[staggered-start] $*"; }

discord() {
  local url; url=$(envv DISCORD_WEBHOOK_URL)
  [[ -n $url ]] || return 0
  curl -s -m 10 -H 'Content-Type: application/json' -A media-server-scripts \
    -d "$(python3 -c 'import json,sys;print(json.dumps({"username":"Media Server","content":sys.argv[1]}))' "$1")" \
    "$url" >/dev/null
}

pool_guard() {
  local why
  if why=$("$ROOT/scripts/pool-ok"); then
    if (( POOL_STOPPED )); then
      log "media pool back, starting $POOL_DEPENDENT"
      docker start $POOL_DEPENDENT >/dev/null 2>&1
      discord "✅ Media disks are back. Downloads restarted."
      "$ROOT/scripts/pool-recover.sh"
      POOL_STOPPED=0
    fi
  elif (( ! POOL_STOPPED )); then
    log "media pool problem ($why), stopping $POOL_DEPENDENT"
    docker stop $POOL_DEPENDENT >/dev/null 2>&1
    touch "$STATE_DIR/pool-recover-pending"     # pool-recover.sh runs once the disk is back
    discord "💽 Media disk missing ($why). Downloads stopped until it is back. Check the drive and its cable."
    POOL_STOPPED=1
  fi
}

all_delayed() { printf '%s\n' "${WAVES[@]}" | tr ' ' '\n' | grep -v '^$'; }

# Disk utilisation % over N seconds (io_ticks, field 13 of /proc/diskstats)
disk_util() {
  local s=${1:-5} a b
  a=$(awk -v d="$DISK" '$3==d{print $13}' /proc/diskstats)
  sleep "$s"
  b=$(awk -v d="$DISK" '$3==d{print $13}' /proc/diskstats)
  [[ -z $a || -z $b ]] && { echo 0; return; }
  echo $(( (b - a) / (s * 10) ))
}

wait_disk_quiet() {
  local waited=0 quiet=0 u=0
  while (( waited < DISK_MAX_WAIT )); do
    u=$(disk_util 5); waited=$((waited + 5))
    if (( u < DISK_BUSY_PCT )); then
      quiet=$((quiet + 1)); (( quiet >= 2 )) && { log "disk quiet (${u}%) after ${waited}s"; return; }
    else
      quiet=0
    fi
  done
  log "disk still busy (${u}%) after ${DISK_MAX_WAIT}s, starting the next wave anyway"
}

until docker info >/dev/null 2>&1; do sleep 2; done

# Make sure docker itself never auto-starts the delayed containers at boot.
for c in $(all_delayed); do
  docker update --restart=no "$c" >/dev/null 2>&1 || log "warn: no container named $c"
done

docker start jellyfin >/dev/null 2>&1

# Gate 1: Jellyfin answers
t=0
until [[ $(curl -s -o /dev/null -w '%{http_code}' -m 5 "$JELLYFIN_URL") == 200 ]]; do
  (( t >= JELLYFIN_MAX )) && { log "Jellyfin not healthy after ${JELLYFIN_MAX}s, going ahead"; break; }
  sleep 5; t=$((t + 5))
done
log "Jellyfin gate passed after ${t}s"

# Gate 2: media disks (slow disks get 2 minutes, then downloads are held back)
t=0
until "$ROOT/scripts/pool-ok" >/dev/null || (( t >= 120 )); do sleep 5; t=$((t + 5)); done
pool_guard

for wave in "${WAVES[@]}"; do
  wait_disk_quiet
  for c in $wave; do
    state=$(docker inspect -f '{{.State.Status}}' "$c" 2>/dev/null) || continue
    if (( POOL_STOPPED )) && [[ " $POOL_DEPENDENT " == *" $c "* ]]; then
      log "skipping $c (media pool down)"; continue
    fi
    [[ $state != running ]] && { log "starting $c"; docker start "$c" >/dev/null || log "failed to start $c"; }
  done
done
log "all waves started; watching for crashes"
(( POOL_STOPPED )) || "$ROOT/scripts/pool-recover.sh"   # no-op unless a recovery is pending

while sleep "$WATCH_INTERVAL"; do
  pool_guard
  for c in $(all_delayed); do
    (( POOL_STOPPED )) && [[ " $POOL_DEPENDENT " == *" $c "* ]] && continue
    read -r state code < <(docker inspect -f '{{.State.Status}} {{.State.ExitCode}}' "$c" 2>/dev/null) || continue
    if [[ $state == exited && $code != 0 && $code != 137 && $code != 143 ]]; then
      log "$c exited with code $code, restarting"; docker start "$c" >/dev/null
    fi
  done
done
