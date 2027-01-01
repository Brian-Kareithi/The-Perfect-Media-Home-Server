#!/usr/bin/env python3
"""sleepctl: web page + API to control the night sleep (port 8797).

Runs in a container as uid 1000. It never suspends anything itself: it only
writes control.json, which the root scheduler (scripts/night-sleepd.py, systemd
night-sleep.service) reads every 2 s. status.json is written by the scheduler.

GET  /                -> control page
GET  /settings        -> settings page (shares the styles and background of index.html)
GET  /api/status      -> status (also used by the Homepage "Night sleep" card)
GET  /api/history     -> past sleeps and power cuts (from the scheduler log and the powerwatch CSV)
POST /api/extend      {"minutes": N}   push tonight's sleep later
POST /api/sleep       {"minutes": N}   sleep N minutes from now
POST /api/cancel                       no sleep tonight
POST /api/resume                       undo cancel
POST /api/reset                        back to the normal schedule
POST /api/settings    {"enabled","sleep","wake","days","warn_min","idle_min"}   the permanent schedule
POST /api/restart                      restart the Uptime service (this page + the scheduler), never the server
"""
import json, os, re, threading, time
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from zoneinfo import ZoneInfo

STATE = os.environ.get("STATE_DIR", "/state")
CONTROL, STATUS = f"{STATE}/control.json", f"{STATE}/status.json"
SETTINGS, RESTART = f"{STATE}/settings.json", f"{STATE}/restart-service.json"
PAGE = open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "index.html"), "rb").read()


def settings_page():
    """settings.html, with the styles, background and icons taken from index.html."""
    idx = PAGE.decode()
    with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "settings.html")) as f:
        page = f.read()
    style = idx[idx.index("<style>"):idx.index("</style>") + 8]
    art = idx[idx.index('<svg class="wave"'):idx.index('<main class="in">')]
    return page.replace("<!--STYLE-->", style).replace("<!--ART-->", art).encode()


SETPAGE = settings_page()
ICON = open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "favicon.svg"), "rb").read()
TOUCH = open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "apple-touch-icon.png"), "rb").read()


def read(path):
    try:
        with open(path) as f:
            return json.load(f)
    except Exception:
        return {}


def dur(sec):
    sec = max(0, int(sec))
    d, h, m = sec // 86400, sec % 86400 // 3600, sec % 3600 // 60
    if d:
        return f"{d}d {h}h"
    if h:
        return f"{h}h {m}m"
    return f"{m}m"


def status():
    s = read(STATUS)
    now = time.time()
    up = float(open("/proc/uptime").read().split()[0])
    alive = bool(s) and now - s.get("updated", 0) < 60
    st = s.get("state", "unknown") if alive else "offline"
    sl = s.get("sleep_at")
    if st == "offline":
        sleeps_in = "scheduler off"
    elif st == "cancelled":
        sleeps_in = "cancelled"
    elif st in ("done", "off"):
        sleeps_in = "not tonight"
    elif st == "waiting":
        idle = s.get("recheck_at")      # set once everyone has stopped
        sleeps_in = dur(max(0, idle - now)) if idle else "watching…" if s.get("watching") else "paused"
    elif sl:
        sleeps_in = dur(sl - now) if sl > now else "now"
    else:
        sleeps_in = "–"
    return {
        **s,
        "state": st,
        "now": now,
        "tz": TZ.key,
        "uptime_s": up,
        "uptime": dur(up),
        "sleeps_in": sleeps_in,
        "minutes_left": max(0, round((sl - now) / 60)) if (sl and st in ("scheduled", "waiting")) else None,
        "wakes": s.get("wake_hm") or "–",
        "control": read(CONTROL),
    }


TZ = ZoneInfo(os.environ.get("TZ") or "UTC")
SLEEP_LOG = os.environ.get("SLEEP_LOG", "/history/night-sleep.log")
POWER_CSV = os.environ.get("POWER_CSV", "/history/power/power-outages.csv")
WHEN = re.compile(r"\w{3} (\d\d \w{3}), (\d\d:\d\d)")


def lines(path):
    try:
        with open(path) as f:
            return f.read().splitlines()
    except OSError:
        return []


def csv_time(day, hm, now):
    """The power CSV has no year: use the latest year that is not in the future."""
    y = datetime.fromtimestamp(now, TZ).year
    for year in range(y, y - 5, -1):
        try:
            t = datetime.strptime(f"{day} {year} {hm}", "%d %b %Y %H:%M").replace(tzinfo=TZ).timestamp()
        except ValueError:      # 29 Feb in a normal year
            continue
        if t <= now + 60:
            return t


def history():
    now = time.time()
    stamp = lambda x: datetime.strptime(x, "%Y-%m-%d %H:%M:%S").replace(tzinfo=TZ).timestamp()
    sleeps, cuts = [], []
    for line in lines(SLEEP_LOG):
        m = re.match(r"(\d{4}-\d\d-\d\d \d\d:\d\d:\d\d) (?:\[\w+\] )?(.*)", line)
        if not m:
            continue
        t, text = stamp(m[1]), m[2]
        w = re.match(r"sleeping, wake at (\d{4}-\d\d-\d\d \d\d:\d\d:\d\d)", text)
        if w:
            sleeps.append({"a": t, "b": None, "due": stamp(w[1]), "end": None})
        elif sleeps and sleeps[-1]["b"] is None and text.startswith("woke up"):
            sleeps[-1].update(b=t, end="early" if "early" in text else "schedule")
        elif sleeps and sleeps[-1]["b"] is None and text.startswith("rtcwake failed"):
            sleeps.pop()
    for line in lines(POWER_CSV)[1:]:
        found = [csv_time(d, h, now) for d, h in WHEN.findall(line)]
        if len(found) != 2 or None in found:
            continue
        a, b = found
        if line.startswith("during night sleep"):
            # the cut happened at an unknown time while asleep: count it from when it should have woken
            s = next((s for s in sleeps if abs(s["a"] - a) < 300), None)
            if s:
                s.update(b=min(s["due"], b), end="power")
                if b > s["due"]:
                    cuts.append({"a": s["due"], "b": b, "asleep": True})
        elif b > a or line.count(","):
            cuts.append({"a": a, "b": max(b, a + 30), "asleep": False})
    for s in sleeps:
        if s["b"] is None:      # no wake line: still asleep, or the line was lost
            s.update(b=min(s["due"], now), end="unknown")
    known = [x["a"] for x in cuts + sleeps]
    return {"now": now, "tz": TZ.key, "bed": read(STATUS).get("base_hm") or "23:00", "first": min(known) if known else now, "sleeps": sleeps, "cuts": sorted(cuts, key=lambda c: c["a"])}


def save(path, data):
    tmp = path + ".tmp"
    with open(tmp, "w") as f:
        json.dump(data, f)
    os.replace(tmp, path)


def need_scheduler():
    s = read(STATUS)
    if time.time() - s.get("updated", 0) > 60:
        raise ValueError("The sleep scheduler isn't running.")
    if "settings" not in s:
        raise ValueError("The sleep scheduler needs a restart to get this feature.")


def clock(x):
    if not re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", str(x)):
        raise ValueError("Enter both times as HH:MM.")
    return int(x[:2]) * 60 + int(x[3:])


def save_settings(b):
    need_scheduler()
    length = (clock(b.get("wake")) - clock(b.get("sleep"))) % 1440
    if not 60 <= length <= 14 * 60:
        raise ValueError("The night must be between 1 and 14 hours long.")
    days = b.get("days")
    if not isinstance(days, list) or any(type(d) is not int or not 0 <= d <= 6 for d in days):
        raise ValueError("Pick valid days.")
    if type(b.get("enabled")) is not bool:
        raise ValueError("Say whether night sleep is on.")
    if b["enabled"] and not days:
        raise ValueError("Pick at least one day, or turn night sleep off.")
    warn, idle = b.get("warn_min"), b.get("idle_min")
    if type(warn) is not int or not 0 <= warn <= 60:
        raise ValueError("The warning must be 0 to 60 minutes.")
    if type(idle) is not int or not 2 <= idle <= 120:
        raise ValueError("The viewer wait must be 2 to 120 minutes.")
    save(SETTINGS, {"enabled": b["enabled"], "sleep": b["sleep"], "wake": b["wake"],
                    "days": sorted(set(days)), "warn_min": warn, "idle_min": idle})


def restart():
    need_scheduler()
    if "started" not in read(STATUS):
        raise ValueError("Run this once first: sudo systemctl restart night-sleep")
    save(RESTART, {"at": time.time()})
    # this page too: the container's restart policy starts it again
    threading.Timer(4, os._exit, (0,)).start()


def change(action, minutes):
    s = read(STATUS)
    night = s.get("night")
    if not night:
        raise ValueError("The sleep scheduler isn't running yet.")
    c = read(CONTROL)
    if c.get("night") != night:
        c = {"night": night, "skip": False, "extend_min": 0, "sleep_at": None}
    now = time.time()
    if action == "extend":
        if not 1 <= minutes <= 480:
            raise ValueError("Extend by 1 minute to 8 hours.")
        if c.get("sleep_at"):
            c["sleep_at"] = max(c["sleep_at"], now) + minutes * 60
        else:
            c["extend_min"] = min(int(c.get("extend_min") or 0) + minutes, 480)
        c["skip"] = False
    elif action == "sleep":
        if not 1 <= minutes <= 720:
            raise ValueError("Sleep in 1 minute to 12 hours.")
        c.update(sleep_at=now + minutes * 60, skip=False)
    elif action == "cancel":
        c.update(skip=True, sleep_at=None)
    elif action == "resume":
        c["skip"] = False
    elif action == "reset":
        c = {"night": night, "skip": False, "extend_min": 0, "sleep_at": None}
    else:
        raise KeyError(action)
    save(CONTROL, c)


class H(BaseHTTPRequestHandler):
    def send(self, code, body, ctype="application/json"):
        if not isinstance(body, bytes):
            body = json.dumps(body).encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path in ("/", "/index.html"):
            return self.send(200, PAGE, "text/html; charset=utf-8")
        if self.path.split("?")[0].rstrip("/") == "/settings":
            return self.send(200, SETPAGE, "text/html; charset=utf-8")
        if self.path in ("/favicon.svg", "/favicon.ico"):
            return self.send(200, ICON, "image/svg+xml")
        if self.path in ("/apple-touch-icon.png", "/apple-touch-icon-precomposed.png"):
            return self.send(200, TOUCH, "image/png")
        if self.path.startswith("/api/status"):
            return self.send(200, status())
        if self.path.startswith("/api/history"):
            return self.send(200, history())
        self.send(404, {"error": "not found"})

    def do_POST(self):
        if not self.path.startswith("/api/"):
            return self.send(404, {"error": "not found"})
        # browsers may not send JSON cross-site without asking first, so other web pages can't press these buttons
        if self.headers.get_content_type() != "application/json":
            return self.send(415, {"error": "send JSON"})
        try:
            n = int(self.headers.get("Content-Length") or 0)
            body = json.loads(self.rfile.read(n) or b"{}") if n else {}
            action = self.path[5:].split("?")[0]
            if action in ("settings", "restart"):
                if not isinstance(body, dict):
                    raise ValueError("Send JSON.")
                save_settings(body) if action == "settings" else restart()
            else:
                change(action, int(body.get("minutes") or 0))
            # give the scheduler a moment to pick it up, then report the new state
            time.sleep(2.5)
            self.send(200, status())
        except KeyError:
            self.send(404, {"error": "unknown action"})
        except (ValueError, TypeError) as e:
            self.send(400, {"error": str(e)})

    def log_message(self, *a):
        pass


if __name__ == "__main__":
    ThreadingHTTPServer(("0.0.0.0", 8797), H).serve_forever()
