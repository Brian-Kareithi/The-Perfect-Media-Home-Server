#!/usr/bin/env python3
"""Keep Radarr from grabbing fake releases of movies that aren't out yet.

A movie counts as "out" once its digital or physical (disc) release date has
passed. Cinema-only movies have no legitimate WEB/BluRay copy, so anything
Radarr finds for them is a fake.

Not out yet:
  - file on disk  -> grab blocklisted, file + torrent deleted
  - in the queue  -> removed from qBit + blocklisted
  - monitored     -> unmonitored + tag "awaiting-release" (Radarr stops searching)
Out now and tagged "awaiting-release":
  - monitored again, tag removed, search started
Old movies with missing release data (cinema date > 200 days ago) count as out.
Sonarr: a download whose episodes ALL air more than EARLY_HOURS from now is a
fake too, so it is removed + blocklisted. Library files are never touched.
Usage: unreleased-guard.py [--dry-run]
"""
import sys, urllib.parse
from datetime import datetime, timezone, timedelta
from common import QBIT, arr, discord, http, require_pool

require_pool()

DRY = "--dry-run" in sys.argv
TAG = "awaiting-release"
NOW = datetime.now(timezone.utc)
EARLY_HOURS = 12         # real releases can appear a little before the listed air time


def call(path, method="GET", data=None):
    return arr("Radarr", path, method, data)


def d(s):
    return datetime.fromisoformat(s.replace("Z", "+00:00")) if s else None


def is_out(m):
    rel = [x for x in (d(m.get("digitalRelease")), d(m.get("physicalRelease"))) if x]
    if any(x <= NOW for x in rel):
        return True
    cin = d(m.get("inCinemas"))
    if not rel and cin and cin < NOW - timedelta(days=200):
        return True          # old movie, release data just missing
    return False


tags = {t["label"]: t["id"] for t in call("tag")}
if TAG not in tags and not DRY:
    tags[TAG] = call("tag", "POST", {"label": TAG})["id"]
tid = tags.get(TAG, -1)

queue = call("queue?pageSize=1000")["records"]
held, released, removed = [], [], []

for m in call("movie"):
    title = f"{m['title']} ({m['year']})"
    if is_out(m):
        if tid in m.get("tags", []):
            released.append(title)
            if not DRY:
                m["tags"] = [t for t in m["tags"] if t != tid]
                m["monitored"] = True
                call(f"movie/{m['id']}", "PUT", m)
                call("command", "POST", {"name": "MoviesSearch", "movieIds": [m["id"]]})
        continue

    # --- not out yet ---
    # pause it FIRST: blocklisting a grab can trigger a new search while monitored
    if m["monitored"] or tid not in m.get("tags", []):
        held.append(title)
        if not DRY:
            u = call(f"movie/{m['id']}")
            u["monitored"] = False
            u["tags"] = sorted(set(u.get("tags", [])) | {tid})
            call(f"movie/{m['id']}", "PUT", u)
    for q in [q for q in queue if q.get("movieId") == m["id"]]:
        removed.append(f"{title}: `{q['title'][:70]}` (downloading)")
        if not DRY:
            call(f"queue/{q['id']}?removeFromClient=true&blocklist=true&skipRedownload=true", "DELETE")
    if m.get("hasFile"):
        f = m["movieFile"]
        removed.append(f"{title}: `{f['relativePath'][:70]}`")
        if not DRY:
            hist = call(f"history/movie?movieId={m['id']}")
            grab = next((h for h in hist if h["eventType"] == "grabbed"), None)
            if grab:
                try:
                    call(f"history/failed/{grab['id']}", "POST")       # blocklists that release
                except Exception as e:
                    print("blocklist failed:", e)
                if grab.get("downloadId"):
                    form = urllib.parse.urlencode({"hashes": grab["downloadId"].lower(), "deleteFiles": "true"})
                    http(QBIT + "/api/v2/torrents/delete", "POST", form.encode(),
                         {"Content-Type": "application/x-www-form-urlencoded"})
            call(f"moviefile/{f['id']}", "DELETE")



def early_downloads(records, now):
    """Queue records grouped by download, where every episode is still well before air."""
    groups = {}
    for q in records:
        groups.setdefault(q.get("downloadId") or q["id"], []).append(q)
    limit = now + timedelta(hours=EARLY_HOURS)
    airs = lambda q: d((q.get("episode") or {}).get("airDateUtc"))
    return [g for g in groups.values() if all(airs(q) and airs(q) > limit for q in g)]


early = []
try:
    sq = arr("Sonarr", "queue?pageSize=5000&includeSeries=true&includeEpisode=true")["records"]
    for g in early_downloads(sq, NOW):
        early.append(f"{(g[0].get('series') or {}).get('title', '?')}: `{g[0]['title'][:70]}`")
        if not DRY:
            arr("Sonarr", "queue/bulk?removeFromClient=true&blocklist=true&skipRedownload=true",
                "DELETE", {"ids": [q["id"] for q in g]})
except Exception as e:       # Sonarr down: still report the movies
    print("sonarr:", e)

lines = []
if early:
    lines.append("[ban] Removed fake releases of episodes that haven't aired yet (blocklisted):")
    lines += [f"• {x}" for x in early]
if removed:
    lines.append("[ban] Removed fake releases of movies that aren't out yet (blocklisted):")
    lines += [f"• {x}" for x in removed]
if held:
    lines.append("[wait] Waiting for the real streaming/disc release: " + ", ".join(held))
if released:
    lines.append("[movie] Now released, searching: " + ", ".join(released))
if lines:
    msg = "\n".join(lines)
    print(msg) if DRY else discord(msg, app="radarr")
