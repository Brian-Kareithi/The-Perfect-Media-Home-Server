#!/usr/bin/env bash
# One-shot clean-up after a media disk was missing and came back.
#
# Runs only while $STATE_DIR/pool-recover-pending exists (staggered-start.sh
# creates it when it stops the downloads because a disk vanished). Safe to run
# by hand at any time.
#   1. restart every container that mounts the pool, so it sees the real disks
#   2. qBittorrent: recheck torrents that lost their files, then resume all
#   3. ask Sonarr/Radarr/Lidarr to rescan the library
set -u
ROOT=$(cd "$(dirname "$(readlink -f "$0")")/.." && pwd)
envv() { grep -m1 "^$1=" "$ROOT/.env" 2>/dev/null | cut -d= -f2- | tr -d "\"'"; }
STATE_DIR=$(envv STATE_DIR); STATE_DIR=${STATE_DIR:-$HOME/.local/state/media-server}
APPDATA=$(envv APPDATA); APPDATA=${APPDATA:-/opt/appdata}
MARK=$STATE_DIR/pool-recover-pending
[[ -e $MARK ]] || exit 0
"$ROOT/scripts/pool-ok" || { echo "pool not healthy yet, not recovering"; exit 1; }
log() { echo "[pool-recover] $*"; }

for c in jellyfin homepage; do docker restart "$c" >/dev/null 2>&1 && log "restarted $c"; done
for c in qbittorrent sonarr radarr lidarr; do
  docker restart "$c" >/dev/null 2>&1 || docker start "$c" >/dev/null 2>&1; log "started $c"
done

Q=http://localhost:8080/api/v2
until curl -sf -m 5 $Q/app/version >/dev/null; do sleep 5; done
bad=$(curl -s $Q/torrents/info | python3 -c 'import json,sys;print("|".join(t["hash"] for t in json.load(sys.stdin) if t["state"] in ("missingFiles","error")))')
if [[ -n $bad ]]; then
  curl -s -d "hashes=$bad" $Q/torrents/recheck >/dev/null
  log "rechecking $(tr '|' '\n' <<<"$bad" | wc -l) torrents"
  for _ in $(seq 1 360); do   # up to 3 h for rechecks
    n=$(curl -s "$Q/torrents/info?filter=checking" | python3 -c 'import json,sys;print(len(json.load(sys.stdin)))')
    [[ $n == 0 ]] && break; sleep 30
  done
fi
curl -s -d "hashes=all" $Q/torrents/start >/dev/null    # qBittorrent 5.x
curl -s -d "hashes=all" $Q/torrents/resume >/dev/null   # qBittorrent 4.x
still=$(curl -s $Q/torrents/info | python3 -c 'import json,sys;print(sum(t["state"] in ("missingFiles","error") for t in json.load(sys.stdin)))')

for a in "8989 v3 sonarr RescanSeries" "7878 v3 radarr RescanMovie" "8686 v1 lidarr RescanFolders"; do
  set -- $a
  [[ -f $APPDATA/$3/config.xml ]] || continue
  k=$(grep -oP '(?<=<ApiKey>)[^<]+' "$APPDATA/$3/config.xml")
  for _ in $(seq 1 60); do curl -sf -m 5 -H "X-Api-Key: $k" "localhost:$1/api/$2/system/status" >/dev/null && break; sleep 5; done
  curl -s -X POST -H "X-Api-Key: $k" -H 'Content-Type: application/json' -d "{\"name\":\"$4\"}" "localhost:$1/api/$2/command" >/dev/null
done
log "library rescans queued"

rm -f "$MARK"
url=$(envv DISCORD_WEBHOOK_URL)
[[ -n $url ]] && curl -s -m 10 -H 'Content-Type: application/json' -A media-server-scripts \
  -d "{\"username\":\"Media Server\",\"content\":\"✅ Media pool recovered: containers restarted, torrents rechecked + resumed ($still still missing files), libraries rescanned.\"}" "$url" >/dev/null
log "done ($still torrents still missing files)"
