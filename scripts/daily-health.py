#!/usr/bin/env python3
"""Daily server + script health check -> one Discord message. Read-only: it reports, never fixes.

Checks: every app answers, containers (stopped, unhealthy, crash-looping), failed
services, every cron job of this repo (did it run, did it log errors), free disk
space, disk errors in the kernel log, memory, load and temperature.
No message in the morning = the server, the internet or this check itself is down.
Usage: daily-health.py [--dry-run]     (--dry-run prints, sends and saves nothing)
"""
import glob, json, os, re, shutil, subprocess as sp, sys, time, urllib.error, urllib.request
from concurrent.futures import ThreadPoolExecutor
from common import APPDATA, MEDIA_POOL, REPO, STATE_DIR, discord

DRY = "--dry-run" in sys.argv
STATE = STATE_DIR / "daily-health.json"
TAG = "# media-server"                    # how install.sh marks this repo's cron jobs
bad, good, notes = [], [], []

# container name: (name shown, address that answers when it works)
APPS = {
    "jellyfin": ("Jellyfin", "8096/health"), "radarr": ("Radarr", "7878/ping"), "sonarr": ("Sonarr", "8989/ping"),
    "lidarr": ("Lidarr", "8686/ping"), "prowlarr": ("Prowlarr", "9696/ping"), "seerr": ("Seerr", "5055/api/v1/status"),
    "qbittorrent": ("qBittorrent", "8080/"), "flaresolverr": ("FlareSolverr", "8191/health"),
    "uptime-kuma": ("Uptime Kuma", "3001/"), "homepage": ("Homepage", "3000/"), "sleepctl": ("Night sleep page", "8797/"),
    "speedtest-ui": ("Speedtest", "8770/"), "outages": ("Internet Outages", "8099/"), "spotweb": ("Spotify Downloader", "8795/api/health"),
}


def run(*a, t=60):
    try:
        r = sp.run(a, capture_output=True, text=True, timeout=t)
        return r.returncode, r.stdout.strip()
    except Exception as e:
        return 99, str(e)


def uptime():
    return float(open("/proc/uptime").read().split()[0])


def plain(e):
    """Turn a raw error line into something readable; unknown errors are shown as they are."""
    app = re.match(r"(Sonarr|Radarr|Lidarr|qBittorrent|Seerr): ", e)
    who = app[1] if app else "one of the apps"
    if "Connection refused" in e: return f"could not reach {who}, it was not running"
    if "timed out" in e: return f"{who} took too long to answer"
    m = re.search(r"Permission denied: '([^']+)'", e)
    if m: return f"not allowed to write to {m[1]}"
    if "No space left" in e: return "the disk is full"
    m = re.search(r"HTTP Error (\d+)", e)
    if m: return f"{who} answered with error {m[1]}"
    return e[:150]


try:
    old = json.loads(STATE.read_text())
except Exception:
    old = {}
new = {"offsets": {}, "restarts": {}, "first_seen": {}}


def apps():
    c, o = run("docker", "ps", "-a", "--format", "{{.Names}}")
    todo = [v for k, v in APPS.items() if k in o.split()]      # only the ones you installed

    def one(a):
        why = ""
        for _ in range(3):
            try:
                urllib.request.urlopen("http://localhost:" + a[1], timeout=20).close()
                return
            except urllib.error.HTTPError as e:
                if e.code < 500: return                       # e.g. "log in first": it works
                why = f"error {e.code}"
            except Exception:
                why = "not responding"
            time.sleep(5)
        return f"{a[0]} {why}"
    with ThreadPoolExecutor(8) as x:
        r = [i for i in x.map(one, todo) if i]
    bad.extend(r)
    good.append(f"{len(todo) - len(r)}/{len(todo)} apps responding")


def containers():
    c, o = run("docker", "ps", "-aq")
    if c:
        bad.append("Docker is not answering")
        return
    if not o:
        return
    for i in json.loads(run("docker", "inspect", *o.split())[1] or "[]"):
        n, s = i["Name"][1:], i["State"]
        if not s["Running"]:
            if i["HostConfig"]["RestartPolicy"]["Name"] == "on-failure" and s["ExitCode"] == 0:
                continue                                      # one-shot job that finished
            bad.append(f"Container {n} is stopped (exit {s['ExitCode']})")
            continue
        if (s.get("Health") or {}).get("Status") == "unhealthy":
            bad.append(f"Container {n} is unhealthy")
        k = i["Id"][:12]
        new["restarts"][k] = i["RestartCount"]
        d = i["RestartCount"] - old.get("restarts", {}).get(k, i["RestartCount"])
        if d >= 3:
            bad.append(f"Container {n} crashed and restarted {d} times")


def services():
    for scope in ([], ["--user"]):
        c, o = run("systemctl", *scope, "--failed", "--plain", "--no-legend")
        if c:
            bad.append("Could not read service status")
            continue
        for l in o.splitlines():
            bad.append(f"Service {l.split()[0]} failed")
    for scope, u in (([], "night-sleep.service"), (["--user"], "staggered-start.service"), (["--user"], "web-terminal.service")):
        if run("systemctl", *scope, "is-enabled", u)[1] == "enabled" and run("systemctl", *scope, "is-active", u)[1] == "inactive":
            bad.append(f"Service {u} is not running")


def awake():
    """Seconds since the last boot or wake from sleep."""
    c, o = run("journalctl", "-k", "-b", "--no-pager", "-o", "short-unix", "-g", "PM: suspend exit")
    t = [float(l.split()[0]) for l in o.splitlines() if re.match(r"\d+\.\d+ ", l)] if not c else []
    return min(uptime(), time.time() - t[-1]) if t else uptime()


def scripts():
    c, tab = run("crontab", "-l")
    jobs = [l for l in tab.splitlines() if TAG in l and re.match(r"[\d*@]", l.strip())]
    if c or not jobs:
        bad.append("Scheduled scripts are missing from the crontab, run ./scripts/install.sh again")
        return
    c, j = run("journalctl", "-t", "CRON", "-t", "cron", "-t", "crond", "--since", "-27 hours", "--no-pager", "-o", "short-unix")
    seen = {}
    for l in j.splitlines():
        m = re.match(r"([\d.]+) .*CMD \((/\S+?)\)?(?:\s|$)", l)
        if m: seen[m[2]] = float(m[1])
    if not seen:
        notes.append("can't see when the cron jobs ran. Allow it with: sudo usermod -aG systemd-journal $USER (then reboot)")
    failed = 0
    for l in jobs:
        f = l.split()
        mi, hr, cmd = f[0], f[1], f[5]
        name, does = os.path.basename(cmd), l.split(TAG, 1)[1].strip(": ")
        first = new["first_seen"][cmd] = old.get("first_seen", {}).get(cmd, time.time())
        before = len(bad)
        m = re.search(r">>\s*(\S+)", l)
        log, text, mt = m[1] if m and os.path.exists(m[1]) else None, "", 0
        if log:
            size = os.path.getsize(log)
            off = old.get("offsets", {}).get(log, size)
            new["offsets"][log], mt = size, os.path.getmtime(log)
            with open(log, errors="replace") as fh:
                fh.seek(off if off <= size else 0)
                text = fh.read()
        errors = [x.strip() for x in text.splitlines()
                  if re.match(r"\s*(\S+: )?(\w+\.)*\w*(Error|Exception)\b|.*<urlopen error", x)]
        said = "; ".join(dict.fromkeys(plain(x) for x in errors[-6:]))

        def report(what):
            bad.append(f"**{name}** ({does}): {what}")
        every = int(mi[2:]) if mi.startswith("*/") else 60 if hr == "*" else 1440
        limit = 26 * 3600 if every == 1440 else (every * 2 + 10) * 60
        if not os.access(cmd, os.X_OK):
            report("cannot run, the script is missing or not executable")
        elif seen and cmd not in seen:
            if time.time() - first > 26 * 3600:               # not a job you only just installed
                report("has not run in the last day")
        # asleep or switched off is not a fault: only judge it once it has been up long enough
        elif seen and time.time() - seen[cmd] > limit and awake() > limit:
            report(f"late, last ran {(time.time() - seen[cmd]) / 3600:.1f} hours ago")
        elif errors:
            boot = time.time() - uptime()
            if all("Connection refused" in x for x in errors) and boot <= mt <= boot + 2400 and seen.get(cmd, 0) > mt + 60:
                notes.append(f"{name}: {said} while the server was starting. It has run without errors since.")
            else:
                report(f"ran, but hit {len(errors)} error{'s' * (len(errors) != 1)}: {said}")
        failed += len(bad) > before
    good.append(f"{len(jobs) - failed}/{len(jobs)} automatic jobs OK")


def disks():
    c, o = run(str(REPO / "scripts" / "pool-ok"))
    if c:
        bad.append("Media disks " + (o or "check failed"))

    def usage(p):
        d = shutil.disk_usage(p)
        return d.free / 2**30, 100 * d.used / (d.used + d.free)
    done = set()
    for p, n in (("/", "System disk"), (APPDATA, "App data disk")):
        if not os.path.exists(p) or os.stat(p).st_dev in done:
            continue
        done.add(os.stat(p).st_dev)
        f, pc = usage(p)
        if pc >= 85:
            bad.append(f"{n} is {pc:.0f}% full ({f:.0f} GB left)")
    if os.path.ismount(MEDIA_POOL):
        f, pc = usage(MEDIA_POOL)
        (bad if pc >= 95 else good).append(f"Media storage {pc:.0f}% full, {f:.0f} GB left")
    for p in sorted(glob.glob("/mnt/disk*")):
        if os.path.ismount(p) and usage(p)[0] < 5:
            bad.append(f"{os.path.basename(p)} is full ({usage(p)[0]:.1f} GB left)")


def system():
    c, o = run("journalctl", "-k", "--since", "-24 hours", "--no-pager", "-o", "cat")
    if c:
        bad.append("Could not read the kernel log")
    e = {}
    for l in o.splitlines():
        m = re.search(r"I/O error, dev (\w+)|EXT4-fs error \(device ([\w-]+)", l)
        if m:
            k = m[1] or m[2]
            e[k] = e.get(k, 0) + 1
    for k, v in e.items():
        bad.append(f"Disk errors on {k}: {v} in 24 h (check its cable, then smartctl)")
    if re.search(r"Out of memory: Killed|oom-kill:", o):
        bad.append("Ran out of memory and killed a program in the last 24 h")
    av = int(re.search(r"MemAvailable:\s+(\d+)", open("/proc/meminfo").read())[1]) / 2**20
    if av < 0.7:
        bad.append(f"Memory is low ({av:.1f} GB free)")
    if os.getloadavg()[2] > 3 * os.cpu_count():
        bad.append(f"CPU overloaded (load {os.getloadavg()[2]:.0f})")
    t = []
    for f in glob.glob("/sys/class/thermal/thermal_zone*/temp"):
        try:
            t.append(int(open(f).read()) / 1000)
        except Exception:
            pass
    if t and max(t) >= 85:
        bad.append(f"Running hot ({max(t):.0f}°C)")
    good.append(f"up {uptime() / 86400:.1f} days" + (f", {max(t):.0f}°C" if t else ""))


if not DRY and uptime() < 2400:
    time.sleep(2400 - uptime())            # just booted: let everything start first
for f in (apps, containers, services, scripts, disks, system):
    try:
        f()
    except Exception as e:
        bad.append(f'Health check "{f.__name__}" could not run: {e}')

title = f"[warn] **Daily check: {len(bad)} problem{'s' * (len(bad) != 1)}**" if bad else "[ok] **Daily check: all good**"
msg = "\n".join([title] + ["• " + x for x in bad] + [f"Note: {x}" for x in notes] + [" · ".join(good)])
if DRY:
    print(msg)
    sys.exit()
for i in range(20):
    try:
        discord(msg, tries=1)
        break
    except Exception as e:
        print("discord failed:", type(e).__name__)
        time.sleep(60)
else:
    sys.exit(1)
tmp = STATE.with_suffix(".tmp")
tmp.write_text(json.dumps(new))
os.replace(tmp, STATE)
