"""Tiny web UI that runs Ookla's speedtest CLI on this server."""
import json, os, subprocess, threading, time, urllib.request, urllib.parse
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler

QBIT = os.environ.get("QBIT_URL", "http://qbittorrent:8080")
DATA = os.environ.get("DATA_DIR", "/data")
HIST = os.path.join(DATA, "history.json")
HERE = os.path.dirname(os.path.abspath(__file__))

lock = threading.Lock()
state = {"running": False, "phase": "idle", "progress": 0, "live_mbps": 0,
         "ping": None, "down": None, "up": None, "error": None, "note": None}


def load_hist():
    try:
        with open(HIST) as f:
            return json.load(f)
    except Exception:
        return []


def save_hist(h):
    os.makedirs(DATA, exist_ok=True)
    with open(HIST + ".tmp", "w") as f:
        json.dump(h[-100:], f)
    os.replace(HIST + ".tmp", HIST)


def qb(path, data=None, timeout=10):
    body = urllib.parse.urlencode(data).encode() if data is not None else None
    with urllib.request.urlopen(QBIT + path, body, timeout=timeout) as r:
        raw = r.read()
    return json.loads(raw) if raw[:1] in (b"[", b"{") else raw


def qb_rates():
    try:
        i = qb("/api/v2/transfer/info")
        return i["up_info_speed"] * 8 / 1e6, i["dl_info_speed"] * 8 / 1e6
    except Exception:
        return None, None


def qb_pause(paused):
    """Stop active torrents. Hashes go into `paused` BEFORE the stop call, so
    they are always resumed even if the stop request errors or times out."""
    paused.extend(t["hash"] for t in qb("/api/v2/torrents/info", timeout=60)
                  if not t["state"].startswith(("stopped", "paused")))
    if paused:
        qb("/api/v2/torrents/stop", {"hashes": "|".join(paused)}, timeout=120)


def qb_resume(hashes):
    if not hashes:
        return
    for attempt in range(5):
        try:
            qb("/api/v2/torrents/start", {"hashes": "|".join(hashes)}, timeout=120)
            return
        except Exception:
            if attempt == 4:
                raise
            time.sleep(5)


def run_test(pause):
    paused, qb_up, qb_dl = [], None, None
    try:
        if pause:
            with lock:
                state["phase"] = "pausing qBittorrent"
            qb_pause(paused)
            time.sleep(4)  # let traffic drain
        else:
            qb_up, qb_dl = qb_rates()
        p = subprocess.Popen(
            ["speedtest", "--accept-license", "--accept-gdpr", "-f", "jsonl", "-p", "yes"],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        result = None
        for line in p.stdout:
            try:
                ev = json.loads(line)
            except ValueError:
                continue
            t = ev.get("type")
            with lock:
                if t == "testStart":
                    s = ev.get("server", {})
                    state["note"] = f'{s.get("name", "")} ({s.get("location", "")}) via {ev.get("isp", "")}'
                elif t == "ping":
                    state.update(phase="ping", progress=ev["ping"].get("progress", 0),
                                 ping=round(ev["ping"]["latency"], 1))
                elif t in ("download", "upload"):
                    d = ev[t]
                    mbps = d.get("bandwidth", 0) * 8 / 1e6
                    state.update(phase=t, progress=d.get("progress", 0), live_mbps=round(mbps, 1))
                    state["down" if t == "download" else "up"] = round(mbps, 1)
                elif t == "result":
                    result = ev
                elif t == "log" and ev.get("level") == "error":
                    state["error"] = ev.get("message")
        p.wait()
        if not result:
            err = p.stderr.read().strip()
            raise RuntimeError(state["error"] or err or "speedtest failed")
        entry = {
            "time": result["timestamp"],
            "ping": round(result["ping"]["latency"], 1),
            "down": round(result["download"]["bandwidth"] * 8 / 1e6, 1),
            "up": round(result["upload"]["bandwidth"] * 8 / 1e6, 1),
            "server": state["note"],
            "qbit_paused": bool(pause),
            "qbit_up": None if qb_up is None else round(qb_up, 1),
            "qbit_dl": None if qb_dl is None else round(qb_dl, 1),
            "url": result.get("result", {}).get("url"),
        }
        h = load_hist()
        h.append(entry)
        save_hist(h)
        with lock:
            state.update(phase="done", progress=1, ping=entry["ping"],
                         down=entry["down"], up=entry["up"])
    except Exception as e:
        with lock:
            state.update(phase="error", error=str(e))
    finally:
        try:
            qb_resume(paused)
        except Exception as e:
            with lock:
                state["error"] = (state["error"] or "") + f" | could not resume qBit: {e}"
        with lock:
            state["running"] = False


class H(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def send(self, code, body, ctype="application/json"):
        b = body if isinstance(body, bytes) else json.dumps(body).encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(b)

    def do_GET(self):
        if self.path == "/api/status":
            with lock:
                s = dict(state)
            up, dl = qb_rates()
            s["qbit_now"] = {"up": up and round(up, 1), "dl": dl and round(dl, 1)}
            s["history"] = load_hist()[::-1]
            return self.send(200, s)
        if self.path == "/api/latest":
            h = load_hist()
            e = h[-1] if h else {}
            return self.send(200, {"down": e.get("down"), "up": e.get("up"),
                                   "ping": e.get("ping"), "time": e.get("time")})
        if self.path in ("/", "/index.html"):
            with open(os.path.join(HERE, "index.html"), "rb") as f:
                return self.send(200, f.read(), "text/html; charset=utf-8")
        self.send(404, {"error": "not found"})

    def do_POST(self):
        if self.path != "/api/run":
            return self.send(404, {"error": "not found"})
        n = int(self.headers.get("Content-Length") or 0)
        try:
            opts = json.loads(self.rfile.read(n) or b"{}")
        except ValueError:
            opts = {}
        with lock:
            if state["running"]:
                return self.send(409, {"error": "a test is already running"})
            state.update(running=True, phase="starting", progress=0, live_mbps=0,
                         ping=None, down=None, up=None, error=None, note=None)
        threading.Thread(target=run_test, args=(bool(opts.get("pause")),), daemon=True).start()
        self.send(202, {"ok": True})


if __name__ == "__main__":
    ThreadingHTTPServer(("0.0.0.0", 8770), H).serve_forever()
