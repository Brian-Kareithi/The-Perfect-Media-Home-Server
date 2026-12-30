#!/usr/bin/env python3
"""Builds Jellyfin's Live TV channel list from the free iptv-org lists, keeping only channels that respond.

Groups: everything from your country (LIVE_TV_COUNTRY in .env), then Sports, Movies and Kids in
the languages of LIVE_TV_LANGS. In Jellyfin, add the list as an M3U tuner: /config/iptv/channels.m3u
A channel stays for 3 days after it last worked, so a short outage does not remove it.
Usage: iptv-list.py [--dry-run]
"""
import concurrent.futures as cf, json, os, re, sys, time, urllib.error, urllib.parse, urllib.request
from common import APPDATA, ENV, STATE_DIR

SRC = "https://iptv-org.github.io/iptv/"
OUT = f"{APPDATA}/jellyfin/iptv/channels.m3u"
STATE = STATE_DIR / "iptv-list.json"
COUNTRY = ENV.get("LIVE_TV_COUNTRY", "").lower()
COUNTRY = {"gb": "uk"}.get(COUNTRY, COUNTRY)      # the lists use uk
GROUPS = [("Local", f"countries/{COUNTRY}", 1), ("Sports", "categories/sports", 2000),
          ("Movies", "categories/movies", 3000), ("Kids", "categories/kids", 4000)]   # name, list, first channel number
LANGS = [f"languages/{l.strip().lower()}" for l in (ENV.get("LIVE_TV_LANGS") or "eng").split(",") if l.strip()]
KEEP = 3 * 86400
UA = {"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36"}


def fetch(url, limit=None, timeout=10):
    with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=timeout) as r:
        return r.geturl(), r.read(limit) if limit else r.read()


def parse(name):
    text = fetch(f"{SRC}{name}.m3u", timeout=40)[1].decode("utf-8", "replace")
    info, special = None, False
    for line in map(str.strip, text.splitlines()):
        if line.startswith("#EXTINF"):
            info, special = line, "http-user-agent=" in line or "http-referrer=" in line
        elif line.startswith("#EXTVLCOPT"):
            special = True          # needs its own browser headers, which Jellyfin cannot send per channel
        elif info and re.match(r"https?://", line):
            if not special:
                attr = dict(re.findall(r'([\w-]+)="([^"]*)"', info))
                title = re.sub(r"\s*(\(\d+[pi]\)|\[[^\]]*\])", "", info.rsplit(",", 1)[-1]).strip()
                yield {"url": line, "name": title, "id": attr.get("tvg-id", ""), "logo": attr.get("tvg-logo", "")}
            info = None


def works(url):
    """Follow the playlist down to a real piece of video."""
    try:
        for _ in range(4):
            url, data = fetch(url, 200_000)
            if not data.lstrip(b"\xef\xbb\xbf \r\n").startswith(b"#EXTM3U"):
                return len(data) > 10_000 and not data.lstrip()[:1] == b"<"
            lines = [l.strip() for l in data.decode("utf-8", "replace").splitlines()]
            parts = [l for l in lines if l and not l.startswith("#")]
            if not parts:
                return False
            url = urllib.parse.urljoin(url, parts[0] if any("STREAM-INF" in l for l in lines) else parts[-1])
    except Exception:
        pass
    return False


def refresh_jellyfin():
    """Make Jellyfin reload the channels now."""
    key = ENV.get("JELLYFIN_API_KEY")
    if not key:
        return print("JELLYFIN_API_KEY is not set in .env: Jellyfin picks the list up at its next guide refresh")
    head = {"Authorization": f'MediaBrowser Token="{key}"'}
    base = "http://127.0.0.1:8096/ScheduledTasks"
    with urllib.request.urlopen(urllib.request.Request(base, headers=head), timeout=60) as r:
        task = next(t["Id"] for t in json.load(r) if t["Key"] == "RefreshGuide")
    urllib.request.urlopen(urllib.request.Request(f"{base}/Running/{task}", headers=head, method="POST"), timeout=60).close()


def main():
    dry = "--dry-run" in sys.argv
    if not COUNTRY:
        sys.exit("Set LIVE_TV_COUNTRY in .env first (for example LIVE_TV_COUNTRY=uk)")
    try:
        wanted = {c["url"] for l in LANGS for c in parse(l)}
        list(parse(GROUPS[0][1]))
    except urllib.error.HTTPError as e:
        sys.exit(f"Error: no channel list at {e.url}. Check LIVE_TV_COUNTRY and LIVE_TV_LANGS in .env")
    picked, seen = [], set()
    for group, src, first in GROUPS:
        for c in parse(src):
            if c["url"] not in seen and (group == "Local" or c["url"] in wanted):
                seen.add(c["url"])
                picked.append({**c, "group": group, "first": first})
    try:
        with open(STATE) as f:
            state = json.load(f)
    except (OSError, ValueError):
        state = {}
    now = int(time.time())
    with cf.ThreadPoolExecutor(24) as pool:
        ok = list(pool.map(works, [c["url"] for c in picked]))
    if sum(ok) < 20:
        sys.exit(f"Error: only {sum(ok)} of {len(picked)} channels answered, internet problem? Old list kept")
    for c, good in zip(picked, ok):
        s = state.setdefault(c["url"], {})
        if good:
            s["ok"] = now
    state = {u: s for u, s in state.items() if now - s.get("ok", 0) < KEEP}
    out, num, count = ["#EXTM3U"], {}, {}
    for c in sorted(picked, key=lambda c: (c["first"], c["name"].lower())):
        if c["url"] not in state:
            continue
        g = c["group"]
        num[g] = num.get(g, c["first"] - 1) + 1
        count[g] = count.get(g, 0) + 1
        clean = {k: c[k].replace('"', "'") for k in ("id", "logo")}
        out += [f'#EXTINF:-1 tvg-id="{clean["id"]}" tvg-chno="{num[g]}" tvg-logo="{clean["logo"]}" group-title="{g}",{c["name"]}', c["url"]]
    print(time.strftime("%F %T"), f"{sum(ok)} of {len(picked)} answered; list:", ", ".join(f"{g} {n}" for g, n in count.items()), flush=True)
    if dry:
        return
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    for path, text in ((OUT, "\n".join(out) + "\n"), (STATE, json.dumps(state))):
        with open(f"{path}.tmp", "w") as f:
            f.write(text)
        os.replace(f"{path}.tmp", path)
    refresh_jellyfin()


if __name__ == "__main__":
    main()
