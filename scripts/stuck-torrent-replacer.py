#!/usr/bin/env python3
"""Replace stuck or failed qBittorrent downloads with a different release.

Stuck  = not finished and no download progress (completed bytes) for HOURS hours.
         Covers dead magnets stuck on "downloading metadata" and torrents that
         trickle along without actually advancing.
Failed = qBittorrent reports error / missingFiles.
Fake   = a program posing as a video, bare or in a zip (see fake_check.py).
         Only checked for downloads in a Sonarr/Radarr queue.

If Sonarr/Radarr/Lidarr own it: remove + blocklist via their queue, so they
search again and grab a DIFFERENT release (the blocklisted one is never reused).
If no app owns it (e.g. a magnet added by hand): left alone, Discord alert only
(once per torrent), so hand-picked packs are never deleted automatically.

Progress is tracked in STATE between runs; run it hourly from cron.
Usage: stuck-torrent-replacer.py [--dry-run] [--hours=N] [--dead-only]
"""
import json, os, sys, time
from common import ENV, STATE_DIR, ARRS, QBIT, http, arr, discord, require_pool
from fake_check import is_fake

require_pool()   # a media disk is missing: do nothing, or we'd blocklist based on an empty pool

HOURS = float(ENV.get("STUCK_HOURS", 5))   # no progress for this long = stuck
STATE = STATE_DIR / "qbit-progress.json"
DRY = "--dry-run" in sys.argv
for _a in sys.argv[1:]:                     # one-off override: --hours=N
    if _a.startswith("--hours="):
        HOURS = float(_a.split("=", 1)[1])
DEAD_ONLY = "--dead-only" in sys.argv          # one-off: only torrents with 0 seeds and 0 speed
PAUSED = {"pausedDL", "stoppedDL"}          # paused on purpose (e.g. speed test): don't judge
FAILED = {"error", "missingFiles"}


now = time.time()
try:
    state = json.load(open(STATE))
except (OSError, ValueError):
    state = {}

torrents = http(QBIT + "/api/v2/torrents/info")
new_state, bad = {}, {}
for t in torrents:
    h = t["hash"].upper()
    if t["progress"] >= 1:
        continue
    prev = state.get(h, {})
    done = t["completed"]
    if prev and done > prev["done"]:
        since = now                                          # moved forward: reset clock
    elif prev:
        since = prev["since"]
    else:                                                    # first sighting
        since = t["added_on"] if done == 0 else now
    if t["state"] in PAUSED:
        since = max(since, now - 3600)                       # paused time doesn't count
    new_state[h] = {"done": done, "since": since, "alerted": prev.get("alerted", False)}
    if t["state"] in FAILED:
        bad[h] = (t["name"], "failed")
    elif DEAD_ONLY and (t["num_seeds"] > 0 or t["dlspeed"] > 0):
        pass
    elif t["state"] not in PAUSED and now - since >= HOURS * 3600:
        bad[h] = (t["name"], f"no progress {HOURS}h+")

replaced, untracked = {}, dict(bad)
for name in ARRS:
    try:
        q = arr(name, "/queue?pageSize=5000&includeSeries=true&includeMovie=true&includeArtist=true")
    except Exception as e:                                   # one app down shouldn't stop the rest
        print(f"{name}: {e}", file=sys.stderr)
        continue
    ids, widen = [], set()
    if name != "Lidarr":
        for h in {(i.get("downloadId") or "").upper() for i in q["records"]} - {""} - set(bad):
            try:
                why = is_fake(h)
            except Exception as e:                           # can't check: leave it alone
                print(f"fake check {h}: {e}", file=sys.stderr)
                continue
            if why:
                bad[h] = untracked[h] = (h, why)
    for item in q["records"]:
        h = (item.get("downloadId") or "").upper()
        if h in bad:
            ids.append(item["id"])
            # Failed / stuck items drop to the "Any" quality profile so the
            # re-search accepts whatever is actually seeded.
            if name == "Sonarr" and item.get("seriesId"):
                widen.add(("series", item["seriesId"]))
            elif name == "Radarr" and item.get("movieId"):
                widen.add(("movie", item["movieId"]))
            if h in untracked:
                untracked.pop(h)
                m = item.get("series") or item.get("movie") or item.get("artist") or {}
                t = m.get("title") or m.get("artistName") or item.get("title")
                replaced[t] = replaced.get(t, 0) + 1
    if widen and not DRY:
        anyp = [p["id"] for p in arr(name, "/qualityprofile") if p["name"] == "Any"]
        for kind, eid in widen:
            try:
                e = arr(name, f"/{kind}/{eid}")
                if anyp and e["qualityProfileId"] != anyp[0]:
                    e["qualityProfileId"] = anyp[0]
                    arr(name, f"/{kind}/{eid}", "PUT", e)
            except Exception as ex:
                print(f"{name} {kind} {eid}: {ex}", file=sys.stderr)
    if ids and not DRY:
        arr(name, "/queue/bulk?removeFromClient=true&blocklist=true&skipRedownload=false",
            "DELETE", {"ids": ids})

for h in bad:
    if h not in untracked:
        new_state.pop(h, None)
fresh = {h: v for h, v in untracked.items() if not new_state[h]["alerted"]}
for h in fresh:
    new_state[h]["alerted"] = True

if not DRY:
    tmp = STATE.with_suffix(".tmp")
    tmp.write_text(json.dumps(new_state))
    os.replace(tmp, STATE)

if not replaced and not fresh:
    sys.exit(0)

lines = []
if replaced:
    lines.append("[refresh] Replacing stuck/failed downloads with a different release: " + ", ".join(
        f"{t} ({c})" if c > 1 else t for t, c in sorted(replaced.items(), key=lambda x: -x[1])))
if fresh:
    lines.append(f"[warn] {len(fresh)} stuck but not from Sonarr/Radarr/Lidarr (left in qBit, needs a new magnet):")
    lines += [f"• {n[:70]} ({why})" for n, why in sorted(fresh.values())]
msg = "\n".join(lines)
if DRY:
    print(msg)
else:
    discord(msg, app="qbittorrent")
