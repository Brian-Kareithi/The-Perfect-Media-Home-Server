"""Shared helpers for the automation scripts.

Every script reads its settings from the .env file at the root of this repo
(the same file docker compose uses), so there is exactly one place to edit.
"""
import json
import os
import re
import subprocess
import sys
import urllib.request
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
ENV_FILE = REPO / ".env"


def load_env():
    env = {}
    if ENV_FILE.exists():
        for line in ENV_FILE.read_text().splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            env[k.strip()] = v.strip().strip("'\"")
    return env


ENV = load_env()
APPDATA = ENV.get("APPDATA", "/opt/appdata")
MEDIA_POOL = ENV.get("MEDIA_POOL", "/mnt/media")
STATE_DIR = Path(ENV.get("STATE_DIR", str(Path.home() / ".local/state/media-server")))
STATE_DIR.mkdir(parents=True, exist_ok=True)

# Paths as the *containers* see them (see docker-compose.yml: MEDIA_POOL -> /data)
CONTAINER_ROOT = "/data"


def require_pool():
    """Exit quietly if a media disk is missing.

    When a disk drops out, /mnt/media is empty: the apps would think every file
    is gone and start deleting, blocklisting and re-downloading. Never act then.
    """
    r = subprocess.run([str(REPO / "scripts" / "pool-ok")], capture_output=True, text=True)
    if r.returncode:
        sys.exit(0)


def api_key(app):
    """Read an *arr API key straight from its config.xml (no copying keys around)."""
    path = Path(APPDATA) / app / "config.xml"
    return re.search(r"<ApiKey>([^<]+)</ApiKey>", path.read_text()).group(1)


ARRS = {
    # name: (base url, api version, appdata folder)
    "Sonarr": ("http://localhost:8989", "v3", "sonarr"),
    "Radarr": ("http://localhost:7878", "v3", "radarr"),
    "Lidarr": ("http://localhost:8686", "v1", "lidarr"),
}
QBIT = "http://localhost:8080"
SEERR = "http://localhost:5055/api/v1/"


def http(url, method="GET", data=None, headers=None, timeout=60):
    h = {"User-Agent": "media-server-scripts"}   # Discord rejects Python's default UA
    h.update(headers or {})
    if data is not None and not isinstance(data, bytes):
        data = json.dumps(data).encode()
        h.setdefault("Content-Type", "application/json")
    req = urllib.request.Request(url, data=data, method=method, headers=h)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        body = r.read()
    if body[:1] in (b"[", b"{"):
        return json.loads(body)
    return body or None


def arr(name, path, method="GET", body=None):
    base, ver, folder = ARRS[name]
    return http(f"{base}/api/{ver}/{path.lstrip('/')}", method, body,
                {"X-Api-Key": api_key(folder)})


def discord(msg):
    """Post one message to the Discord webhook from .env (no-op if not set)."""
    url = ENV.get("DISCORD_WEBHOOK_URL")
    if not url:
        print(msg)
        return
    if len(msg) > 1990:
        msg = msg[:1970].rsplit("\n", 1)[0] + "\n…and more"
    http(url, "POST", {"username": "Media Server", "content": msg})


def pool_branches():
    """The disks behind the mergerfs pool, read from /etc/fstab (globs expanded)."""
    import glob
    for line in open("/etc/fstab"):
        f = line.split()
        if len(f) >= 3 and not f[0].startswith("#") and f[1] == MEDIA_POOL and "mergerfs" in f[2]:
            out = []
            for b in f[0].split(":"):
                out += sorted(glob.glob(b)) if any(c in b for c in "*?[") else [b]
            return out
    return []
