#!/usr/bin/env python3
"""Detailed Discord alert for Sonarr/Radarr downloads that need manual interaction.

Sonarr's built-in "Manual Interaction Required" Discord message only names the
release. This reads the queue (importBlocked / importPending / failedPending with a
warning or error) and posts WHAT is wrong: which show/episodes, the release, the
reason Sonarr gave per file, and a plain-English hint on what to do.
AUTO-FIX first (a short Discord line instead of a full alert):
  broken/fake (no audio, sample, rar, no video, program in a zip, failed) -> remove+blocklist+search
  wrong episode (release numbering mismatch)           -> remove+blocklist+search missing
  already in library / not an upgrade                  -> drop from queue, keep seeding, search missing
  TBA title                                            -> quiet, resolves itself
Anything else gets the detailed alert. One message per download; re-alerts only if the reason changes.
Usage: arr-interaction-alert.py [--dry-run] [--no-fix]
"""
import hashlib, json, sys
from common import (STATE_DIR, ENV, api_key, http, discord, require_pool)
from fake_check import is_fake

require_pool()   # media disk missing: the queue would be full of bogus errors

DRY = "--dry-run" in sys.argv
STATE = STATE_DIR / "arr-interaction-alert.json"

APPS = {
    "Sonarr": ("http://localhost:8989/api/v3/", api_key("sonarr"),
               "queue?pageSize=1000&includeSeries=true&includeEpisode=true"),
    "Radarr": ("http://localhost:7878/api/v3/", api_key("radarr"),
               "queue?pageSize=1000&includeMovie=true"),
}

# substring in Sonarr/Radarr's message -> what it means / what to do
HINTS = [
    ("already imported", "These files were already imported earlier; the rest of the pack is missing or not wanted. Usually safe to remove from the queue (keep seeding)."),
    ("not imported or missing from the release", "The pack doesn't contain every episode Sonarr expected (or some were skipped)."),
    ("was unexpected considering", "Release name/folder doesn't match the episode Sonarr grabbed it for (numbering mismatch, e.g. absolute vs season numbering). Needs a manual import mapping it to the right episode."),
    ("not found in the grabbed release", "Sonarr grabbed this for one episode but the files look like a different one. Check the episode numbering on TheTVDB vs the release."),
    ("Unable to determine if file is a sample", "Can't tell if the file is a sample (no runtime info). Manual import fixes it."),
    ("Sample", "File looks like a sample clip, not the full episode."),
    ("Not an upgrade", "You already have an equal or better file, so this one isn't imported. Remove from queue."),
    ("No files found are eligible", "No video files Sonarr can use: archives (rar), junk (.exe/.lnk) or files set to 'do not download' in qBit."),
    ("No video files", "No video files in the download: archives, junk or skipped files. Check the torrent's files in qBit."),
    ("rar", "Release is packed in RAR archives; nothing extracts them. Replace the release."),
    ("Unknown Series", "Sonarr couldn't match the release to a series. Manual import needed."),
    ("Unknown Movie", "Radarr couldn't match the release to a movie. Manual import needed."),
    ("matched to series by ID", "Release was matched by ID only; Sonarr wants you to confirm the mapping in manual import."),
    ("Episode has a TBA title", "Episode title is still TBA on TheTVDB, so Sonarr waits before importing. Usually resolves itself within a day."),
    ("No audio tracks", "File has no audio (fake or broken release). Remove and blocklist so it grabs another."),
    ("Not enough free space", "The target disk is low on space."),
    ("Permission", "Permission problem writing to the library folder."),
    ("does not exist", "The download path doesn't exist from Sonarr/Radarr's view (path mapping or the torrent's files were moved/deleted)."),
    ("missing files", "qBit reports the torrent's files are missing."),
    ("Destination already exists", "A file with the same name is already in the library."),
]


def call(url, key=None, method="GET", data=None):
    return http(url, method, data, {"X-Api-Key": key} if key else None)


def ep_list(eps):
    by_season = {}
    for s, e in sorted(set(eps)):
        by_season.setdefault(s, []).append(e)
    parts = []
    for s, es in by_season.items():
        if len(es) > 4:
            parts.append(f"S{s:02d} ({len(es)} eps: E{es[0]:02d}-E{es[-1]:02d})")
        else:
            parts.append(", ".join(f"S{s:02d}E{e:02d}" for e in es))
    return "; ".join(parts)


def build(app, recs):
    r = recs[0]
    title = r.get("title", "?")
    if app == "Sonarr":
        what = (r.get("series") or {}).get("title", "Unknown series")
        eps = [(x["episode"]["seasonNumber"], x["episode"]["episodeNumber"]) for x in recs if x.get("episode")]
        if eps:
            what += " — " + ep_list(eps)
    else:
        m = r.get("movie") or {}
        what = f"{m.get('title', 'Unknown movie')} ({m.get('year', '?')})"
    state = r.get("trackedDownloadState")
    status = r.get("trackedDownloadStatus")

    # collect messages; collapse identical per-file messages
    lines, counts, raw = [], {}, []
    for sm in r.get("statusMessages") or []:
        msgs = sm.get("messages") or []
        raw.append(sm.get("title", ""))
        raw += msgs
        if not msgs:
            lines.append(f"• {sm.get('title')}")
            continue
        for m in msgs:
            # "Episode file already imported at <date>" -> same reason, count files
            k = m.split(" at ")[0] if "already imported" in m else m
            counts.setdefault(k, []).append(sm.get("title", ""))
    for k, files in counts.items():
        if len(files) == 1 and files[0] and files[0] != title:
            lines.append(f"• `{files[0][:80]}`: {k}")
        elif len(files) > 1:
            lines.append(f"• {k} ({len(files)} files)")
        else:
            lines.append(f"• {k}")
    if r.get("errorMessage"):
        lines.append(f"• {r['errorMessage']}")
        raw.append(r["errorMessage"])

    blob = " ".join(raw).lower()
    hints = []
    for needle, hint in HINTS:
        if needle.lower() in blob and hint not in hints:
            hints.append(hint)

    state_txt = {"importBlocked": "Import blocked", "importPending": "Waiting for manual import",
                 "failedPending": "Download failed"}.get(state, state)
    msg = (f"[warn] **{app}: {state_txt}** ({status})\n**{what}**\nRelease: `{title[:150]}`\n"
           f"Client: {r.get('downloadClient', '?')} · {r.get('protocol', '')}\n"
           f"**Why:**\n" + "\n".join(lines[:12]))
    if len(lines) > 12:
        msg += f"\n• …and {len(lines) - 12} more"
    if hints:
        msg += "\n**What it means:**\n" + "\n".join(f"→ {h}" for h in hints[:3])
    msg += f"\nFix: {app} → Activity → Queue → this item (Manual Import or Remove)."
    sig = hashlib.sha1(json.dumps(sorted(counts) + lines[:1], sort_keys=True).encode()).hexdigest()[:12]
    return msg, sig


# --- automatic fixes: only alert when a human is really needed -------------------
BAD_RELEASE = ("no audio tracks", "no video files", "no files found are eligible",
               ".rar", "rar archive", "unknown series", "unknown movie", "executable", "dangerous")
WRONG_EP = ("was unexpected considering", "not found in the grabbed release")


def label(app, rs):
    r = rs[0]
    if app == "Sonarr":
        eps = [(x["episode"]["seasonNumber"], x["episode"]["episodeNumber"]) for x in rs if x.get("episode")]
        return f"{(r.get('series') or {}).get('title', '?')} {ep_list(eps)}".strip()
    m = r.get("movie") or {}
    return f"{m.get('title', '?')} ({m.get('year', '?')})"


def search(app, base, key, rs, only_missing=True):
    if app == "Sonarr":
        ids = []
        for x in rs:
            e = x.get("episode")
            if not e:
                continue
            if only_missing:
                e = call(f"{base}episode/{e['id']}", key)
                if e.get("hasFile") or not e.get("monitored"):
                    continue
            ids.append(e["id"])
        if ids:
            call(base + "command", key, "POST", {"name": "EpisodeSearch", "episodeIds": ids})
        return len(ids)
    mid = rs[0].get("movieId")
    if mid:
        call(base + "command", key, "POST", {"name": "MoviesSearch", "movieIds": [mid]})
        return 1
    return 0


def remove(base, key, rs, from_client, blocklist):
    for x in rs:
        q = f"removeFromClient={str(from_client).lower()}&blocklist={str(blocklist).lower()}&skipRedownload=true"
        try:
            call(f"{base}queue/{x['id']}?{q}", key, "DELETE")
        except Exception:
            pass  # pack items share a download; later ones may already be gone


def all_on_disk(app, base, key, rs):
    if app == "Sonarr":
        eps = [x["episode"]["id"] for x in rs if x.get("episode")]
        return bool(eps) and all(call(f"{base}episode/{i}", key).get("hasFile") for i in eps)
    mid = rs[0].get("movieId")
    return bool(mid) and call(f"{base}movie/{mid}", key).get("hasFile")


def widen_to_any(app, base, key, rs):
    """Broken/fake releases fall back to the "Any" profile, like stuck downloads do."""
    kind, eid = ("series", rs[0].get("seriesId")) if app == "Sonarr" else ("movie", rs[0].get("movieId"))
    if not eid:
        return
    try:
        anyp = [p["id"] for p in call(base + "qualityprofile", key) if p["name"] == "Any"]
        e = call(f"{base}{kind}/{eid}", key)
        if anyp and e["qualityProfileId"] != anyp[0]:
            e["qualityProfileId"] = anyp[0]
            call(f"{base}{kind}/{eid}", key, "PUT", e)
    except Exception as ex:
        print(f"{app} {kind} {eid}: widen failed: {ex}", file=sys.stderr)


def autofix(app, base, key, rs):
    """Return a short Discord line if handled, None to fall back to the detailed alert."""
    r = rs[0]
    blob = " ".join([sm.get("title", "") + " " + " ".join(sm.get("messages") or [])
                     for sm in r.get("statusMessages") or []] + [r.get("errorMessage") or ""]).lower()
    name = label(app, rs)
    if "tba title" in blob:
        return ""  # resolves itself once TheTVDB has a title: stay quiet
    msgs = [m.strip().lower() for sm in r.get("statusMessages") or [] for m in sm.get("messages") or []]
    if r.get("trackedDownloadState") == "failedPending" or any(b in blob for b in BAD_RELEASE) \
            or "sample" in msgs or ("unsupported extension" in blob and is_fake(r.get("downloadId") or "")):
        if DRY:
            return f"[fix] {app}: {name}: broken/fake release -> quality Any + remove + blocklist + search again"
        widen_to_any(app, base, key, rs)
        remove(base, key, rs, True, True)
        search(app, base, key, rs, only_missing=False)
        return f"[fix] {app}: **{name}**: release was broken/fake, removed + blocklisted, quality set to Any, searching for another."
    if any(w in blob for w in WRONG_EP):
        # grabbed for one episode but it's really another (e.g. S19E05 grabbed as S20E05)
        if DRY:
            return f"[fix] {app}: {name}: wrong episode -> remove + blocklist + search again"
        remove(base, key, rs, True, True)
        search(app, base, key, rs)
        return f"[fix] {app}: **{name}**: download was the wrong episode (`{r.get('title', '')[:90]}`), removed + blocklisted, searching for the right one."
    if "not an upgrade" in blob or "already imported" in blob or all_on_disk(app, base, key, rs):
        if DRY:
            return f"[fix] {app}: {name}: already in library -> drop from queue (keep seeding), search missing"
        remove(base, key, rs, False, False)
        n = search(app, base, key, rs)
        extra = f", searching for {n} missing episode(s)" if n else ""
        return f"[fix] {app}: **{name}**: already in your library, cleared from queue (still seeding){extra}."
    return None


def main():
    try:
        seen = json.load(open(STATE))
    except Exception:
        seen = {}
    live = {}
    for app, (base, key, q) in APPS.items():
        try:
            recs = call(base + q, key)["records"]
        except Exception as e:
            print(f"{app}: {e}")
            continue
        groups = {}
        for r in recs:
            if r.get("trackedDownloadState") in ("importBlocked", "importPending", "failedPending") \
                    and r.get("trackedDownloadStatus") in ("warning", "error"):
                groups.setdefault(r.get("downloadId") or r.get("title"), []).append(r)
        for did, rs in groups.items():
            k = f"{app}:{did}"
            if "--no-fix" not in sys.argv:
                try:
                    fixed = autofix(app, base, key, rs)
                except Exception as e:
                    fixed = None
                    print(f"autofix {k}: {e}")
                if fixed == "":
                    continue  # nothing to do yet, stay quiet
                if fixed:
                    if DRY:
                        print("WOULD FIX:", fixed, "\n---")
                    else:
                        discord(fixed, app=app.lower())
                    continue
            msg, sig = build(app, rs)
            live[k] = sig
            if seen.get(k) == sig:
                continue
            if DRY:
                print(msg, "\n---")
            else:
                discord(msg, app=app.lower())
    if not DRY:
        STATE.write_text(json.dumps(live))  # drop resolved items so a recurrence alerts again


if __name__ == "__main__":
    main()
