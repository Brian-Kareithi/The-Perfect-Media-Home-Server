"""Spot fake releases: a program posing as a video, bare or inside a zip.

is_fake(hash) -> short reason, or None when it looks fine or can't be checked.
Used by stuck-torrent-replacer.py and arr-interaction-alert.py. Never runs or
extracts anything; for zips it only reads the file list and first two bytes.
"""
import os, zipfile
from common import CONTAINER_ROOT, MEDIA_POOL, QBIT, http

PROGRAMS = (".exe", ".scr", ".msi", ".com", ".pif", ".bat", ".cmd", ".vbs", ".ps1", ".lnk")


def _get(path):
    return http(QBIT + path, timeout=30)


def zip_has_program(path):
    try:
        with zipfile.ZipFile(path) as z:
            for i in z.infolist():
                if i.is_dir():
                    continue
                if i.filename.lower().endswith(PROGRAMS):
                    return True
                if not i.flag_bits & 1:              # not encrypted: look for a Windows program header
                    with z.open(i) as f:
                        if f.read(2) == b"MZ":
                            return True
    except (OSError, zipfile.BadZipFile, NotImplementedError, RuntimeError):
        pass                                         # unreadable: not proof of a fake
    return False


def is_fake(h):
    h = h.lower()
    info = _get(f"/api/v2/torrents/info?hashes={h}")
    files = _get(f"/api/v2/torrents/files?hash={h}") if info else []
    if not files:
        return None                                  # gone, or still fetching metadata
    big = max(files, key=lambda f: f["size"])        # small junk beside a real video is not a fake
    name = big["name"].lower()
    if name.endswith(PROGRAMS):
        return "program instead of a video"
    if name.endswith(".zip") and big["progress"] >= 1:
        p = os.path.join(info[0]["save_path"], big["name"])
        # qBittorrent sees the pool as /data; this script runs on the host
        if p.startswith(CONTAINER_ROOT + "/") and zip_has_program(MEDIA_POOL + p[len(CONTAINER_ROOT):]):
            return "program hidden in a zip"
    return None
