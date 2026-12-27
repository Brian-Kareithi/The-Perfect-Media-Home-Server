#!/usr/bin/env python3
"""sleepctl: web page + API to control the night sleep (port 8797).

Runs in a container as uid 1000. It never suspends anything itself: it only
writes control.json, which the root scheduler (scripts/night-sleepd.py, systemd
night-sleep.service) reads every 2 s. status.json is written by the scheduler.

GET  /                -> control page
GET  /api/status      -> status (also used by the Homepage "Night sleep" card)
POST /api/extend      {"minutes": N}   push tonight's sleep later
POST /api/sleep       {"minutes": N}   sleep N minutes from now
POST /api/cancel                       no sleep tonight
POST /api/resume                       undo cancel
POST /api/reset                        back to the normal schedule
"""
import json, os, time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

STATE = os.environ.get("STATE_DIR", "/state")
CONTROL, STATUS = f"{STATE}/control.json", f"{STATE}/status.json"
PAGE = open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "index.html"), "rb").read()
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
    elif st == "done":
        sleeps_in = "not tonight"
    elif st == "waiting":
        sleeps_in = "watching…"
    elif sl:
        sleeps_in = dur(sl - now) if sl > now else "now"
    else:
        sleeps_in = "–"
    return {
        **s,
        "state": st,
        "now": now,
        "uptime_s": up,
        "uptime": dur(up),
        "sleeps_in": sleeps_in,
        "minutes_left": max(0, round((sl - now) / 60)) if (sl and st in ("scheduled", "waiting")) else None,
        "wakes": s.get("wake_hm") or "–",
        "control": read(CONTROL),
    }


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
    tmp = CONTROL + ".tmp"
    with open(tmp, "w") as f:
        json.dump(c, f)
    os.replace(tmp, CONTROL)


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
        if self.path in ("/favicon.svg", "/favicon.ico"):
            return self.send(200, ICON, "image/svg+xml")
        if self.path in ("/apple-touch-icon.png", "/apple-touch-icon-precomposed.png"):
            return self.send(200, TOUCH, "image/png")
        if self.path.startswith("/api/status"):
            return self.send(200, status())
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
            change(self.path[5:].split("?")[0], int(body.get("minutes") or 0))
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
