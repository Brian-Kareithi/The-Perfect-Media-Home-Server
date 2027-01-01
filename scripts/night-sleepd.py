#!/usr/bin/env python3
"""OPTIONAL. Night sleep scheduler (runs as root: night-sleep.service, see install-night-sleep.sh).

Every 2 s it works out TONIGHT's sleep time:
    bedtime + any extension  (or an explicit "sleep at" request, or none if cancelled)
and then: Discord warning before -> wait while anyone has something open in
Jellyfin (playing or paused, no time limit) -> once nothing has been open for
a while -> suspend to RAM with an RTC alarm for the wake time. Still watching
30 min before the wake time: no sleep.

Bedtime, wake time, days, warning and viewer wait are set on the page's
Settings. Until you save some there: SLEEP_AT and WAKE_AT from .env, every day, 10 min, 10 min.

"Night" = wake time one day -> wake time the next (keyed by the evening's date),
so a cancel/extend only ever applies to the current night.

From .env: TZ, SLEEP_AT, WAKE_AT (starting values), JELLYFIN_API_KEY, NET_IFACE (Wake-on-LAN).
Control (written by the sleepctl container, the page on port 8797):
    STATE_DIR/night-sleep/control.json
      {"night": "YYYY-MM-DD", "skip": bool, "extend_min": int, "sleep_at": epoch|null}
Settings (written by sleepctl): STATE_DIR/night-sleep/settings.json
Restart request (sleepctl):     STATE_DIR/night-sleep/restart.json  {"at": epoch}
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

TZ = ZoneInfo(ENV.get("TZ") or "UTC")
DEFAULTS = {"enabled": True, "sleep": ENV.get("SLEEP_AT") or "23:00", "wake": ENV.get("WAKE_AT") or "07:30", "days": [0, 1, 2, 3, 4, 5, 6],
            "warn_min": 10,      # Discord notice this long before sleeping (0 = none)
            "idle_min": 10}      # sleep only when nothing was playing or paused for this long
CUTOFF = timedelta(minutes=30)   # this close to the wake time: don't sleep any more this night
POLL_S = 10                      # how often to ask Jellyfin near bedtime
POLL_DAY_S = 30                  # ... and the rest of the time (the page shows who is watching)
BOOT_SETTLE_S = 600              # after a night-time boot, wait this long

_st = os.stat(REPO)
UID, GID = _st.st_uid, _st.st_gid          # files go to the repo's owner, not root
HOME = pwd.getpwuid(UID).pw_dir
SD = f"{STATE_DIR}/night-sleep"
CONTROL, STATUS = f"{SD}/control.json", f"{SD}/status.json"
SETTINGS, RESTART, RESTARTED = f"{SD}/settings.json", f"{SD}/restart.json", f"{SD}/restarted.json"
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


def parse_hm(x):
    h, m = str(x).split(":")
    h, m = int(h), int(m)
    if not (0 <= h < 24 and 0 <= m < 60):
        raise ValueError(x)
    return h, m


def load_settings():
    """settings.json over the defaults. A container writes it: anything odd falls back."""
    raw, c = read_json(SETTINGS), dict(DEFAULTS)
    if not isinstance(raw, dict):
        return c
    c["enabled"] = raw.get("enabled", True) is not False
    try:
        a, b = parse_hm(raw.get("sleep", c["sleep"])), parse_hm(raw.get("wake", c["wake"]))
        if 60 <= (b[0] * 60 + b[1] - a[0] * 60 - a[1]) % 1440 <= 14 * 60:
            c["sleep"], c["wake"] = "%02d:%02d" % a, "%02d:%02d" % b
    except Exception:
        pass
    try:
        c["days"] = sorted({int(d) for d in raw["days"] if 0 <= int(d) <= 6})
    except Exception:
        pass
    for k, lo, hi in (("warn_min", 0, 60), ("idle_min", 2, 120)):
        try:
            c[k] = max(lo, min(hi, int(raw[k])))
        except Exception:
            pass
    return c


class Plan:
    """The settings, turned into times."""
    def __init__(self, cfg):
        self.cfg = cfg
        self.sleep, self.wake = parse_hm(cfg["sleep"]), parse_hm(cfg["wake"])
        self.warn_s, self.idle_s = cfg["warn_min"] * 60, cfg["idle_min"] * 60

    def night(self, t):
        """The evening date this moment belongs to (wake time -> wake time)."""
        return t.date() - timedelta(days=1) if (t.hour, t.minute) < self.wake else t.date()

    def bed(self, night):
        """Bedtime of that night; 00:30 means half past midnight after the evening."""
        return at(night + timedelta(days=1) if self.sleep < self.wake else night, self.sleep)

    def cutoff(self, night):
        return at(night + timedelta(days=1), self.wake) - CUTOFF

    def on(self, night):
        return self.cfg["enabled"] and night.weekday() in self.cfg["days"]


def jellyfin_viewers():
    """(playing, paused) sessions, or None if Jellyfin can't be asked."""
    key = ENV.get("JELLYFIN_API_KEY")
    if not key:
        return None
    try:
        req = urllib.request.Request("http://127.0.0.1:8096/Sessions",
                                     headers={"Authorization": f'MediaBrowser Token="{key}"'})
        s = json.load(urllib.request.urlopen(req, timeout=10))
        p = [bool((x.get("PlayState") or {}).get("IsPaused")) for x in s if x.get("NowPlayingItem")]
        return p.count(False), p.count(True)
    except Exception:
        return None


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


def do_restart(was_done):
    """Reboot, asked for on the Night sleep page."""
    log("restart requested")
    notify("[restart] Server is restarting (asked for on the Night sleep page). Back in a few minutes.", 3)
    write_json(RESTARTED, {"at": time.time(), "done": was_done})
    subprocess.run(["sync"])
    r = subprocess.run(["systemctl", "reboot"], capture_output=True, text=True)
    if r.returncode:
        os.remove(RESTARTED)
        log(f"restart failed: {r.stderr.strip()}")
        notify("[warn] Restart failed. Server stays on.")
        return
    time.sleep(600)                 # systemd stops us on the way down


def main():
    for d in (str(STATE_DIR), SD, os.path.dirname(MARK)):
        os.makedirs(d, exist_ok=True)
        os.chown(d, UID, GID)
    boot_t = time.time()
    slept_night = None              # don't sleep twice in one night (early wake = stay on)
    booted_at_night = None          # night key if this service started during the night window
    t0 = now()
    plan = Plan(load_settings())
    n0 = plan.night(t0)
    asked = read_json(RESTARTED)    # we rebooted because the Night sleep page asked for it
    if asked:
        os.remove(RESTARTED)
    asked = asked if time.time() - asked.get("at", 0) < 3600 else {}
    if plan.on(n0) and plan.bed(n0) - timedelta(seconds=max(plan.warn_s, 600)) <= t0 < plan.cutoff(n0):
        booted_at_night = n0
        uptime = float(open("/proc/uptime").read().split()[0])
        log(f"started during night hours (uptime {int(uptime)} s)")
        old = read_json(STATUS)
        if asked.get("done"):
            slept_night = n0      # it was staying on before the restart: keep that
        elif asked:
            pass                  # the normal warning follows
        elif uptime < 900:     # a real boot, e.g. power came back
            notify(f"[moon] Server came on during the night ({t0:%H:%M}), probably after a power cut. "
                   f"Going back to sleep in 10 minutes until {plan.cfg['wake']}. "
                   "To keep it on: open the Night sleep page (port 8797).", 30)
        elif old.get("night") == str(n0) and (old.get("state") == "done" or old.get("manual")):
            slept_night = n0      # already slept tonight, or a sleep time was asked for: a restart keeps that
        else:                # scheduler (re)started by hand at night
            notify(f"[moon] Night-sleep scheduler started: the server sleeps in 10 minutes "
                   f"(wakes at {plan.cfg['wake']}). Change it on the Night sleep page (port 8797).")

    warned_for = None               # target we already warned about
    viewers = (0, 0)                # (playing, paused) at the last look
    last_seen = None                # last time anything was playing or paused
    next_look = 0
    told = False                    # "someone is watching" already sent
    last_ctl = None
    grace = None                    # earliest sleep after a settings change
    state = None

    while True:
        t = now()
        req = read_json(RESTART)
        if os.path.exists(RESTART):
            os.remove(RESTART)          # remove first: a request can never cause a restart loop
            try:
                fresh = abs(time.time() - float(req.get("at", 0))) < 30
            except Exception:
                fresh = False
            if fresh:
                do_restart(state == "done")

        cfg = load_settings()
        if cfg != plan.cfg:
            old_night, plan = plan.night(t), Plan(cfg)
            new_night = plan.night(t)
            if state == "done" or new_night < old_night:
                slept_night = new_night     # already up for the day: new times count from tonight
            grace = t + timedelta(minutes=10)   # never drop off right after a change
            warned_for, told = None, False
            log(f"settings changed: {json.dumps(cfg)}")
            d = "every day" if len(cfg["days"]) == 7 else " ".join("Mon Tue Wed Thu Fri Sat Sun".split()[i] for i in cfg["days"])
            notify(f"[fix] Night sleep settings saved: sleeps {cfg['sleep']}, wakes {cfg['wake']}, {d}."
                   if cfg["enabled"] and cfg["days"] else "[fix] Night sleep is turned off. The server stays on every night.")
        night = plan.night(t)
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
                notify(f"[clock] Sleep moved to {(plan.bed(night) + timedelta(minutes=ctl['extend_min'])):%H:%M}.")
            warned_for = None
            told = False
        last_ctl = sig

        cutoff = plan.cutoff(night)
        manual = bool(ctl["sleep_at"])
        state, target = "scheduled", None

        if ctl["sleep_at"]:
            target = datetime.fromtimestamp(ctl["sleep_at"], TZ)
            if target < cutoff <= t:
                state, target = "done", None   # viewers kept it on until morning: too late to sleep
        elif ctl["skip"]:
            state = "cancelled"
        elif slept_night == night:
            state = "done"                      # already slept (woken early): stay on
        elif not plan.on(night):
            state = "off"                       # turned off, or not one of the chosen days
        else:
            target = plan.bed(night) + timedelta(minutes=ctl["extend_min"])
            if grace and plan.bed(night) < grace:
                target = max(target, grace)
            if booted_at_night == night:
                target = max(target, datetime.fromtimestamp(boot_t + BOOT_SETTLE_S, TZ))
            if t >= cutoff or target >= cutoff:
                state, target = "done", None   # too close to morning

        # wake at the next wake time that is at least 30 min after we'd go to sleep
        base_t = max(t, target) if target is not None else t
        wake = at(base_t.date(), plan.wake)
        while wake < base_t + timedelta(minutes=30):
            wake += timedelta(days=1)
        wake_ts = wake.timestamp()

        near = target is not None and (target - t).total_seconds() <= plan.idle_s
        if time.time() >= next_look:
            next_look = time.time() + (POLL_S if near else POLL_DAY_S)
            viewers = jellyfin_viewers() or (0, 0)
            if sum(viewers):
                last_seen = time.time()

        if target is None:
            last_seen, told = None, False
            write_status(state, None, wake_ts, ctl, viewers, None, night, plan)
            time.sleep(2)
            continue

        left = (target - t).total_seconds()
        if 0 < left <= plan.warn_s and warned_for != target:
            warned_for = target
            if booted_at_night == night and time.time() - boot_t < 60:
                pass                            # the "came on during the night" notice already said it
            else:
                notify(f"[moon] Server going to sleep in {max(1, round(left / 60))} minutes "
                       f"(wakes at {hm(wake_ts)}). To keep it on: open the Night sleep page (port 8797).")
        if left > 0:
            write_status(state, target, wake_ts, ctl, viewers, None, night, plan)
            time.sleep(2)
            continue

        # --- sleep time reached. Wait for viewers (also after a "sleep in N min" request)
        if last_seen is not None and time.time() - last_seen < plan.idle_s:
            if sum(viewers) and not told:
                told = True
                notify("[movie] Someone is watching Jellyfin: the server stays on and sleeps "
                       f"{plan.cfg['idle_min']} minutes after they stop. Pausing keeps it on.")
                log(f"Jellyfin: {viewers[0]} playing, {viewers[1]} paused, waiting")
            write_status("waiting", target, wake_ts, ctl, viewers,
                         None if sum(viewers) else last_seen + plan.idle_s, night, plan)
            time.sleep(2)
            continue

        # --- go to sleep
        write_status("asleep", target, wake_ts, ctl, (0, 0), None, night, plan)
        do_sleep(wake_ts, night)
        slept_night = night
        c = control_for(plan.night(now()))           # a manual request is used up once acted on
        if c.get("sleep_at"):
            c["sleep_at"] = None
            write_json(CONTROL, c)
        last_ctl = (c["night"], c["skip"], c["extend_min"], c["sleep_at"])
        warned_for, last_seen, told = None, None, False


def write_status(state, target, wake_ts, ctl, viewers, recheck, night, plan):
    write_json(STATUS, {
        "state": state,                         # scheduled | waiting | cancelled | done | off | asleep
        "night": str(night),
        "sleep_at": target.timestamp() if target else None,
        "base_sleep": plan.bed(night).timestamp(),
        "wake_at": wake_ts,
        "extend_min": ctl["extend_min"],
        "manual": bool(ctl["sleep_at"]),
        "watching": viewers[0],
        "paused": viewers[1],
        "settings": plan.cfg,
        "recheck_at": recheck,                  # waiting: sleeps at this time unless someone presses play
        "updated": time.time(),
        "sleep_hm": hm(target.timestamp()) if target else None,
        "wake_hm": hm(wake_ts),
        "base_hm": plan.cfg["sleep"],
    })


if __name__ == "__main__":
    main()
