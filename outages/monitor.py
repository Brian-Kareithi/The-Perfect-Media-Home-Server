#!/usr/bin/env python3
"""Watches the home internet connection. Runs as the outages container.

  * checks every 5 seconds whether 1.1.1.1 or 8.8.8.8 answers, and logs every change (times in UTC)
  * pings each address once a second and logs the packet loss per minute
  * sends a Discord card after each outage. While the internet is down Discord can't be reached,
    so the card goes out as soon as the connection is back
  * saves a PDF report for every finished day in STATE_DIR/outages/reports
  * serves the page on port 8099 (web.py)
"""
import os, queue, sys, threading, time
from datetime import datetime, timedelta, timezone

import web
sys.path.insert(0, "/scripts")
import discord_card

REPORTS = web.DATA / "reports"
SENT = web.DATA / ".last-alert"          # end of the last outage Discord accepted, so a restart loses nothing
LABEL = {k: l for k, l, _ in web.BANDS}
LOOK = {"excellent": ("ok", 0x0AAC23), "acceptable": ("wait", 0xFBB315), "poor": ("warn", 0xF18A59), "unacceptable": ("ban", 0xDC3C3D)}


def watch_connection():
    """Log a line when the connection goes down or comes back, and one at every start."""
    before = None
    while True:
        try:
            state = "UP" if web.probe("1.1.1.1", 1, timeout=2) or web.probe("8.8.8.8", 1, timeout=2) else "DOWN"
            if state != before:
                new = not web.LOG.exists()
                with open(web.LOG, "a") as f:
                    f.write(("time,status\n" if new else "") + f"{datetime.now(timezone.utc):{web.FMT}},{state}\n")
                before = state
        except Exception as e:
            print("connection check error:", repr(e), flush=True)
        time.sleep(5)


def watch_loss(key, host, lock):
    """Ping one address every second and log a line per minute."""
    while True:
        try:
            start = time.time()
            ms = web.probe(host, 60, interval=1.0)
            web.LOSS_DIR.mkdir(parents=True, exist_ok=True)
            line = f"{start:.0f},{key},60,{len(ms)},{sum(ms) / len(ms) if ms else 0:.1f},{max(ms, default=0):.1f}\n"
            with lock, open(web.LOSS_DIR / f"{web.local(start):%Y-%m-%d}.csv", "a") as f:
                f.write(line)
        except Exception as e:
            print("packet loss error:", key, repr(e), flush=True)
            time.sleep(30)


def severity(secs):
    if secs < 60:
        return "Brief outage", "excellent"
    if secs < 300:
        return "Short outage", "acceptable"
    if secs < 900:
        return "Long outage", "poor"
    return "Major outage", "unacceptable"


def card(start, end, outs, first):
    title, level = severity(end - start)
    icon, color = LOOK[level]
    day0 = web.local(end).replace(hour=0, minute=0, second=0, microsecond=0)
    # Today's figures as they stood when this outage ended, and just before it.
    after = web.day_stats(day0, [o for o in outs if o[0] <= start], first, end)
    before = web.day_stats(day0, [o for o in outs if o[0] < start], first, end)
    rating = after["rating"] or "excellent"
    text = "The internet is back."
    if rating in ("poor", "unacceptable") and rating != before["rating"]:
        text += f"\n**Today has dropped to {LABEL[rating]}.**"
    return {
        "icon": icon, "color": color, "title": f"{title} · {web.dur(end - start)}", "description": text,
        "fields": [
            {"name": "Went down", "value": f"<t:{int(start)}:T>", "inline": True},
            {"name": "Came back", "value": f"<t:{int(end)}:T>", "inline": True},
            {"name": "Date", "value": web.local(start).strftime("%a %d %b"), "inline": True},
            {"name": "Today so far", "value": f"**{LABEL[rating]}** · {web.pct(after['uptime'])} uptime · "
             f"{after['count']} drop{'' if after['count'] == 1 else 's'} · {web.dur(after['down'])} offline"},
        ],
    }


def mark(end):
    tmp = SENT.with_suffix(".tmp")
    tmp.write_text(repr(end))
    tmp.replace(SENT)


def last_handled(ended):
    """Where to resume. Catches up on missed outages, but no further back than a day."""
    try:
        return max(float(SENT.read_text()), time.time() - 86400)
    except (OSError, ValueError):
        done = ended[-1][1] if ended else 0      # first run: don't replay old outages
        mark(done)
        return done


def sender(q, url):
    while True:
        end, embed = q.get()
        wait = 10
        while url:
            try:
                discord_card.post(url, [embed], timeout=10)
                break
            except Exception as e:
                code = getattr(e, "code", None)
                print("alert not sent:", code or type(e).__name__, flush=True)
                if code and 400 <= code < 500 and code != 429:
                    break                        # retrying a rejected request cannot succeed
                time.sleep(wait)
                wait = min(wait * 2, 60)
        print("outage:", embed["title"], flush=True)
        mark(end)


def save_reports(rows, now):
    """One PDF per finished day. Existing files are never overwritten."""
    REPORTS.mkdir(parents=True, exist_ok=True)
    day = web.local(rows[0][0]).date()
    today = web.local(now - 300).date()          # wait 5 minutes after midnight
    while day < today:
        path = REPORTS / f"outage-report-{day}.pdf"
        if not path.exists() and (data := web.report(str(day), now)):
            tmp = path.with_suffix(".tmp")
            tmp.write_bytes(data)
            tmp.replace(path)
        day += timedelta(days=1)


def watch_log():
    q = queue.Queue()
    threading.Thread(target=sender, args=(q, os.environ.get("DISCORD_WEBHOOK_URL")), daemon=True).start()
    done = None                                  # end of the latest outage already handled
    while True:
        try:
            rows = web.load()
            if rows:
                outs = web.get_outages(rows)
                ended = [(a, b) for a, b in outs if b is not None]
                if done is None:
                    done = last_handled(ended)
                for a, b in ended:
                    if b > done:
                        q.put((b, card(a, b, outs, rows[0][0])))
                        done = b
                save_reports(rows, time.time())
        except Exception as e:
            print("error:", repr(e), flush=True)
        time.sleep(5)


if __name__ == "__main__":
    lock = threading.Lock()
    for target, args in [(watch_connection, ()), (watch_log, ())] + [(watch_loss, (k, h, lock)) for k, _, h in web.TARGETS]:
        threading.Thread(target=target, args=args, daemon=True).start()
    web.serve()
