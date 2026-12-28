#!/usr/bin/env python3
"""Discord sender: turns a plain text alert into cards with real icons (PNG files sent with the message).

A marker at the start of a line picks the icon and starts a new card. It is not shown:
  [ok] [warn] [fix] [folder] [refresh] [ban] [wait] [movie] [moon] [sun] [clock] [bolt] [restart] [disk]
Lines without a marker are added to the card above them.
  Python: from common import discord; discord("[warn] Title: details", app="sonarr")
  Shell:  discord_card.py [--dry-run] "[ok] Title. Details"
The webhook comes from DISCORD_WEBHOOK_URL in .env. Without one, nothing is sent.
"""
import json, os, re, sys, time, urllib.error, urllib.request, uuid

ICONS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "icons")
COLOR = {"warn": 0xE8920C, "ok": 0x1F9D55, "fix": 0x4C6FFF, "folder": 0x4C6FFF, "refresh": 0x4C6FFF, "ban": 0xDC3C3D,
         "wait": 0x6B7280, "movie": 0x8B5CF6, "moon": 0x4F46A5, "sun": 0xE8920C, "clock": 0x4F46A5, "bolt": 0xE0A106,
         "restart": 0x5865F2, "disk": 0xDC3C3D}
MARK = re.compile(r"\[(%s)\] ?" % "|".join(COLOR))


def split_title(line):
    m = re.match(r"\*\*(.+?)\*\*\s*(.*)", line)
    if not m:
        # first ": " or ". " that is not inside brackets
        m = next((x for x in (re.match(r"(.{%d})(?:: |\. |:$)(.*)" % i, line) for i in range(1, len(line)))
                  if x and x[1].count("(") == x[1].count(")")), None)
    title, rest = (m[1], m[2]) if m else (line, "")
    title = title.replace("**", "").replace("`", "").strip().rstrip(".")
    return title, rest[:1].upper() + rest[1:] if rest.split(" ")[0].islower() else rest


def cards(text, app=None):
    out = []
    for line in text.split("\n"):
        m = MARK.match(line)
        if m or not out:
            icon = m[1] if m else None
            title, rest = split_title(line[m.end():].strip() if m else line.strip())
            if icon == "fix":            # "Sonarr: **name**: what was done"
                title += ": fixed automatically"
            out.append({"icon": icon, "title": title, "lines": [rest] if rest else []})
        else:
            out[-1]["lines"].append(line)
    return [{"title": c["title"], "description": "\n".join(c["lines"]).strip(), "color": COLOR.get(c["icon"], 0x5865F2),
             "icon": c["icon"], "app": app} for c in out[:10]]     # Discord allows 10 per message


def request(url, embeds):
    """embeds: normal Discord embeds, plus optional 'icon' and 'app' keys naming files in icons/."""
    files, done, room = {}, [], 5500             # Discord allows 6000 characters per message
    # Plain-text line for phone notifications: without it they can show only the icon file names.
    # post() removes it again afterwards, so the channel shows only the card.
    preview = " | ".join(": ".join(x for x in (e.get("title"), " ".join(re.sub(r"[*`•]", "", e.get("description") or "").split())[:160]) if x)
                         for e in embeds)[:400]
    for e in embeds:
        e = {k: v for k, v in e.items() if v not in (None, "")}
        icon, app = e.pop("icon", None), e.pop("app", None)
        for name in (icon, app and f"app-{app}"):
            if name and name not in files:
                try:
                    with open(f"{ICONS}/{name}.png", "rb") as f:
                        files[name] = f.read()
                except OSError:
                    pass
        if icon in files:
            e["author"] = {"name": e.pop("title", "Media Server")[:250], "icon_url": f"attachment://{icon}.png"}
        elif "title" in e:
            e["title"] = e["title"][:250]
        if app and f"app-{app}" in files:
            e["thumbnail"] = {"url": f"attachment://app-{app}.png"}
        if "description" in e:
            limit = max(100, min(4000, room))
            if len(e["description"]) > limit:
                e["description"] = e["description"][:limit - 12] + "\n…and more"
            room -= len(e["description"])
        done.append(e)
    b = uuid.uuid4().hex
    body = (f'--{b}\r\nContent-Disposition: form-data; name="payload_json"\r\nContent-Type: application/json\r\n\r\n'
            + json.dumps({"username": "Media Server", "content": preview, "embeds": done, "allowed_mentions": {"parse": []}}) + "\r\n").encode()
    for i, (n, data) in enumerate(files.items()):
        body += (f'--{b}\r\nContent-Disposition: form-data; name="files[{i}]"; filename="{n}.png"\r\n'
                 f"Content-Type: image/png\r\n\r\n").encode() + data + b"\r\n"
    return urllib.request.Request(url, body + f"--{b}--\r\n".encode(), {   # Discord rejects Python's default User-Agent
        "Content-Type": f"multipart/form-data; boundary={b}", "User-Agent": "media-server-scripts"})


def post(url, embeds, timeout=20):
    """Send the cards. The plain text is only there for the phone notification, so it is removed again
    a few seconds later and the channel shows just the card. A failed clean-up never fails the alert."""
    with urllib.request.urlopen(request(url + "?wait=true", embeds), timeout=timeout) as r:
        status, raw = r.status, r.read()
    try:
        time.sleep(5)
        urllib.request.urlopen(urllib.request.Request(
            f"{url}/messages/{json.loads(raw)['id']}", b'{"content": ""}',
            {"Content-Type": "application/json", "User-Agent": "media-server-scripts"}, method="PATCH"), timeout=timeout).close()
    except Exception as e:
        print("could not remove the notification text:", getattr(e, "code", None) or type(e).__name__, flush=True)
    return status


def send(url, text, app=None, tries=3, wait=3):
    for i in range(tries):
        try:
            return post(url, cards(text, app))
        except Exception as e:
            if i == tries - 1 or (isinstance(e, urllib.error.HTTPError) and 400 <= e.code < 500 and e.code != 429):
                raise
            time.sleep(wait)


if __name__ == "__main__":
    a = [x for x in sys.argv[1:] if x != "--dry-run"]
    if not a:
        sys.exit(__doc__)
    if "--dry-run" in sys.argv:
        print(json.dumps(cards(a[0]), indent=1, ensure_ascii=False))
    else:
        from common import discord
        discord(a[0])
