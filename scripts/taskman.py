#!/usr/bin/env python3
"""What is using the CPU and RAM, per app. Feeds the CPU, RAM and temperature popups on the Homepage dashboard.

GET /api  -> {cpu, temp, limit, cores_now:[{n, temp, load}], mem, history:[[cpu, mem, temp]], apps:[{id, name, kind, cpu, mem, top}]}

Read only: it can't stop or change anything, and gives app and program names only,
never command lines (those can hold passwords). Runs as a user service, taskman.service (scripts/install.sh sets it up).
"""
import glob, http.client, json, os, re, socket, threading, time
from collections import deque
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

PORT, CG, GIB = 8796, "/sys/fs/cgroup", 1024 ** 3
CORES, HZ, PAGE = os.cpu_count(), os.sysconf("SC_CLK_TCK"), os.sysconf("SC_PAGE_SIZE")
SERVICES = {"web-terminal": "Web terminal", "docker": "Docker", "containerd": "Docker (containerd)", "tailscaled": "Tailscale", "staggered-start": "Startup service",
            "night-sleep": "Night sleep", "systemd-journald": "System log", "ssh": "SSH", "taskman": "Task manager"}


def read(path):
    try:
        with open(path) as f:
            return f.read()
    except OSError:
        return ""


def pairs(text):
    return {k.rstrip(":"): int(v) for k, v in re.findall(r"^(\S+)\s+(\d+)", text, re.M)}


class Docker(http.client.HTTPConnection):
    def connect(self):
        self.sock = socket.socket(socket.AF_UNIX)
        self.sock.settimeout(4)
        self.sock.connect("/var/run/docker.sock")


names, names_at = {}, 0


def containers(ids):
    """container id -> name, asked again only when an unknown one shows up"""
    global names, names_at
    if any(i not in names for i in ids) and time.time() - names_at > 5:
        names_at = time.time()
        try:
            c = Docker("docker")
            c.request("GET", "/containers/json")
            names = {x["Id"]: x["Names"][0].lstrip("/") for x in json.load(c.getresponse())}
            c.close()
        except (OSError, ValueError, KeyError, IndexError):
            pass
    return names


def owner(cg, comm):
    """(id, kind, cgroup folder or None) of the app a process belongs to"""
    m = re.search(r"^(.*/docker-([0-9a-f]{64})\.scope)", cg)
    if m:
        return m[2], "container", m[1]
    m = re.search(r"^((?:/user\.slice/user-\d+\.slice/user@\d+\.service)?/.*?([^/]+)\.service)", cg)
    if m and not m[2].startswith("user@"):
        return "unit:" + m[2], "service", m[1]
    return ("kernel", "system", None) if cg == "/" else ("proc:" + comm, "program", None)


def snapshot():
    apps = {}
    for pid in filter(str.isdigit, os.listdir("/proc")):
        stat, cg = read(f"/proc/{pid}/stat"), read(f"/proc/{pid}/cgroup").strip()
        if not stat or not cg:
            continue        # it ended while we were looking
        comm, f = stat[stat.index("(") + 1:stat.rindex(")")], stat[stat.rindex(")") + 2:].split()
        key, kind, folder = owner(cg.split("::", 1)[-1], comm)
        a = apps.setdefault(key, {"kind": kind, "dir": folder, "procs": {}})
        st = pairs(read(f"/proc/{pid}/status"))
        a["procs"][pid + ":" + f[19]] = (comm, (int(f[11]) + int(f[12])) / HZ, (st.get("RssAnon", 0) + st.get("RssShmem", 0)) * 1024)
    for a in apps.values():
        s = pairs(read(CG + a["dir"] + "/cpu.stat")) if a["dir"] else {}
        a["cpu"] = s["usage_usec"] / 1e6 if "usage_usec" in s else None
        m = pairs(read(CG + a["dir"] + "/memory.stat")) if a["dir"] else {}
        # memory it really holds; file cache is left out because Linux gives it back when needed
        a["mem"] = m["anon"] + m.get("shmem", 0) + max(0, m.get("kernel", 0) - m.get("slab_reclaimable", 0)) if "anon" in m else sum(p[2] for p in a["procs"].values())
    return time.monotonic(), apps


def busy():
    v = [int(x) for x in read("/proc/stat").split("\n", 1)[0].split()[1:9]]
    return sum(v) - v[3] - v[4], sum(v)


def memory():
    m = pairs(read("/proc/meminfo"))
    total, free = m["MemTotal"] * 1024, m["MemAvailable"] * 1024
    return {"total": total, "free": free, "used": total - free, "swap": (m["SwapTotal"] - m["SwapFree"]) * 1024}


def sensor():
    """folder of the CPU's temperature sensor"""
    for want in ("coretemp", "k10temp", "zenpower"):
        for d in glob.glob("/sys/class/hwmon/hwmon*"):
            if read(d + "/name").strip() == want and read(d + "/temp1_input").strip():
                return d
    return None


def degrees(path):
    v = read(path).strip()
    return int(v) / 1000 if v.lstrip("-").isdigit() else None


def temperature():
    d = sensor()
    return degrees(d + "/temp1_input") if d else None


def core_times():
    """core number -> (busy, total) ticks; the two threads of a hyper-threaded core are added together"""
    out = {}
    for cpu, rest in re.findall(r"^cpu(\d+) (.*)", read("/proc/stat"), re.M):
        core = read(f"/sys/devices/system/cpu/cpu{cpu}/topology/core_id").strip()
        v = [int(x) for x in rest.split()[:8]]
        b, t = out.get(core, (0, 0))
        out[core] = (b + sum(v) - v[3] - v[4], t + sum(v))
    return out


def cores_now(was, now):
    """temperature and load of each core. Empty when the CPU has no sensor per core (most AMD)."""
    d, found = sensor(), []
    for p in glob.glob(d + "/temp*_label") if d else []:
        m, t = re.fullmatch(r"Core (\d+)", read(p).strip()), degrees(p[:-5] + "input")
        if m and t is not None:
            (b0, t0), (b1, t1) = was.get(m[1], (0, 0)), now.get(m[1], (0, 0))
            found.append((int(m[1]), t, round(100 * (b1 - b0) / (t1 - t0), 1) if t1 > t0 else 0))
    # Linux skips numbers on some CPUs (0, 4, 8...), so count them 1, 2, 3...
    return [{"n": i, "temp": t, "load": load} for i, (_, t, load) in enumerate(sorted(found), 1)]


def title(key, kind):
    if kind == "container":
        n = names.get(key, key[:12])
        return n, ""
    if kind == "service":
        n = key[5:]
        return SERVICES.get(n, n), "service"
    return ("Linux kernel", "system") if kind == "system" else (key[5:], "program")


history, last, lock, answer = deque(maxlen=60), None, threading.Lock(), (0, None)


asked = 0


def ready():
    """The first click is answered at once with the reading made in the background; while the popup stays open, readings are fresh."""
    global asked
    first, asked = time.monotonic() - asked > 8, time.monotonic()
    return answer[1] if first and answer[1] and time.monotonic() - answer[0] < 15 else report()


def report():
    global last, answer
    with lock:
        if answer[1] and time.monotonic() - answer[0] < 1.5:    # several open tabs share one reading
            return answer[1]
        if not last or not 1 <= time.monotonic() - last[0] <= 12:
            last = (*snapshot(), busy(), core_times())
            time.sleep(1)
        t0, old, b0, c0 = last
        (t1, new), b1, c1 = snapshot(), busy(), core_times()
        last, span = (t1, new, b1, c1), (t1 - t0) * CORES
        containers([k for k, a in new.items() if a["kind"] == "container"])
        apps = []
        for key, a in new.items():
            was = old.get(key, {"procs": {}, "cpu": None})
            use = {}
            for p, (comm, cpu, mem) in a["procs"].items():
                c, m = use.get(comm, (0, 0))
                use[comm] = (c + max(0, cpu - was["procs"].get(p, (0, cpu))[1]), m + mem)
            spent = a["cpu"] - was["cpu"] if a["cpu"] is not None and was["cpu"] is not None else sum(c for c, _ in use.values())
            name, note = title(key, a["kind"])
            apps.append({"id": key[:20], "name": name, "note": note, "cpu": round(max(0, min(100, 100 * spent / span)), 2), "mem": a["mem"],
                         "topCpu": max(use, key=lambda k: use[k]), "topMem": max(use, key=lambda k: use[k][1]), "count": len(a["procs"])})
        total, chip = b1[1] - b0[1], sensor()
        out = {"cpu": round(100 * (b1[0] - b0[0]) / total, 1) if total else 0, "cores": CORES, "temp": temperature(), "limit": degrees(chip + "/temp1_crit") if chip else None,
               "cores_now": cores_now(c0, c1), "mem": memory(),
               "history": list(history), "apps": sorted(apps, key=lambda x: -x["cpu"])}
        answer = (time.monotonic(), out)
        return out


def record():
    """total CPU, RAM and temperature every 5 s for the 5 minute chart, and every 10 s a full reading so a click never waits"""
    b, turn = busy(), 0
    while True:
        if turn % 2 == 0:
            try:
                report()
            except Exception as e:      # keep the chart going
                print("reading failed:", type(e).__name__, e, flush=True)
        turn += 1
        time.sleep(5)
        n, m = busy(), memory()
        if n[1] > b[1]:
            history.append([round(100 * (n[0] - b[0]) / (n[1] - b[1]), 1), round(100 * m["used"] / m["total"], 1), temperature()])
        b = n


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path.split("?")[0] != "/api":
            return self.send_error(404)
        body = json.dumps(ready()).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Cache-Control", "no-store")
        origin = self.headers.get("Origin", "")
        if re.fullmatch(r"http://[\w.\-\[\]:]+:3000", origin):      # only the dashboard may read it from a browser
            self.send_header("Access-Control-Allow-Origin", origin)
            self.send_header("Vary", "Origin")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *a):
        pass


if __name__ == "__main__":
    threading.Thread(target=record, daemon=True).start()
    ThreadingHTTPServer(("0.0.0.0", PORT), Handler).serve_forever()
