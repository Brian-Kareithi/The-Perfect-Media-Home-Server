#!/usr/bin/env python3
"""OPTIONAL. Night sleep scheduler (runs as root: night-sleep.service, see install-night-sleep.sh).

Every 2 s it works out TONIGHT's sleep time:
    SLEEP_AT + any extension    (or an explicit "sleep in N min" request, or none if cancelled)
and then: Discord warning 10 min before -> if someone is watching Jellyfin,
re-check every 20 min, max 2 h -> suspend to RAM with an RTC alarm for WAKE_AT.

"Night" = WAKE_AT one day -> WAKE_AT the next (keyed by the first date), so a
cancel/extend only ever applies to the current night.

Settings in .env: TZ, SLEEP_AT, WAKE_AT, JELLYFIN_API_KEY, NET_IFACE (Wake-on-LAN).
Control (written by the sleepctl container, the page on port 8797):
    STATE_DIR/night-sleep/control.json
      {"night": "YYYY-MM-DD", "skip": bool, "extend_min": int, "sleep_at": epoch|null}
Status (read by sleepctl):  STATE_DIR/night-sleep/status.json
Also honoured: touch ~/.night-sleep-skip  (= cancel tonight)

A boot during the night (power came back) -> sleep again 10 min after boot.
An early wake (power button) -> stays on until the next night.
Log: STATE_DIR/night-sleep.log
"""
import json, os, pwd, subprocess, time, urllib.request
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo
from common import ENV, REPO, STATE_DIR, discord


def hhmm(text):
    h, m = text.split(":")
    return int(h), int(m)


TZ = ZoneInfo(ENV.get("TZ") or "UTC")
SLEEP_AT = hhmm(ENV.get("SLEEP_AT") or "23:00")
WAKE_AT = hhmm(ENV.get("WAKE_AT") or "07:30")
MORNING_S = 1800                 # booting/awake this close to WAKE_AT: don't sleep any more this night
WARN_S = 600                     # warn this long before sleeping
WATCH_STEP_S = 20 * 60           # someone watching: check again every 20 min ...
WATCH_MAX_S = 2 * 3600           # ... for at most 2 h, then sleep anyway
BOOT_SETTLE_S = 600              # after a night-time boot, wait this long

_st = os.stat(REPO)
UID, GID = _st.st_uid, _st.st_gid          # files go to the repo's owner, not root
HOME = pwd.getpwuid(UID).pw_dir
SD = f"{STATE_DIR}/night-sleep"
CONTROL, STATUS = f"{SD}/control.json", f"{SD}/status.json"
SKIPFILE = f"{HOME}/.night-sleep-skip"
LOG = f"{STATE_DIR}/night-sleep.log"
MARK = f"{STATE_DIR}/power/asleep.json"    # tells powerwatch we are asleep
IFACE = ENV.get("NET_IFACE")


def now():
    return datetime.now(TZ)


def log(msg):
    with open(LOG, "a") as f:
        f.write(f"{now():%F %T} {msg}\n")
    os.chown(LOG, UID, GID)


def hm(ts):
    return datetime.fromtimestamp(ts, TZ).strftime("%H:%M")


def notify(text, tries=6):
    try:
        discord(text, tries=tries, wait=5)
    except Exception:
        log(f"could not send: {text}")


def write_json(path, data):
    tmp = path + ".tmp"
    with open(tmp, "w") as f:
        json.dump(data, f)
    os.chown(tmp, UID, GID)
    os.replace(tmp, path)


def read_json(path):
    try:
        with open(path) as f:
            return json.load(f)
    except Exception:
        return {}


def at(day, hhmm):
    return datetime(day.year, day.month, day.day, hhmm[0], hhmm[1], tzinfo=TZ)


def bedtime(night):
    """The normal sleep time of a night. SLEEP_AT may be after midnight, e.g. 00:30."""
    return at(night + timedelta(days=1) if SLEEP_AT < WAKE_AT else night, SLEEP_AT)


def cutoff_of(night):
    return at(night + timedelta(days=1), WAKE_AT) - timedelta(seconds=MORNING_S)


def night_key(t):
    """The date this night belongs to (WAKE_AT -> WAKE_AT)."""
    d = t.date()
    if (t.hour, t.minute) < WAKE_AT:
        d -= timedelta(days=1)
    return d


def jellyfin_playing():
    key = ENV.get("JELLYFIN_API_KEY")
    if not key:
        return 0
    try:
        req = urllib.request.Request("http://127.0.0.1:8096/Sessions",
                                     headers={"Authorization": f'MediaBrowser Token="{key}"'})
        s = json.load(urllib.request.urlopen(req, timeout=10))
        return sum(1 for x in s if x.get("NowPlayingItem") and not (x.get("PlayState") or {}).get("IsPaused"))
    except Exception:
        return 0


def control_for(night):
    c = read_json(CONTROL)
    if c.get("night") != str(night):
        c = {"night": str(night), "skip": False, "extend_min": 0, "sleep_at": None}
    # sanitise: this file is written by a container
    c["skip"] = bool(c.get("skip"))
    try:
        c["extend_min"] = max(0, min(int(c.get("extend_min") or 0), 8 * 60))
    except Exception:
        c["extend_min"] = 0
    try:
        c["sleep_at"] = float(c["sleep_at"]) if c.get("sleep_at") else None
    except Exception:
        c["sleep_at"] = None
    return c


def do_sleep(wake_ts, night):
    notify(f"[moon] Server is going to sleep now. Back at {hm(wake_ts)}.", 3)
    log(f"sleeping, wake at {datetime.fromtimestamp(wake_ts, TZ):%F %T}")
    if IFACE:                       # allow Wake-on-LAN (magic packet) as a manual way to wake it
        try:
            subprocess.run(["ethtool", "-s", IFACE, "wol", "g"], capture_output=True)
            with open(f"/sys/class/net/{IFACE}/device/power/wakeup", "w") as f:
                f.write("enabled")
        except OSError as e:
            log(f"Wake-on-LAN not set: {e}")
    write_json(MARK, {"since": int(time.time()), "wake": int(wake_ts)})
    subprocess.run(["sync"])
    r = subprocess.run(["rtcwake", "-m", "mem", "-t", str(int(wake_ts))], capture_output=True, text=True)
    try:
        os.remove(MARK)
    except OSError:
        pass
    if r.returncode:
        log(f"rtcwake failed: {r.stderr.strip()}")
        notify("[warn] Night sleep failed (suspend did not work). Server stays on.")
        return
    early = wake_ts - time.time()
    log("woke up " + (f"{int(early // 60)} min early" if early > 120 else "on schedule"))
    for _ in range(60):
        if subprocess.run(["ping", "-c1", "-W2", "1.1.1.1"], capture_output=True).returncode == 0:
            break
        time.sleep(2)
    if early > 120:
        notify(f"[sun] Server woken early at {now():%H:%M}. It stays on until tonight.", 30)
    else:
        notify("[sun] Server is awake. Jellyfin, downloads and everything else are back.", 30)


def main():
    for d in (str(STATE_DIR), SD, os.path.dirname(MARK)):
        os.makedirs(d, exist_ok=True)
        os.chown(d, UID, GID)
    boot_t = time.time()
    booted_at_night = None          # night key if this service started during the night window
    t0 = now()
    n0 = night_key(t0)
    if bedtime(n0) - timedelta(seconds=WARN_S) <= t0 < cutoff_of(n0):
        booted_at_night = n0
        uptime = float(open("/proc/uptime").read().split()[0])
        log(f"started during night hours (uptime {int(uptime)} s)")
        if uptime < 900:     # a real boot, e.g. power came back
            notify(f"[moon] Server came on during the night ({t0:%H:%M}), probably after a power cut. "
                   f"Going back to sleep in 10 minutes until {WAKE_AT[0]:02d}:{WAKE_AT[1]:02d}. "
                   "To keep it on: open the Night sleep page (port 8797).", 30)
        else:                # scheduler (re)started by hand at night
            notify(f"[moon] Night-sleep scheduler started: the server sleeps in 10 minutes "
                   f"(wakes at {WAKE_AT[0]:02d}:{WAKE_AT[1]:02d}). Change it on the Night sleep page (port 8797).")

    slept_night = None              # don't sleep twice in one night (early wake = stay on)
    warned_for = None               # target we already warned about
    watch_since = None              # first time we saw someone watching at sleep time
    watch_next = 0
    last_ctl = None

    while True:
        t = now()
        night = night_key(t)
        ctl = control_for(night)
        if os.path.exists(SKIPFILE):
            os.remove(SKIPFILE)
            ctl.update(skip=True, sleep_at=None)
            write_json(CONTROL, ctl)

        # announce dashboard changes once
        sig = (ctl["night"], ctl["skip"], ctl["extend_min"], ctl["sleep_at"])
        if last_ctl is not None and sig != last_ctl and sig[0] == last_ctl[0]:
            if ctl["skip"] and not last_ctl[1]:
                notify("[sun] Night sleep cancelled for tonight, server stays on.")
            elif ctl["sleep_at"] and ctl["sleep_at"] != last_ctl[3]:
                notify(f"[moon] Sleep requested: server sleeps at {hm(ctl['sleep_at'])}.")
            elif not ctl["skip"] and last_ctl[1]:
                notify("[moon] Night sleep is back on for tonight.")
            elif ctl["extend_min"] != last_ctl[2]:
                notify(f"[clock] Sleep moved to {(bedtime(night) + timedelta(minutes=ctl['extend_min'])):%H:%M}.")
            warned_for = None
            watch_since = None
        last_ctl = sig

        cutoff = cutoff_of(night)
        manual = bool(ctl["sleep_at"])
        state, target = "scheduled", None

        if ctl["sleep_at"]:
            target = datetime.fromtimestamp(ctl["sleep_at"], TZ)
        elif ctl["skip"]:
            state = "cancelled"
        elif slept_night == night:
            state = "done"                      # already slept (woken early): stay on
        else:
            target = bedtime(night) + timedelta(minutes=ctl["extend_min"])
            if booted_at_night == night:
                target = max(target, datetime.fromtimestamp(boot_t + BOOT_SETTLE_S, TZ))
            if t >= cutoff:
                state, target = "done", None   # too close to morning

        # wake at the next WAKE_AT that is at least 30 min after we'd go to sleep
        base_t = max(t, target) if target is not None else t
        wake = at(base_t.date(), WAKE_AT)
        while wake < base_t + timedelta(minutes=30):
            wake += timedelta(days=1)
        wake_ts = wake.timestamp()
        watching = 0

        if target is None:
            watch_since = None
            write_status(state, None, wake_ts, ctl, 0, None, night)
            time.sleep(2)
            continue

        left = (target - t).total_seconds()
        if 0 < left <= WARN_S and warned_for != target:
            warned_for = target
            if booted_at_night == night and time.time() - boot_t < 60:
                pass                            # the "came on during the night" notice already said it
            else:
                notify(f"[moon] Server going to sleep in {max(1, round(left / 60))} minutes "
                       f"(wakes at {hm(wake_ts)}). To keep it on: open the Night sleep page (port 8797).")
        if left > 0:
            watch_since = None
            write_status(state, target, wake_ts, ctl, 0, None, night)
            time.sleep(2)
            continue

        # --- sleep time reached. Someone watching? (not for a manual "sleep now" request)
        if not manual:
            if watch_since is None:
                watching = jellyfin_playing()
                if watching:
                    watch_since, watch_next = time.time(), time.time() + WATCH_STEP_S
                    notify("[movie] Someone is watching Jellyfin: sleep postponed "
                           "(checking every 20 min, max 2 hours).")
                    log(f"Jellyfin: {watching} playing, waiting")
            if watch_since is not None and time.time() - watch_since < WATCH_MAX_S:
                if time.time() < watch_next:
                    write_status("waiting", target, wake_ts, ctl, 1, watch_next, night)
                    time.sleep(2)
                    continue
                watching = jellyfin_playing()          # the 20-minute re-check
                if watching:
                    watch_next = min(time.time() + WATCH_STEP_S, watch_since + WATCH_MAX_S)
                    log(f"Jellyfin: still {watching} playing")
                    write_status("waiting", target, wake_ts, ctl, watching, watch_next, night)
                    time.sleep(2)
                    continue
            elif watch_since is not None:
                log("waited 2 h for Jellyfin, sleeping anyway")

        # --- go to sleep
        write_status("asleep", target, wake_ts, ctl, 0, None, night)
        do_sleep(wake_ts, night)
        slept_night = night
        c = control_for(night_key(now()))           # a manual request is used up once acted on
        if c.get("sleep_at"):
            c["sleep_at"] = None
            write_json(CONTROL, c)
        last_ctl = (c["night"], c["skip"], c["extend_min"], c["sleep_at"])
        warned_for, watch_since = None, None


def write_status(state, target, wake_ts, ctl, watching, recheck, night):
    write_json(STATUS, {
        "state": state,                         # scheduled | waiting | cancelled | done | asleep
        "night": str(night),
        "sleep_at": target.timestamp() if target else None,
        "base_sleep": bedtime(night).timestamp(),
        "wake_at": wake_ts,
        "extend_min": ctl["extend_min"],
        "manual": bool(ctl["sleep_at"]),
        "watching": watching,
        "recheck_at": recheck,
        "updated": time.time(),
        "sleep_hm": hm(target.timestamp()) if target else None,
        "wake_hm": hm(wake_ts),
        "base_hm": f"{SLEEP_AT[0]:02d}:{SLEEP_AT[1]:02d}",
    })


if __name__ == "__main__":
    main()
