"""Spotify Downloader: paste a Spotify link, spotDL downloads it into the music library."""
import json
import os
import re
import shutil
import subprocess
import threading
import time
import uuid
from collections import deque
from pathlib import Path

import requests
from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel

MUSIC = Path(os.environ.get("MUSIC_DIR", "/music"))
DATA = Path(os.environ.get("DATA_DIR", "/data"))
PLAYLISTS = MUSIC / "Playlists"
# Same layout Lidarr uses: Artist/Album (Year)/Artist - Album - 01 - Title.mp3
TEMPLATE = "{album-artist}/{album} ({year})/{album-artist} - {album} - {track-number} - {title}.{output-ext}"
FMT = os.environ.get("AUDIO_FORMAT", "mp3")
AUDIO_EXT = (".mp3", ".flac", ".m4a", ".opus", ".ogg", ".wav", ".aac")
JF_URL = os.environ.get("JELLYFIN_URL", "")
JF_KEY = os.environ.get("JELLYFIN_API_KEY", "")
LIDARR_URL = os.environ.get("LIDARR_URL", "").rstrip("/")
LIDARR_KEY = os.environ.get("LIDARR_API_KEY", "")
SP_ID = os.environ.get("SPOTIFY_CLIENT_ID", "").strip()
SP_SECRET = os.environ.get("SPOTIFY_CLIENT_SECRET", "").strip()
MIN_FREE = 1 << 30  # refuse to start below 1 GiB free on the music drive
SILENCE = 90        # seconds of no output before checking whether Spotify is blocking us

LISTS = DATA / "lists"
ERRS = DATA / "errors"
JOBS_FILE = DATA / "jobs.json"
for d in (LISTS, ERRS, PLAYLISTS):
    d.mkdir(parents=True, exist_ok=True)

URL_RE = re.compile(r"^https://open\.spotify\.com/(?:intl-[a-z-]+/)?(?:embed/)?(\w+)/([A-Za-z0-9]{22})\b")
URI_RE = re.compile(r"^spotify:(\w+):([A-Za-z0-9]{22})$")
KINDS = {"playlist", "album", "track", "artist"}
ERROR_LINE = re.compile(r"^([A-Z]\w*(?:Error|Exception)):\s*(.*)$")

lock = threading.Lock()
queue: deque = deque()
wake = threading.Event()
jobs: dict = {}
procs: dict = {}  # job id -> running spotdl process


# ---------------------------------------------------------------- persistence
def load():
    """Load saved jobs. Jobs cut off by a restart or power cut are queued again
    automatically, oldest first; songs already on disk are skipped."""
    if not JOBS_FILE.exists():
        return
    try:
        saved = json.loads(JOBS_FILE.read_text())
    except Exception:
        return
    for j in sorted(saved, key=lambda j: j["created"]):
        j["log"] = deque(j.get("log", []), maxlen=400)
        if j["status"] in ("queued", "running"):
            j["status"] = "queued"
            j["stop"] = None
            j["log"].append("The server restarted while this was in progress; resuming automatically.")
            queue.append(j["id"])
        jobs[j["id"]] = j
    if queue:
        wake.set()


def save():
    out = [{**j, "log": list(j["log"])[-80:]} for j in jobs.values()]
    tmp = JOBS_FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(out[-200:]))
    tmp.replace(JOBS_FILE)


def public(j, full=False):
    d = {k: v for k, v in j.items() if k not in ("log", "tracks")}
    d["log"] = list(j["log"]) if full else []
    if full:        # only for the open download: a long playlist is a lot to send every 2 seconds
        d["tracks"] = [dict(t) for t in j.get("tracks", [])]
    return d


def track_state(job, line):
    """Follow one song through spotDL's output: "Artist - Title: Converting",
    'Downloaded "Artist - Title": https://…', "Skipping Artist - Title (file already exists)"."""
    m = re.match(r'Downloaded "(.+)": ', line)
    state = "new"
    if not m:
        m, state = re.match(r"Skipping (.+) \(file already exists\)", line), "had"
    if not m:
        m, state = re.match(r"(.+): (?:Searching|Getting|Downloading|Converting|Embedding)", line), "now"
    if not m:
        return
    for t in job.get("tracks", []):
        if f"{t['artist']} - {t['name']}" == m.group(1) and t["state"] in ("wait", "now"):
            t["state"] = state
            return


# ---------------------------------------------------------- plain-English errors
def explain(exc: str, msg: str) -> str:
    """Turn a spotDL / yt-dlp error into a short, accurate sentence."""
    m, e = msg.lower(), exc.lower()
    if "no results found" in m or "could not find a match" in m:
        return "Not found on YouTube Music, so there was nothing to download."
    if "not a bot" in m or "sign in to confirm you" in m and "age" not in m:
        return "YouTube is blocking this server as a suspected bot. Try again in a few hours."
    if "age" in m and ("sign in" in m or "restricted" in m or "inappropriate" in m):
        return "Age-restricted on YouTube; it can't be downloaded without a YouTube login."
    if "unavailable" in m or "not available" in m and "format" not in m or "private video" in m or "been removed" in m:
        return "The matching YouTube video is unavailable (removed, private or blocked in this country)."
    if "requested format is not available" in m or "403" in m or "nsig" in m or "signature" in m:
        return "YouTube refused the download. The downloader probably needs an update (rebuild the container)."
    if "no space left" in m:
        return "The music drive is full."
    if "permission denied" in m or "read-only file system" in m:
        return "No permission to write to the Music folder."
    if "ffmpeg" in e or "ffmpeg" in m:
        return f"Converting the audio failed (ffmpeg): {msg[:160]}"
    if "429" in m or "rate limit" in m or "too many requests" in m:
        return "Rate-limited (too many requests). Try again later."
    if any(w in m for w in ("timed out", "timeout", "connection", "name resolution", "network is unreachable", "temporary failure")):
        return "Network problem while downloading. The internet may have dropped."
    if "missing required fields" in m:
        return "Spotify returned incomplete details for this song, so it was skipped."
    msg = re.sub(r"^ERROR:\s*(\[[^\]]+\]\s*[\w-]+:\s*)?", "", msg)
    return f"{exc}: {msg[:200]}" if exc else msg[:200]


class _Quiet:
    def debug(self, msg): pass
    def info(self, msg): pass
    def warning(self, msg): pass
    def error(self, msg): pass


def youtube_reason(url: str) -> str:
    """spotDL hides yt-dlp's message ("YT-DLP download error"). Ask yt-dlp directly why it fails."""
    import yt_dlp
    try:
        with yt_dlp.YoutubeDL({"quiet": True, "no_warnings": True, "skip_download": True,
                               "socket_timeout": 20, "logger": _Quiet()}) as ydl:
            ydl.extract_info(url, download=False)
    except Exception as e:
        msg = re.sub(r"\x1b\[[0-9;]*m", "", str(e))
        return explain("", msg)
    return ("The YouTube video looks fine now, so the download probably hit a temporary problem. "
            "Press Sync to try again.")


# ------------------------------------------------------------- spotify checks
def spotify_check(kind: str, sid: str):
    """Ask Spotify directly whether the link can be read with the key in use.
    Returns an error sentence, or None when everything is fine."""
    if SP_ID and SP_SECRET:
        cid, sec, own = SP_ID, SP_SECRET, True
    else:
        from spotdl.utils.config import DEFAULT_CONFIG
        cid, sec, own = DEFAULT_CONFIG["client_id"], DEFAULT_CONFIG["client_secret"], False
    keyname = "your Spotify key (in .env)" if own else "spotDL's shared built-in Spotify key"
    try:
        r = requests.post("https://accounts.spotify.com/api/token", timeout=15,
                          data={"grant_type": "client_credentials"}, auth=(cid, sec))
    except requests.Timeout:
        return "Spotify didn't answer within 15 seconds. The internet may be slow or down."
    except requests.ConnectionError:
        return "Can't reach Spotify. The internet may be down."
    if r.status_code != 200:
        desc = ""
        try:
            body = r.json()
            desc = body.get("error_description") or body.get("error") or ""
        except Exception:
            pass
        if r.status_code in (400, 401) and "client" in desc.lower():
            return ("Spotify rejected the Client ID / Client Secret in .env. Check both were copied "
                    "correctly with no extra spaces, and that the app still exists on developer.spotify.com." if own else
                    "Spotify no longer accepts spotDL's built-in key. Add your own key to .env.")
        if r.status_code == 429:
            return rate_msg(r, keyname, own)
        return f"Spotify login failed (HTTP {r.status_code}{': ' + desc if desc else ''})."
    token = r.json()["access_token"]
    path = {"playlist": "playlists", "album": "albums", "track": "tracks", "artist": "artists"}[kind]
    params = {"fields": "name"} if kind == "playlist" else {}
    try:
        r = requests.get(f"https://api.spotify.com/v1/{path}/{sid}", params=params, timeout=15,
                         headers={"Authorization": "Bearer " + token})
    except requests.Timeout:
        return "Spotify didn't answer within 15 seconds. The internet may be slow or down."
    except requests.ConnectionError:
        return "Can't reach Spotify. The internet may be down."
    if r.status_code == 200:
        return None
    if r.status_code == 429:
        return rate_msg(r, keyname, own)
    if r.status_code == 404:
        if kind == "playlist":
            made_by_spotify = sid.startswith("37i9dQZF")
            msg = "Spotify says this playlist doesn't exist or isn't public. If it's private, make it public in Spotify (… > Make public) and try again."
            if made_by_spotify:
                msg = ("This is a playlist made by Spotify (like Daily Mix, Discover Weekly or Radio), and Spotify "
                       f"won't let {keyname} read it. Copy its songs into your own playlist and paste that link instead.")
            return msg
        return f"Spotify says this {kind} doesn't exist. Check the link."
    if r.status_code == 400:
        return f"Spotify says the link isn't a valid {kind} link."
    if r.status_code in (401, 403):
        try:
            detail = r.json().get("error", {}).get("message", "")
        except Exception:
            detail = ""
        return f"Spotify refused access to this {kind} (HTTP {r.status_code}{': ' + detail if detail else ''})."
    if r.status_code >= 500:
        return f"Spotify is having problems right now (HTTP {r.status_code}). Try again later."
    return f"Unexpected answer from Spotify (HTTP {r.status_code})."


def rate_msg(r, keyname, own):
    secs = int(r.headers.get("retry-after") or 0)
    if secs >= 3600:
        wait = f"about {round(secs / 3600)} hour{'s' if round(secs / 3600) != 1 else ''}"
    elif secs >= 60:
        wait = f"about {secs // 60} minute{'s' if secs // 60 != 1 else ''}"
    else:
        wait = f"{secs or 'a few'} seconds"
    tip = "" if own else " Add your own free key from developer.spotify.com to .env to avoid this."
    return f"Spotify is rate-limiting {keyname} for {wait}.{tip}"


# ------------------------------------------------------------ running spotdl
def spotdl_base():
    cmd = ["spotdl"]
    if SP_ID and SP_SECRET:
        cmd += ["--client-id", SP_ID, "--client-secret", SP_SECRET]
    return cmd


def run(job, args, phase):
    proc = subprocess.Popen(args, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                            text=True, bufsize=1, cwd=str(MUSIC),
                            env={**os.environ, "PYTHONUNBUFFERED": "1", "TERM": "dumb",
                                 "PYTHONIOENCODING": "utf-8"})
    last = [time.time()]
    with lock:
        procs[job["id"]] = proc

    def watchdog():
        while proc.poll() is None:
            time.sleep(10)
            if proc.poll() is None and time.time() - last[0] > SILENCE:
                msg = spotify_check(job["kind"], job["key"])
                if msg and proc.poll() is None:
                    with lock:
                        job["error"] = msg
                        job["stop"] = "error"
                    proc.terminate()
                    return
                last[0] = time.time()
    threading.Thread(target=watchdog, daemon=True).start()

    errors = []
    for raw in proc.stdout:
        last[0] = time.time()
        line = re.sub(r"\x1b\[[0-9;]*[A-Za-z]", "", raw).rstrip()
        if not line.strip():
            continue
        with lock:
            job["log"].append(line)
            low = line.lower()
            m = ERROR_LINE.match(line.strip())
            if m:
                errors.append((m.group(1), m.group(2)))
            if phase == "download":
                track_state(job, line.strip())
                if low.startswith("downloaded"):
                    job["done"] += 1
                elif low.startswith("skipping") and "already exists" in low:
                    job["skipped"] += 1
                elif m:
                    job["failed"] += 1
    rc = proc.wait()
    with lock:
        procs.pop(job["id"], None)
    return rc, errors


def finish(job, status, error=None):
    with lock:
        job.update(status=status, finished=time.time())
        for t in job.get("tracks", []):
            if t["state"] == "now":         # cut off halfway
                t["state"] = "wait"
        if error:
            job["error"] = error
            job["log"].append(("Stopped: " if status == "error" else "") + error)


def stopped(job):
    """Close the job if it was cancelled or the watchdog stopped it."""
    with lock:
        why = job.get("stop")
    if why == "cancel":
        finish(job, "cancelled", "Cancelled. Songs that finished are kept; press Sync to carry on.")
        return True
    if why == "error":
        finish(job, "error", job.get("error"))
        return True
    return False


def safe_name(s):
    s = re.sub(r'[\\/:*?"<>|]', "_", s).strip(". ")
    return s or "Playlist"


def expected_path(d):
    from spotdl.types.song import Song
    from spotdl.utils.formatter import create_file_name
    p = Path(create_file_name(Song.from_dict(d), TEMPLATE, FMT))
    return p if p.is_absolute() else MUSIC / p


def write_m3u(job, songs, present):
    lines = ["#EXTM3U"]
    for d in sorted(songs, key=lambda s: s.get("list_position") or 0):
        p = present.get(d["url"])
        if p:
            lines.append(f"#EXTINF:{int(d.get('duration') or 0)},{d.get('artist', '')} - {d.get('name', '')}")
            lines.append(os.path.relpath(p, PLAYLISTS))
    m3u = PLAYLISTS / f"{safe_name(job['name'])}.m3u8"
    m3u.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return m3u.name, (len(lines) - 1) // 2


# ------------------------------------------------------------ duplicate check
_tag_cache: dict = {}  # path -> (mtime, (artist text, title key))


def norm(s):
    """Loose key for comparing titles/artists: no accents, case, punctuation,
    or "(feat. X)" / "- Remastered 2011" style suffixes."""
    import unicodedata
    s = unicodedata.normalize("NFKD", s or "").encode("ascii", "ignore").decode().lower()
    s = re.sub(r"[\(\[][^\)\]]*\b(feat|ft|with|remaster(ed)?|explicit)\b[^\)\]]*[\)\]]", " ", s)
    s = re.sub(r"\s-\s.*\bremaster(ed)?\b.*$", " ", s)
    s = re.sub(r"\b(feat|ft)\.?\s.*$", " ", s)
    s = s.replace("&", "and")
    return re.sub(r"[^a-z0-9]+", "", s)


def library_index():
    """Every song already in the music library, keyed by normalised title."""
    import mutagen
    index: dict = {}
    seen = set()
    for root, dirs, files in os.walk(MUSIC):
        dirs[:] = [d for d in dirs if d != "Playlists" and not d.startswith(".")]
        for f in files:
            if not f.lower().endswith(AUDIO_EXT):
                continue
            p = os.path.join(root, f)
            seen.add(p)
            try:
                mt = os.path.getmtime(p)
            except OSError:
                continue
            hit = _tag_cache.get(p)
            if not hit or hit[0] != mt:
                try:
                    t = mutagen.File(p, easy=True) or {}
                    artists = " ".join((t.get("artist") or []) + (t.get("albumartist") or []))
                    title = (t.get("title") or [""])[0]
                except Exception:
                    artists, title = "", ""
                if not title:  # untagged: fall back to the file name
                    title = re.sub(r"^[\d\s.\-_]+", "", Path(f).stem.split(" - ")[-1])
                hit = _tag_cache[p] = (mt, (norm(artists), norm(title)))
            a, t = hit[1]
            if t:
                index.setdefault(t, []).append((a, Path(p)))
    for p in list(_tag_cache):
        if p not in seen:
            del _tag_cache[p]
    return index


def already_have(songs):
    """Songs whose own download is missing but the library already has a copy
    (from Lidarr, a torrent, or an earlier download under another name).
    Returns {song url: path of the copy we already have}."""
    index = library_index()
    found = {}
    for d in songs:
        try:
            if expected_path(d).exists():
                continue  # spotDL will see it and skip it by itself
        except Exception:
            pass
        names = [norm(a) for a in (d.get("artists") or [d.get("artist")]) + [d.get("album_artist")] if a]
        for artist_text, p in index.get(norm(d.get("name")), []):
            if any(n and n in artist_text for n in names):
                found[d["url"]] = p
                break
    return found


def lidarr_rescan():
    """Ask Lidarr to rescan so it starts tracking the new songs. Returns None or a warning."""
    if not (LIDARR_URL and LIDARR_KEY):
        return None
    try:
        r = requests.post(f"{LIDARR_URL}/api/v1/command", json={"name": "RescanFolders"},
                          headers={"X-Api-Key": LIDARR_KEY}, timeout=15)
    except requests.RequestException:
        return "Couldn't reach Lidarr to rescan; it will pick the songs up at its next scheduled scan."
    if r.status_code >= 300:
        return f"Lidarr answered HTTP {r.status_code} to the rescan request."
    return None


def jellyfin_scan():
    """Returns None on success, or a sentence explaining the failure."""
    if not (JF_URL and JF_KEY):
        return None
    try:
        r = requests.post(f"{JF_URL}/Library/Refresh", timeout=15,
                          headers={"Authorization": f'MediaBrowser Token="{JF_KEY}"'})
    except requests.RequestException:
        return "Couldn't reach Jellyfin to start a library scan; new songs show up at its next scheduled scan."
    if r.status_code in (401, 403):
        return "Jellyfin rejected the API key, so no library scan was started; new songs show up at its next scheduled scan."
    if r.status_code >= 300:
        return f"Jellyfin answered HTTP {r.status_code} to the library scan request."
    return None


def process(job):
    with lock:
        job.update(status="running", started=time.time(), done=0, skipped=0, failed=0,
                   failures=[], warnings=[], error=None, stop=None, tracks=[])
        job["log"].append("Checking the link with Spotify…")

    free = shutil.disk_usage(MUSIC).free
    if free < MIN_FREE:
        return finish(job, "error", f"Only {free // (1 << 20)} MB free on the music drive. Free up space first.")
    msg = spotify_check(job["kind"], job["key"])
    if msg:
        return finish(job, "error", msg)

    # 1. track list
    with lock:
        job["log"].append("Fetching the track list…")
    listfile = LISTS / f"{job['key']}.spotdl"
    tmpfile = LISTS / f"{job['key']}.new.spotdl"
    tmpfile.unlink(missing_ok=True)
    rc, errs = run(job, spotdl_base() + ["save", job["url"], "--save-file", str(tmpfile)], "save")
    if stopped(job):
        return
    if rc != 0 or not tmpfile.exists():
        why = explain(*errs[-1]) if errs else f"spotDL stopped with exit code {rc} (see the log)."
        return finish(job, "error", "Couldn't get the track list from Spotify. " + why)
    tmpfile.replace(listfile)
    songs = json.loads(listfile.read_text())
    if not songs:
        return finish(job, "error", f"Spotify returned no songs for this {job['kind']}. Is it empty?")
    with lock:
        job["total"] = len(songs)
        first = songs[0]
        job["name"] = first.get("list_name") or (
            first.get("album_name") if job["kind"] == "album" else first.get("name")) or job["name"]
        job["cover"] = first.get("cover_url")
        job["tracks"] = [{"name": d.get("name") or "?", "artist": d.get("artist") or "?",
                          "sec": int(d.get("duration") or 0), "state": "wait"} for d in songs]
        job["log"].append(f"{len(songs)} songs in \"{job['name']}\". Downloading…")

    # 2. skip songs the library already has (under any name / format)
    try:
        have = already_have(songs)
    except Exception as e:
        have = {}
        with lock:
            job["log"].append(f"Couldn't check the library for duplicates ({e}); downloading everything.")
    if have:
        with lock:
            job["skipped"] = len(have)
            for d, t in zip(songs, job["tracks"]):
                if d["url"] in have:
                    t["state"] = "had"
            job["log"].append(f"{len(have)} song{'s are' if len(have) != 1 else ' is'} already in your "
                              "library, so they won't be downloaded again.")
    todo = [d for d in songs if d["url"] not in have]

    # 3. download
    errfile = ERRS / f"{job['id']}.txt"
    errfile.unlink(missing_ok=True)
    rc, errs = 0, []
    if todo:
        dlfile = listfile
        if have:
            dlfile = LISTS / f"{job['key']}.todo.spotdl"
            dlfile.write_text(json.dumps(todo))
        rc, errs = run(job, spotdl_base() + [
            "download", str(dlfile), "--output", TEMPLATE, "--format", FMT,
            "--bitrate", "auto", "--overwrite", "skip", "--threads", "4",
            "--simple-tui", "--save-errors", str(errfile)], "download")
        if stopped(job):
            return

    # 4. results, checked against what is actually on disk
    reasons = {}
    if errfile.exists():
        for line in errfile.read_text(encoding="utf-8", errors="replace").splitlines():
            if " - " in line and line.startswith("http"):
                url, rest = line.split(" - ", 1)
                m = ERROR_LINE.match(rest)
                reason = explain(*m.groups()) if m else explain("", rest)
                yt = re.search(r"YT-DLP download error - (\S+)", rest)
                if yt and len(reasons) < 25:
                    with lock:
                        job["log"].append(f"Asking YouTube why {yt.group(1)} failed…")
                    reason = youtube_reason(yt.group(1))
                reasons[url.strip()] = reason
    present, failures = {}, []
    for d, t in zip(songs, job["tracks"]):
        try:
            p = have.get(d["url"]) or expected_path(d)
        except Exception:
            p = None
        if p and p.exists():
            present[d["url"]] = p
            with lock:
                t["state"] = "new" if t["state"] == "new" else "had"
        else:
            with lock:
                t["state"] = "failed"
            failures.append({"song": f"{d.get('artist', '?')} - {d.get('name', '?')}",
                             "reason": reasons.get(d["url"]) or (
                                 explain(*errs[-1]) if rc != 0 and errs else
                                 "Not downloaded, and spotDL gave no reason (see the log).")})
    with lock:
        job["failures"] = failures
        job["failed"] = len(failures)
        job["have"] = len(present)
        job["skipped"] = max(0, len(present) - job["done"])

    warnings = []
    if job["kind"] == "playlist" and present:
        try:
            name, n = write_m3u(job, songs, present)
            with lock:
                job["log"].append(f"Playlist file written: Playlists/{name} ({n} song{'s' if n != 1 else ''})")
        except Exception as e:
            warnings.append(f"Songs downloaded, but writing the Jellyfin playlist file failed: {e}")
    if job["done"] and LIDARR_URL and LIDARR_KEY:
        w = lidarr_rescan()
        if w:
            warnings.append(w)
        else:
            with lock:
                job["log"].append("Asked Lidarr to rescan so it tracks the new songs.")
    if job["done"] and JF_URL and JF_KEY:
        w = jellyfin_scan()
        if w:
            warnings.append(w)
        else:
            with lock:
                job["log"].append("Asked Jellyfin to rescan the library.")
    with lock:
        job["warnings"] = warnings
        job["log"].extend(warnings)

    if not failures:
        return finish(job, "done")
    if not present:
        common = failures[0]["reason"] if len({f["reason"] for f in failures}) == 1 else None
        return finish(job, "error", "No songs could be downloaded. " + (common or "See the list of reasons below."))
    finish(job, "partial", f"{len(failures)} of {len(songs)} songs couldn't be downloaded. Reasons are listed below.")


def worker():
    while True:
        wake.wait()
        while True:
            with lock:
                if not queue:
                    wake.clear()
                    break
                job = jobs[queue.popleft()]
            try:
                process(job)
            except Exception as e:
                finish(job, "error", f"Internal error in the downloader: {e.__class__.__name__}: {e}")
            with lock:
                save()


load()
threading.Thread(target=worker, daemon=True).start()
app = FastAPI()


# ----------------------------------------------------------------------- API
class NewJob(BaseModel):
    url: str


def parse_link(raw: str):
    url = raw.strip()
    if not url:
        raise HTTPException(400, "Paste a Spotify link first.")
    if re.match(r"^https?://(spotify\.link|spotify\.app\.link)/", url):
        try:
            url = requests.get(url, timeout=10, allow_redirects=True).url
        except requests.RequestException:
            raise HTTPException(400, "Couldn't open that spotify.link short link. Copy the full open.spotify.com link instead.")
    m = URI_RE.match(url) or URL_RE.match(url.split("?")[0])
    if not m:
        if re.search(r"youtube\.com|youtu\.be", url):
            raise HTTPException(400, "That's a YouTube link. Paste a Spotify link (open.spotify.com/…).")
        if "spotify.com" in url:
            raise HTTPException(400, "That Spotify link isn't a playlist, album, track or artist link.")
        raise HTTPException(400, "That isn't a Spotify link. It should look like https://open.spotify.com/playlist/…")
    kind, sid = m.group(1), m.group(2)
    if kind in ("show", "episode"):
        raise HTTPException(400, "Podcasts aren't supported, only music (playlists, albums, tracks, artists).")
    if kind not in KINDS:
        raise HTTPException(400, f"Spotify {kind} links aren't supported. Use a playlist, album, track or artist link.")
    return kind, sid, f"https://open.spotify.com/{kind}/{sid}"


@app.post("/api/jobs")
def create(body: NewJob):
    kind, key, url = parse_link(body.url)
    with lock:
        if any(j["key"] == key and j["status"] in ("queued", "running") for j in jobs.values()):
            raise HTTPException(409, "That link is already queued or downloading.")
        prev = next((j for j in sorted(jobs.values(), key=lambda j: -j["created"]) if j["key"] == key), None)
        job = {"id": uuid.uuid4().hex[:10], "key": key, "url": url, "kind": kind,
               "name": prev["name"] if prev else f"{kind.title()} {key[:8]}…",
               "cover": prev.get("cover") if prev else None,
               "status": "queued", "created": time.time(), "total": 0, "done": 0,
               "skipped": 0, "failed": 0, "failures": [], "warnings": [], "error": None, "tracks": [],
               "log": deque(maxlen=400)}
        jobs[job["id"]] = job
        queue.append(job["id"])
        save()
    wake.set()
    return public(job)


@app.get("/api/jobs")
def list_jobs():
    with lock:
        return [public(j) for j in sorted(jobs.values(), key=lambda j: -j["created"])][:100]


@app.get("/api/jobs/{jid}")
def get_job(jid: str):
    with lock:
        if jid not in jobs:
            raise HTTPException(404, "That download is no longer in the list.")
        return public(jobs[jid], full=True)


@app.post("/api/jobs/{jid}/cancel")
def cancel_job(jid: str):
    with lock:
        j = jobs.get(jid)
        if not j:
            raise HTTPException(404, "That download is no longer in the list.")
        if j["status"] == "queued":
            if jid in queue:
                queue.remove(jid)
            j.update(status="cancelled", finished=time.time(), error="Cancelled before it started.")
            save()
        elif j["status"] == "running":
            j["stop"] = "cancel"
            p = procs.get(jid)
            if p:
                p.terminate()
        else:
            raise HTTPException(409, "That download has already finished.")
    return {"ok": True}


@app.delete("/api/jobs/{jid}")
def delete_job(jid: str):
    with lock:
        j = jobs.get(jid)
        if not j:
            raise HTTPException(404, "That download is no longer in the list.")
        if j["status"] in ("running", "queued"):
            raise HTTPException(409, "Cancel it first; it's still queued or running.")
        del jobs[jid]
        save()
    return {"ok": True}


@app.get("/api/stats")
def stats():
    with lock:
        vals = list(jobs.values())
        # what the dashboard card shows: the running download, or else the next in line
        j = next((j for s in ("running", "queued") for j in vals if j["status"] == s), None)
        return {
            "now": j and {"name": j["name"], "cover": j.get("cover"), "status": j["status"], "total": j["total"],
                          "done": j["done"] + j["skipped"] + j["failed"]},
            "active": sum(j["status"] in ("queued", "running") for j in vals),
            "tracks": sum(j["done"] for j in vals),
            "playlists": len(list(PLAYLISTS.glob("*.m3u8"))),
        }


@app.get("/api/health")
def health():
    return {"ok": True}


@app.get("/favicon.svg")
@app.get("/favicon.ico")
def favicon():
    return FileResponse(Path(__file__).parent / "static" / "favicon.svg", media_type="image/svg+xml")


@app.get("/")
def index():
    return FileResponse(Path(__file__).parent / "static" / "index.html")
