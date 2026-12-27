#!/usr/bin/env python3
"""Cancel (delete) open Seerr requests whose content is already on disk.

Open = request status "approved" (still waiting).
Already available = movie: Radarr has the file.
                    tv: every requested season has all of its aired, monitored
                        episodes on disk in Sonarr (unaired episodes don't count).
Deleting a Seerr request does NOT touch the files or Sonarr/Radarr.
Posts one short Discord line when something is cancelled.
Usage: seerr-cancel-available.py [--dry-run]
"""
import json, sys
from pathlib import Path
from common import APPDATA, SEERR, api_key, http, discord, require_pool

require_pool()

DRY = "--dry-run" in sys.argv
SK = json.loads((Path(APPDATA) / "seerr" / "settings.json").read_text())["main"]["apiKey"]
ARR = {
    "sonarr": ("http://localhost:8989/api/v3/", api_key("sonarr")),
    "radarr": ("http://localhost:7878/api/v3/", api_key("radarr")),
}


def call(url, key, method="GET"):
    return http(url, method, None, {"X-Api-Key": key})


series = {s["tvdbId"]: s for s in call(ARR["sonarr"][0] + "series", ARR["sonarr"][1])}
movies = {m["tmdbId"]: m for m in call(ARR["radarr"][0] + "movie", ARR["radarr"][1])}

reqs, skip = [], 0
while True:
    page = call(f"{SEERR}request?take=100&skip={skip}&filter=approved", SK)["results"]
    reqs += page
    if len(page) < 100:
        break
    skip += 100

cancel = []
for r in reqs:
    m = r["media"]
    if r["type"] == "movie":
        mv = movies.get(m["tmdbId"])
        if mv and mv["hasFile"]:
            cancel.append((r["id"], mv["title"]))
    else:
        s = series.get(m.get("tvdbId"))
        if not s:
            continue
        stats = {x["seasonNumber"]: x.get("statistics", {}) for x in s["seasons"]}
        wanted = [x["seasonNumber"] for x in r["seasons"]]
        def done(n):
            st = stats.get(n)
            return st and st.get("episodeCount", 0) > 0 and st["episodeFileCount"] >= st["episodeCount"]
        if wanted and all(done(n) for n in wanted):
            cancel.append((r["id"], f"{s['title']} S" + ",".join(map(str, wanted))))

for rid, title in cancel:
    print(("would cancel" if DRY else "cancel"), rid, title)
    if not DRY:
        call(f"{SEERR}request/{rid}", SK, "DELETE")

if cancel and not DRY:
    discord("[ok] Cancelled Seerr requests already available: " + ", ".join(t for _, t in cancel), app="seerr")
