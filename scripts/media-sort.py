#!/usr/bin/env python3
"""Sort Sonarr shows into the Jellyfin libraries Anime / Cartoons / TV.

anime    = Sonarr series type "anime", genre "Anime", or Japanese + Animation
cartoons = genre "Animation"
Only shows sitting in /data/TV are moved (never moved back out, so a
show you place by hand stays where you put it).

The move is done per mergerfs branch (/mnt/diskN/TV/X -> /mnt/diskN/<Lib>/X):
a plain rename on the same disk, instant, and hardlinks to seeding torrents
survive (a move through the pool could copy). Sonarr is then pointed at the
new path without moving files.
Shows with a download being imported right now are skipped until next run.
Usage: media-sort.py [--dry-run]
"""
import os, sys
from common import CONTAINER_ROOT, arr, discord, pool_branches, require_pool

require_pool()

DRY = "--dry-run" in sys.argv
BRANCHES = pool_branches()   # e.g. ["/mnt/disk1", "/mnt/disk2", ...] from /etc/fstab


def call(path, method="GET", data=None):
    return arr("Sonarr", path, method, data)


def classify(s):
    g = s.get("genres", [])
    lang = (s.get("originalLanguage") or {}).get("name")
    if s["seriesType"] == "anime" or "Anime" in g or (lang == "Japanese" and "Animation" in g):
        return "Anime"
    if "Animation" in g:
        return "Cartoons"
    return "TV"


def merge_rename(src, dst):
    """rename src to dst on one filesystem; merge if dst already exists."""
    if not os.path.exists(dst):
        os.rename(src, dst)
        return
    for name in os.listdir(src):
        s, d = os.path.join(src, name), os.path.join(dst, name)
        if os.path.isdir(s) and not os.path.islink(s):
            merge_rename(s, d)
        elif not os.path.exists(d):
            os.rename(s, d)
        else:
            print("  conflict, left in place:", s)
    if not os.listdir(src):
        os.rmdir(src)


# make sure the library folders exist on every disk and in Sonarr
for b in BRANCHES:
    for lib in ("Anime", "Cartoons"):
        os.makedirs(f"{b}/{lib}", exist_ok=True)
roots = {r["path"].rstrip("/") for r in call("rootfolder")}
for lib in ("Anime", "Cartoons"):
    if f"{CONTAINER_ROOT}/{lib}" not in roots and not DRY:
        call("rootfolder", "POST", {"path": f"{CONTAINER_ROOT}/{lib}"})

busy = {q.get("seriesId") for q in call("queue?pageSize=1000")["records"]
        if q.get("trackedDownloadState") in ("importPending", "importing")}

moved = []
for s in call("series"):
    target = classify(s)
    parent, folder = os.path.split(s["path"].rstrip("/"))
    if target == "TV" or parent != f"{CONTAINER_ROOT}/TV":
        continue
    if s["id"] in busy:
        print("busy importing, skip:", s["title"])
        continue
    print(("would move" if DRY else "move"), s["title"], "->", target)
    if DRY:
        continue
    for b in BRANCHES:
        src = f"{b}/TV/{folder}"
        if os.path.isdir(src):
            merge_rename(src, f"{b}/{target}/{folder}")
    s["path"] = f"{CONTAINER_ROOT}/{target}/{folder}"
    s["rootFolderPath"] = f"{CONTAINER_ROOT}/{target}"
    call(f"series/{s['id']}?moveFiles=false", "PUT", s)
    call("command", "POST", {"name": "RescanSeries", "seriesId": s["id"]})
    moved.append(f"{s['title']} → {target}")

if moved and not DRY:
    discord("[folder] Sorted into Jellyfin libraries: " + ", ".join(moved), app="jellyfin")
