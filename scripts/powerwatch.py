#!/usr/bin/env python3
"""Tells Discord "power is back" after a power cut. Runs as the powerwatch container.

A dead server cannot report its own death, so this works backwards: every 30
seconds it writes a heartbeat. After a boot it compares the kernel boot id with
the one in the heartbeat. A new boot id means the server went down:
  * Docker stopped this container first ("clean" flag saved) -> normal restart
  * no flag -> the machine just lost power, some time after the last heartbeat
  * the night-sleep marker is there -> power went out while it was suspended
An internet outage never reboots the server, so it never triggers this.

Optional HC_PING_URL (healthchecks.io): pinged every minute, so an outside
service can alert you while the power is still OUT.
"""
import json, os, pathlib, signal, sys, threading, time, urllib.request
from datetime import datetime
import discord_card

DIR = pathlib.Path(os.environ.get("POWER_DIR", "/state"))
STATE = DIR / "state.json"
ASLEEP = DIR / "asleep.json"   # written by night-sleepd.py before suspend, removed on wake
LOG = DIR / "power-outages.csv"
BEAT = 30


def boot_id():
    return pathlib.Path("/proc/sys/kernel/random/boot_id").read_text().strip()


def boot_time():
    for line in open("/proc/stat"):
        if line.startswith("btime"):
            return int(line.split()[1])


def load():
    try:
        return json.loads(STATE.read_text())
    except Exception:
        return {}


def save(state):
    DIR.mkdir(parents=True, exist_ok=True)
    tmp = STATE.with_suffix(".tmp")
    tmp.write_text(json.dumps(state))
    tmp.replace(STATE)


def when(t):
    return datetime.fromtimestamp(t).strftime("%a %d %b, %H:%M")


def dur(s):
    s = int(s)
    d, s = divmod(s, 86400)
    h, s = divmod(s, 3600)
    m = s // 60
    parts = [f"{d}d" if d else "", f"{h}h" if h else "", f"{m}m" if m or not (d or h) else ""]
    return " ".join(p for p in parts if p)


def power_message(down, up):
    return {"embeds": [{
        "icon": "bolt", "title": "Power is back",
        "description": "The server lost power and has booted back up.",
        "color": 0xFBB315,
        "fields": [
            {"name": "Power went out", "value": f"~{when(down)}", "inline": True},
            {"name": "Power came back", "value": when(up), "inline": True},
            {"name": "Down for", "value": f"**{dur(up - down)}**", "inline": True},
        ],
        "footer": {"text": "Time out is the last heartbeat, accurate to 30 seconds"},
    }]}


def asleep_message(since, up):
    return {"embeds": [{
        "icon": "bolt", "title": "Power went out while the server was asleep",
        "description": "The server was in night sleep, lost power, and has booted back up. "
                       "It was asleep, so the exact time the power went is unknown.",
        "color": 0xFBB315,
        "fields": [
            {"name": "Asleep since", "value": when(since), "inline": True},
            {"name": "Power came back", "value": when(up), "inline": True},
            {"name": "Power went out", "value": "somewhere in between", "inline": True},
        ],
    }]}


def restart_message(down, up):
    return {"embeds": [{
        "icon": "restart", "title": "Server restarted",
        "description": "A normal shutdown or reboot, not a power cut.",
        "color": 0x5865F2,
        "fields": [
            {"name": "Shut down", "value": when(down), "inline": True},
            {"name": "Back up", "value": when(up), "inline": True},
            {"name": "Down for", "value": dur(up - down), "inline": True},
        ],
    }]}


def send(url, msg):
    """Keep trying: after a power cut the router may take minutes to come back."""
    if not url:
        print("no webhook set:", msg["embeds"][0]["title"], flush=True)
        return
    wait = 10
    while True:
        try:
            req = discord_card.request(url, msg["embeds"])
            urllib.request.urlopen(req, timeout=10).close()
            print("sent:", msg["embeds"][0]["title"], flush=True)
            return
        except Exception as e:
            code = getattr(e, "code", None)
            print("not sent yet:", code or type(e).__name__, flush=True)
            if code and 400 <= code < 500 and code != 429:
                return
            time.sleep(wait)
            wait = min(wait * 2, 60)


def ping_forever(hc):
    """Tell healthchecks.io we are alive every minute. If these stop, it alerts Discord."""
    while True:
        try:
            req = urllib.request.Request(hc, headers={"User-Agent": "media-server-scripts"})
            urllib.request.urlopen(req, timeout=10).close()
        except Exception as e:
            print("healthchecks ping failed:", type(e).__name__, flush=True)
        time.sleep(60)


def main():
    url = os.environ.get("DISCORD_WEBHOOK_URL")
    state = load()
    now_boot, up = boot_id(), boot_time()

    # Work out what happened since the last run, at most once per boot.
    if state.get("boot") and state["boot"] != now_boot:
        down = state.get("beat", up)
        kind = "restart" if state.get("clean") else "power"
        try:
            asleep = json.loads(ASLEEP.read_text())
        except Exception:
            asleep = None
        # last heartbeat was right before night sleep -> the cut happened during sleep
        if kind == "power" and asleep and abs(down - asleep["since"]) <= 3 * BEAT + 120:
            kind, down = "asleep", asleep["since"]
        state["pending"] = {"kind": kind, "down": down, "up": up}
        if kind == "asleep":
            new = not LOG.exists()
            with open(LOG, "a") as f:
                if new:
                    f.write("power_lost,power_back,minutes\n")
                f.write(f"during night sleep (after {when(down)}),{when(up)},\n")
        if kind == "power":
            new = not LOG.exists()
            with open(LOG, "a") as f:
                if new:
                    f.write("power_lost,power_back,minutes\n")
                f.write(f"{when(down)},{when(up)},{(up - down) / 60:.1f}\n")
    state.update(boot=now_boot, beat=time.time(), clean=False)
    save(state)
    if ASLEEP.exists() and state.get("pending", {}).get("kind") in ("asleep", "power", "restart"):
        try:
            ASLEEP.unlink()      # a new boot ends any sleep; marker is stale now
        except OSError:
            pass

    def stop(*_):
        state.update(beat=time.time(), clean=True)
        save(state)
        sys.exit(0)

    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)

    # The alert is saved before sending, so it survives another cut mid-retry.
    lock = threading.Lock()

    def deliver(p):
        make = {"power": power_message, "asleep": asleep_message}.get(p["kind"], restart_message)
        send(url, make(p["down"], p["up"]))
        with lock:
            state.pop("pending", None)
            save(state)

    if state.get("pending"):
        threading.Thread(target=deliver, args=(state["pending"],), daemon=True).start()
    if os.environ.get("HC_PING_URL"):
        threading.Thread(target=ping_forever, args=(os.environ["HC_PING_URL"],), daemon=True).start()

    while True:
        with lock:
            state["beat"] = time.time()
            save(state)
        time.sleep(BEAT)


if __name__ == "__main__":
    main()
