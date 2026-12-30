#!/usr/bin/env python3
"""The Internet Outages page: numbers, packet loss and PDF reports. monitor.py measures and starts this."""
import csv, hashlib, json, os, select, socket, struct, textwrap, threading, time
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse
from zoneinfo import ZoneInfo

HERE = Path(__file__).resolve().parent
DATA = Path(os.environ.get("DATA_DIR", "/data"))
LOG = DATA / "internet-outages.csv"
PORT = 8099
FMT = "%Y-%m-%d %H:%M:%S"
# Times in the CSV are UTC; everything shown to people uses TZ from .env.
TZ = ZoneInfo(os.environ.get("TZ") or "UTC")

# Daily uptime ratings, best first: (key, label, minimum uptime %)
BANDS = [
    ("excellent", "Excellent", 99.9),      # up to 1m 26s offline in a day
    ("acceptable", "Acceptable", 99.5),    # up to 7m 12s
    ("poor", "Poor", 99.0),                # up to 14m 24s
    ("unacceptable", "Unacceptable", 0.0),
]


def rate(uptime):
    return next(k for k, _, low in BANDS if uptime >= low - 1e-9)


def local(ts):
    return datetime.fromtimestamp(ts, TZ)


def load():
    rows = []
    try:
        with open(LOG) as f:
            for r in csv.DictReader(f):
                try:
                    rows.append((datetime.strptime(r["time"].strip(), FMT).replace(tzinfo=timezone.utc).timestamp(), r["status"].strip()))
                except Exception:
                    pass
    except FileNotFoundError:
        pass
    return rows


def get_outages(rows):
    out, start = [], None
    for t, s in rows:
        if s == "DOWN" and start is None:
            start = t
        elif s == "UP" and start is not None:
            out.append((start, t))
            start = None
    if start is not None:
        out.append((start, None))
    return out


def day_stats(day0, outs, first, now):
    """Stats for the day starting at datetime day0."""
    d0 = day0.timestamp()
    d1 = (day0 + timedelta(days=1)).timestamp()      # 23 or 25 hours when the clocks change
    lo, hi = max(d0, first), min(d1, now)
    tracked = hi > lo
    segs = [(max(a, lo), min(b or now, hi)) for a, b in outs if (b or now) > lo and a < hi]
    down = sum(b - a for a, b in segs)
    # The 1h floor stops one blip just after midnight rating the whole day as bad.
    uptime = max(0.0, 100 * (1 - down / max(hi - lo, 3600))) if tracked else None
    return {
        "date": day0.strftime("%Y-%m-%d"), "label": day0.strftime("%a %d %b"),
        "d0": d0, "d1": d1, "tracked": tracked, "span": max(hi - lo, 0),
        "down": down, "count": len(segs),
        "uptime": uptime, "rating": rate(uptime) if tracked else None,
    }


def build():
    now = datetime.now().timestamp()
    rows = load()
    outs = get_outages(rows)
    first = rows[0][0] if rows else now
    end = lambda b: b or now

    def window(days):
        since = max(now - days * 86400, first)
        span = max(now - since, 1)
        segs = [(max(a, since), end(b)) for a, b in outs if end(b) > since]
        down = sum(b - a for a, b in segs)
        return {"count": len(segs), "down": down, "uptime": max(0.0, 100 * (1 - down / span))}

    down_now = bool(outs) and outs[-1][1] is None
    since = outs[-1][0] if down_now else (outs[-1][1] if outs else first)

    today = local(now).replace(hour=0, minute=0, second=0, microsecond=0)
    n = (today.date() - local(first).date()).days + 1 if rows else 0
    all_days = [day_stats(today - timedelta(days=i), outs, first, now) for i in range(n - 1, -1, -1)]
    last30 = [day_stats(today - timedelta(days=i), outs, first, now) for i in range(29, -1, -1)]

    log = [{
        "n": i,
        "date": local(a).strftime("%a %d %b %Y"),
        "start": local(a).strftime("%H:%M:%S"),
        "end": local(b).strftime("%H:%M:%S") if b else None,
        "dur": end(b) - a,
        "startTs": a,
        "endTs": b,
    } for i, (a, b) in enumerate(outs, 1)][::-1]

    return {
        "now": now,
        "tz": TZ.key,
        "nowStr": local(now).strftime("%H:%M:%S"),
        "hasData": bool(rows),
        "first": local(first).strftime("%d %b %Y, %H:%M") if rows else "not started",
        "firstTs": first,
        "state": "DOWN" if down_now else "UP",
        "sinceTs": since,
        "w1": window(1), "w7": window(7), "w30": window(30),
        "days": last30,          # used by the Homepage popup
        "allDays": all_days,
        "bands": [{"key": k, "label": l, "min": m} for k, l, m in BANDS],
        "log": log, "total": len(log),
        "longest": max(log, key=lambda x: x["dur"]) if log else None,
    }


# ---------------------------------------------------------------- packet loss
# monitor.py pings each target once a second and logs one line per target per minute.
LOSS_DIR = DATA / "loss"
ROUTER = os.environ.get("ROUTER_ADDRESS", "").strip()      # optional: tells a home fault from a provider fault
TARGETS = ([("router", "Your router", ROUTER)] if ROUTER else []) + [("cloudflare", "Cloudflare", "1.1.1.1"), ("google", "Google", "8.8.8.8")]
# Loss ratings, best first: (key, label, highest loss %)
LOSS_BANDS = [("excellent", "Excellent", 0.5), ("acceptable", "Acceptable", 2.0),
              ("poor", "Poor", 5.0), ("unacceptable", "Unacceptable", 100.0)]


def probe(host, count, interval=0.2, timeout=1.0):
    """Send count pings; return the reply times in ms (lost packets are simply absent)."""
    sent, got = {}, {}
    start, n = time.monotonic(), 0
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM, socket.IPPROTO_ICMP) as s:
        while True:
            t = time.monotonic()
            if n < count and t >= start + n * interval:
                try:  # the kernel fills in the identifier and checksum
                    s.sendto(struct.pack("!BBHHH", 8, 0, 0, 0, n) + b"netalert-loss-probe", (host, 0))
                except OSError:
                    pass  # no route: counts as lost
                sent[n] = t
                n += 1
                continue
            until = start + n * interval if n < count else sent[count - 1] + timeout
            if n >= count and (t >= until or len(got) == count):
                break
            if select.select([s], [], [], max(0, until - t))[0]:
                try:
                    data = s.recv(1024)
                except OSError:
                    continue
                if len(data) >= 8 and data[0] == 0:
                    seq = struct.unpack("!H", data[6:8])[0]
                    if seq in sent and seq not in got:
                        ms = (time.monotonic() - sent[seq]) * 1000
                        if ms <= timeout * 1000:
                            got[seq] = ms
    return [got[k] for k in sorted(got)]


def loss_rate(loss):
    return next(k for k, _, high in LOSS_BANDS if loss <= high + 1e-9)


def tally(rows):
    """rows: (sent, received, average ms, worst ms)"""
    sent = sum(r[0] for r in rows)
    got = sum(r[1] for r in rows)
    if not sent:
        return None
    loss = 100 * (sent - got) / sent
    return {"sent": sent, "lost": sent - got, "loss": loss, "rating": loss_rate(loss),
            "avg": sum(r[1] * r[2] for r in rows) / got if got else None,
            "max": max((r[3] for r in rows if r[1]), default=None)}


_loss_cache = {}


def loss_day(date):
    """[(timestamp, target, sent, received, avg, max)] for one day."""
    path = os.path.join(LOSS_DIR, f"{date}.csv")
    try:
        st = os.stat(path)
        key = (st.st_mtime_ns, st.st_size)
        if _loss_cache.get(path, (None,))[0] != key:
            rows = []
            with open(path) as f:
                for line in f:
                    try:
                        t, name, sent, got, avg, worst = line.strip().split(",")
                        rows.append((float(t), name, int(sent), int(got), float(avg), float(worst)))
                    except ValueError:
                        pass
            _loss_cache[path] = (key, rows)
        return _loss_cache[path][1]
    except OSError:
        return []


def verdict(stats):
    """Plain-language reading of where the loss is."""
    r, c, g = (stats.get(k) for k in ("router", "cloudflare", "google"))
    far = [x for x in (c, g) if x]
    if not far:
        return "none", "No packet loss measurements for this period."
    bad = [x for x in far if x["loss"] > 2]
    if r and r["loss"] > 2:
        return r["rating"], "Packets are being lost before they leave home: check the router, cable or Wi-Fi."
    if len(bad) == 2:
        worst = max(bad, key=lambda x: x["loss"])
        if not r:
            return worst["rating"], "Both internet tests lose packets. Set ROUTER_ADDRESS in .env to see whether the fault is at home or beyond your router."
        return worst["rating"], "The router answers cleanly but both internet tests lose packets: the fault is beyond your router, most likely the provider."
    if bad:
        name = "Cloudflare" if bad[0] is c else "Google"
        return "poor", f"Only {name} is losing packets. That points to the route to {name}, not your whole connection."
    return max(far, key=lambda x: x["loss"])["rating"], "No significant packet loss."


def loss_report(first, last, now=None):
    """Packet loss between two dates: 15-minute slots for one day, whole days for a range."""
    now = now or datetime.now().timestamp()
    try:
        a = datetime.strptime(first, "%Y-%m-%d").replace(tzinfo=TZ)
        b = datetime.strptime(last, "%Y-%m-%d").replace(tzinfo=TZ)
    except ValueError:
        today = local(now).strftime("%Y-%m-%d")
        return loss_report(today, today, now)
    a = max(a, b - timedelta(days=89))
    dates = [(a + timedelta(days=i)).strftime("%Y-%m-%d") for i in range((b - a).days + 1)]
    single = len(dates) == 1
    rows = [r for d in dates for r in loss_day(d)]
    names = [k for k, _, _ in TARGETS]
    slots = ([a.timestamp() + i * 900 for i in range(96)] if single
             else [(a + timedelta(days=i)).timestamp() for i in range(len(dates))])
    width = 900 if single else 86400
    slot = lambda t: int((t - a.timestamp()) // 900) if single else (local(t).date() - a.date()).days
    groups = {}
    for t, name, *v in rows:
        groups.setdefault((name, slot(t)), []).append(v)
    totals = {k: tally([r[2:] for r in rows if r[1] == k]) for k in names}
    level, text = verdict(totals)
    today = local(now).strftime("%Y-%m-%d")
    recent = [r for r in loss_day(today) if r[0] >= now - 360]
    return {
        "single": single, "slots": slots, "width": width,
        "targets": [{"key": k, "label": label, "host": host, "total": totals[k],
                     "recent": tally([r[2:] for r in recent if r[1] == k]),
                     "series": [tally(groups.get((k, i), [])) for i in range(len(slots))]}
                    for k, label, host in TARGETS],
        "level": level, "verdict": text,
        "live": bool(recent) and now - max(r[0] for r in recent) < 200,
        "bands": [{"key": k, "label": l, "max": m} for k, l, m in LOSS_BANDS],
    }


_testing = threading.Lock()


def loss_test(count=50):
    """On-demand check: all targets at once, about 11 seconds."""
    results = {}

    def run(key, host):
        results[key] = probe(host, count)

    threads = [threading.Thread(target=run, args=(k, h)) for k, _, h in TARGETS]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    out, stats = [], {}
    for key, label, host in TARGETS:
        ms = results.get(key, [])
        s = tally([(count, len(ms), sum(ms) / len(ms) if ms else 0, max(ms, default=0))])
        s["jitter"] = sum(abs(x - y) for x, y in zip(ms, ms[1:])) / (len(ms) - 1) if len(ms) > 1 else None
        stats[key] = s
        out.append(dict(s, key=key, label=label, host=host))
    level, text = verdict(stats)
    return {"at": local(time.time()).strftime("%H:%M:%S"), "results": out, "level": level, "verdict": text}


# ---------------------------------------------------------------- PDF report
# Written by hand so it needs nothing beyond the Python standard library.
RGB = {"excellent": "0.04 0.58 0.14", "acceptable": "0.68 0.47 0", "poor": "0.82 0.35 0.12", "unacceptable": "0.76 0.16 0.17"}
INK, GREY = "0.10 0.11 0.12", "0.38 0.40 0.43"


class PDF:
    W, H, M = 595, 842, 48

    def __init__(self):
        self.pages = []
        self.new_page()

    def new_page(self):
        self.ops = []
        self.pages.append(self.ops)
        self.y = self.M

    def need(self, h):
        if self.y + h <= self.H - self.M - 20:
            return False
        self.new_page()
        return True

    def text(self, x, y, s, size=9.5, font="F1", color=INK):
        s = str(s).replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
        self.ops.append(f"BT /{font} {size} Tf {color} rg {x:.2f} {self.H - y:.2f} Td ({s}) Tj ET")

    def rect(self, x, y, w, h, color):
        self.ops.append(f"{color} rg {x:.2f} {self.H - y - h:.2f} {w:.2f} {h:.2f} re f")

    def line(self, text, size=9.5, font="F1", color=INK, gap=5):
        self.need(size + gap)
        self.y += size
        self.text(self.M, self.y, text, size, font, color)
        self.y += gap

    def para(self, text, **kw):
        for part in textwrap.wrap(text, 102):
            self.line(part, **kw)

    def heading(self, text):
        self.need(60)
        self.y += 12
        self.line(text, 12, "F2", gap=8)

    def table(self, cols, rows):
        """cols: [(title, x offset)]"""
        def head():
            self.y += 9
            for title, x in cols:
                self.text(self.M + x, self.y, title, 8.5, "F2", GREY)
            self.y += 6
            self.rect(self.M, self.y, self.W - 2 * self.M, 0.8, "0.70 0.70 0.70")
            self.y += 2
        self.need(48)
        head()
        for row in rows:
            if self.need(18):
                head()
            self.y += 12
            for (_, x), cell in zip(cols, row):
                self.text(self.M + x, self.y, cell)
            self.y += 5
            self.rect(self.M, self.y, self.W - 2 * self.M, 0.4, "0.88 0.88 0.88")

    def output(self, footer):
        n = len(self.pages)
        for i, ops in enumerate(self.pages, 1):
            self.ops = ops
            self.text(self.M, self.H - 28, f"{footer}    Page {i} of {n}", 7.5, color=GREY)
        objs = ["<< /Type /Catalog /Pages 2 0 R >>", None]
        objs += [f"<< /Type /Font /Subtype /Type1 /BaseFont /{f} /Encoding /WinAnsiEncoding >>"
                 for f in ("Helvetica", "Helvetica-Bold", "Courier")]
        res = "<< /Font << /F1 3 0 R /F2 4 0 R /F3 5 0 R >> >>"
        kids = []
        for ops in self.pages:
            data = "\n".join(ops).encode("cp1252", "replace")
            kids.append(f"{len(objs) + 1} 0 R")
            objs.append(f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 {self.W} {self.H}] /Resources {res} /Contents {len(objs) + 2} 0 R >>")
            objs.append(b"<< /Length %d >>\nstream\n" % len(data) + data + b"\nendstream")
        objs[1] = f"<< /Type /Pages /Kids [{' '.join(kids)}] /Count {n} >>"
        out, offs = bytearray(b"%PDF-1.4\n"), []
        for i, o in enumerate(objs, 1):
            offs.append(len(out))
            out += b"%d 0 obj\n" % i + (o if isinstance(o, bytes) else o.encode()) + b"\nendobj\n"
        xref = len(out)
        out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objs) + 1)
        out += b"".join(b"%010d 00000 n \n" % o for o in offs)
        out += b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(objs) + 1, xref)
        return bytes(out)


def dur(s):
    s = int(round(s))
    h, m, s = s // 3600, s % 3600 // 60, s % 60
    return f"{h}h {m}m {s}s" if h else f"{m}m {s}s" if m else f"{s}s"


def pct(u):
    # round down, so a value never displays as meeting a threshold it missed
    return "100%" if u == 100 else f"{int(u * 100 + 1e-6) / 100:.2f}%"


def report(date, now=None):
    """PDF bytes for one day (YYYY-MM-DD), or None if that day was not monitored."""
    now = now or datetime.now().timestamp()
    rows = load()
    try:
        day0 = datetime.strptime(date, "%Y-%m-%d").replace(tzinfo=TZ)
    except ValueError:
        return None
    if not rows or day0.strftime("%Y-%m-%d") != date:
        return None
    outs = get_outages(rows)
    first = rows[0][0]
    d = day_stats(day0, outs, first, now)
    if not d["tracked"]:
        return None
    d0, d1 = d["d0"], d["d1"]
    lo, hi = max(d0, first), min(d1, now)
    mine = [(a, b) for a, b in outs if (b or now) > lo and a < hi]
    label = {k: name for k, name, _ in BANDS}[d["rating"]]
    clock = lambda t: local(t).strftime("%H:%M:%S")
    stamp = local(now).strftime("%d %b %Y %H:%M:%S %Z")

    pdf = PDF()
    pdf.line("Internet Outage Report", 20, "F2", gap=8)
    pdf.line(day0.strftime("%A, %d %B %Y") + f"  (00:00 to 24:00, {TZ.key} time)", 11, gap=6)
    pdf.line(f"Generated {stamp}", 8.5, color=GREY)
    if now < d1:
        pdf.line(f"PARTIAL REPORT: the day was still in progress. Covers up to {clock(now)}.", 9.5, "F2", RGB["unacceptable"])
    if first > d0:
        pdf.line(f"Monitoring started during this day, at {clock(first)}.", 9.5, "F2")

    pdf.heading("Summary")
    pdf.rect(pdf.M, pdf.y, pdf.W - 2 * pdf.M, 54, "0.95 0.95 0.94")
    pdf.rect(pdf.M, pdf.y, 5, 54, RGB[d["rating"]])
    longest = max((min(b or now, hi) - max(a, lo) for a, b in mine), default=0)
    for i, (k, v) in enumerate([("Uptime", pct(d["uptime"])), ("Rating", label), ("Time offline", dur(d["down"])),
                                ("Outages", d["count"]), ("Longest", dur(longest) if mine else "None")]):
        x = pdf.M + 18 + i * 97
        pdf.text(x, pdf.y + 20, k, 8.5, color=GREY)
        pdf.text(x, pdf.y + 39, v, 12.5, "F2", RGB[d["rating"]] if k == "Rating" else INK)
    pdf.y += 64
    pdf.line("Rating scale (daily uptime): Excellent 99.9% or more; Acceptable 99.5% or more; "
             "Poor 99% or more; Unacceptable below 99%.", 8.5, color=GREY)

    pdf.heading("24-hour timeline")
    width = pdf.W - 2 * pdf.M
    x = lambda t: pdf.M + (t - d0) / (d1 - d0) * width
    pdf.rect(pdf.M, pdf.y, width, 24, "0.86 0.86 0.85")
    pdf.rect(x(lo), pdf.y, x(hi) - x(lo), 24, "0.45 0.72 0.50")
    for a, b in mine:
        a, b = max(a, lo), min(b or now, hi)
        pdf.rect(min(x(a), pdf.M + width - 1.2), pdf.y, max(x(b) - x(a), 1.2), 24, RGB["unacceptable"])
    pdf.y += 36
    for h in range(0, 25, 3):
        pdf.text(pdf.M + h / 24 * width - (0 if h == 0 else 21 if h == 24 else 10), pdf.y, f"{h:02d}:00", 7.5)
    pdf.y += 8
    pdf.line("Green: online.  Red: offline (very short outages are drawn at a minimum width).  Grey: not monitored.",
             8.5, color=GREY)

    pdf.heading("Outages")
    if mine:
        table = []
        for i, (a, b) in enumerate(mine, 1):
            start = clock(a) if a >= d0 else clock(a) + " (" + local(a).strftime("%d %b") + ")"
            end = "Not yet restored" if b is None else clock(b) if b < d1 else clock(b) + " (" + local(b).strftime("%d %b") + ")"
            table.append((i, start, end, dur(min(b or now, hi) - max(a, lo))))
        pdf.table([("#", 0), ("Went offline", 36), ("Back online", 176), ("Offline during this day", 336)], table)
    else:
        pdf.line("No outages were recorded on this day.")

    loss = loss_report(date, date, now)
    if any(t["total"] for t in loss["targets"]):
        pdf.heading("Packet loss")
        pdf.table([("Tested", 0), ("Pings sent", 130), ("Lost", 205), ("Loss", 260), ("Rating", 320), ("Average", 400), ("Worst", 455)],
                  [(f"{t['label']} ({t['host']})", s["sent"], s["lost"], f"{s['loss']:.2f}%",
                    {k: l for k, l, _ in LOSS_BANDS}[s["rating"]],
                    "-" if s["avg"] is None else f"{s['avg']:.0f} ms", "-" if s["max"] is None else f"{s['max']:.0f} ms")
                   for t in loss["targets"] if (s := t["total"])])
        pdf.y += 6
        pdf.para(loss["verdict"])
        pdf.para("One ping per second to each address; a reply slower than 1 second counts as lost. "
                 "Heavy downloading on the home network can itself raise loss and delay.", size=8.5, color=GREY)

    pdf.heading("How this was measured")
    pdf.para("A server on this home network pings 1.1.1.1 (Cloudflare) and 8.8.8.8 (Google), then waits 5 seconds and repeats. "
             "The connection is recorded as offline only when both fail to reply, and as online again when either replies. "
             "Times are therefore accurate to within several seconds, and very short drops can be missed.")
    pdf.para("Limits: this test cannot tell a provider fault apart from a fault in the local router or cabling. "
             "Time when the monitoring server itself was switched off is not measured and is counted as online.")
    restarts = [t for (_, s0), (t, s1) in zip(rows, rows[1:]) if s0 == s1 and lo <= t < hi]
    if restarts:
        pdf.para("The monitor restarted on this day at " + ", ".join(clock(t) for t in restarts)
                 + ". Coverage just before each restart cannot be confirmed.", font="F2")

    pdf.heading("Source log entries")
    lines = [f"{datetime.fromtimestamp(t, timezone.utc):%Y-%m-%d %H:%M:%S} UTC,{s}" for t, s in rows if d0 <= t < d1 and t <= now]
    if lines:
        pdf.line("State changes as logged during this day, shown in UTC.", 8.5)
        for entry in lines:
            pdf.line(entry, 8.5, "F3", gap=3)
        pdf.y += 8
        pdf.need(30)
        pdf.line("SHA-256 of the entries above (one per line, newline-terminated):", 8.5)
        pdf.line(hashlib.sha256("".join(e + "\n" for e in lines).encode()).hexdigest(), 8.5, "F3")
    else:
        pdf.line("No state changes were logged on this day.")
    return pdf.output(f"Internet outage report {date}    Generated {stamp}")





class H(BaseHTTPRequestHandler):
    def send(self, body, ctype, extra=None):
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Cache-Control", "no-store")
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        path = self.path.split("?")[0]
        if path == "/api":
            self.send(json.dumps(build()).encode(), "application/json")
        elif path == "/loss":
            q = parse_qs(urlparse(self.path).query)
            data = loss_report(q.get("from", [""])[0], q.get("to", [""])[0])
            self.send(json.dumps(data).encode(), "application/json")
        elif path == "/report":
            date = parse_qs(urlparse(self.path).query).get("date", [""])[0]
            data = report(date)
            if data is None:
                self.send_error(404, "No monitoring data for that day")
                return
            name = f"outage-report-{date}.pdf"  # report() only accepts a real YYYY-MM-DD
            self.send(data, "application/pdf", {"Content-Disposition": f'attachment; filename="{name}"'})
        elif path in ("/favicon.svg", "/favicon.ico"):
            self.send((HERE / "favicon.svg").read_bytes(), "image/svg+xml")
        elif path in ("/apple-touch-icon.png", "/apple-touch-icon-precomposed.png"):
            self.send((HERE / "apple-touch-icon.png").read_bytes(), "image/png")
        elif path == "/download":
            try:
                data = open(LOG, "rb").read()
            except FileNotFoundError:
                data = b"time,status\n"
            self.send(data, "text/csv", {"Content-Disposition": 'attachment; filename="internet-outages.csv"'})
        else:
            self.send((HERE / "page.html").read_bytes(), "text/html; charset=utf-8")

    def do_POST(self):
        if self.path != "/loss/test":
            self.send_error(404)
        elif not _testing.acquire(blocking=False):
            self.send_error(429, "A test is already running")
        else:
            try:
                self.send(json.dumps(loss_test()).encode(), "application/json")
            finally:
                _testing.release()

    def log_message(self, *a):
        pass


def serve():
    ThreadingHTTPServer(("0.0.0.0", PORT), H).serve_forever()
