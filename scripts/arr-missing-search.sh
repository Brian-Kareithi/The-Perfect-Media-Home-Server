#!/usr/bin/env bash
# Daily: ask Radarr and Sonarr to search again for everything still missing.
# (They only search automatically when something is first added or appears in
# an RSS feed; this catches releases that turned up later.)
ROOT=$(cd "$(dirname "$(readlink -f "$0")")/.." && pwd)
"$ROOT/scripts/pool-ok" >/dev/null || exit 0      # a media disk is missing: skip
APPDATA=$(grep -m1 '^APPDATA=' "$ROOT/.env" | cut -d= -f2- | tr -d "\"'")
key() { grep -oP '(?<=<ApiKey>)[^<]+' "$APPDATA/$1/config.xml"; }
curl -s -X POST -H "X-Api-Key: $(key radarr)" -H 'Content-Type: application/json' \
  -d '{"name":"MissingMoviesSearch"}' http://localhost:7878/api/v3/command >/dev/null
curl -s -X POST -H "X-Api-Key: $(key sonarr)" -H 'Content-Type: application/json' \
  -d '{"name":"MissingEpisodeSearch","monitored":true}' http://localhost:8989/api/v3/command >/dev/null
