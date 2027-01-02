/* Homepage, "Ice Glass" look: drawn cards, the sky behind them, and the popups.
   Copy to APPDATA/homepage/custom.js. The styles are in custom.css.

   Popups first.    Click a card -> popup with what the service is for, live stats, address and an Open button.
   Some services get a richer live section (LIVE below), fed through Homepage's own proxy so no API key
   ever reaches the browser.
   Ctrl/Cmd/Shift-click or middle-click still opens the service directly. */
(function () {
  if (window.__svcPopup) return;
  window.__svcPopup = true;

  // Short "what is this for" notes, keyed by the service name in services.yaml
  var ABOUT = {
    "Jellyfin": "Your media server. Watch the movies, TV shows and music in the library on any device.",
    "Sonarr": "Finds and downloads TV episodes automatically, then files them into the library.",
    "Radarr": "Finds and downloads movies automatically, then files them into the library.",
    "Lidarr": "Finds and downloads music albums automatically, then files them into the library.",
    "Prowlarr": "Manages the indexers (search sites) that Sonarr, Radarr and Lidarr search for releases.",
    "Seerr": "Where people request movies and TV shows. Requests are auto-approved and sent to Radarr or Sonarr.",
    "qBittorrent": "The download client. Torrents sent by Sonarr, Radarr and Lidarr download here.",
    "Uptime Kuma": "Checks that each service is up and sends a Discord alert when one goes down.",
    "Spotify Downloader": "Paste a Spotify playlist, album or track link and it downloads the songs into the Music library. Playlists show up in Jellyfin.",
    "Speedtest": "Runs an Ookla speed test from this server and keeps a history of results.",
    "Internet Outages": "A log of when the home internet connection dropped and for how long.",
    "Night sleep": "How long the server has been on and when it sleeps tonight. Open it to stay up longer, cancel tonight's sleep, change the sleep times or restart this page.",
    "Coolify": "Self-hosted platform for deploying your own apps and websites.",
    "FlareSolverr": "Gets Prowlarr past Cloudflare's \"are you human\" pages."
  };

  var X_SVG = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.6" stroke-linecap="round" aria-hidden="true"><path d="M5 5l14 14M19 5L5 19"/></svg>';
  var overlay, panel, liveTimer, sectionTimer, current, opener;

  /* ---------- helpers ---------------------------------------------------- */

  function el(tag, cls, text) {
    var e = document.createElement(tag);
    if (cls) e.className = cls;
    if (text != null) e.textContent = text;
    return e;
  }

  function proxy(group, service, endpoint) {
    return "/api/services/proxy?group=" + encodeURIComponent(group) + "&service=" + encodeURIComponent(service) +
      "&index=0" + (endpoint ? "&endpoint=" + encodeURIComponent(endpoint) : "");
  }

  function getJSON(url) {
    return fetch(url, { cache: "no-store" }).then(function (r) {
      return r.json().catch(function () { return null; }).then(function (d) {
        if (!r.ok || (d && d.error)) { var e = new Error("HTTP " + r.status); e.data = d; throw e; }
        return d;
      });
    });
  }

  function pad(n) { return String(n).padStart(2, "0"); }

  function clock(ticks) {
    var s = Math.floor((ticks || 0) / 1e7), h = Math.floor(s / 3600), m = Math.floor(s % 3600 / 60);
    s = s % 60;
    return (h ? h + ":" + pad(m) : m) + ":" + pad(s);
  }

  function dur(sec) {
    sec = Math.round(sec || 0);
    if (sec < 60) return sec + "s";
    var d = Math.floor(sec / 86400), h = Math.floor(sec % 86400 / 3600), m = Math.floor(sec % 3600 / 60);
    if (d) return d + "d " + h + "h";
    if (h) return h + "h " + m + "m";
    return m + "m" + (sec % 60 && m < 10 ? " " + (sec % 60) + "s" : "");
  }

  function ago(ts) {
    var s = (Date.now() - ts) / 1000;
    if (!isFinite(s)) return "";
    if (s < 60) return "just now";
    return dur(s).split(" ")[0] + " ago";
  }

  function head(box, label, right, rightCls) {
    var h = el("div", "live-head");
    h.appendChild(el("span", "svc-pop-label", label));
    if (right) h.appendChild(el("span", "live-count" + (rightCls ? " " + rightCls : ""), right));
    box.appendChild(h);
  }

  // shown while a popup waits for its numbers: three tiles and a few rows
  function loading() {
    var w = el("div", "live-load");
    w.setAttribute("aria-label", "Loading");
    for (var i = 0; i < 6; i++) w.appendChild(el("div", "live-skeleton" + (i > 2 ? " is-row" : "")));
    return w;
  }

  function empty(box, text) { box.appendChild(el("p", "live-empty", text)); }

  function tile(label, value, cls) {
    var t = el("div", "live-tile" + (cls ? " " + cls : ""));
    t.appendChild(el("div", "live-tile-value", value));
    t.appendChild(el("div", "live-tile-label", label));
    return t;
  }

  function pct(v, digits) { return (v == null || isNaN(v)) ? "–" : Number(v).toFixed(digits == null ? 2 : digits) + "%"; }

  /* ---------- Jellyfin: who's watching ---------------------------------- */

  function itemTitle(it) {
    if (it.Type === "Episode" && it.SeriesName) {
      var se = (it.ParentIndexNumber != null && it.IndexNumber != null)
        ? " S" + pad(it.ParentIndexNumber) + "E" + pad(it.IndexNumber) : "";
      return { main: it.SeriesName + se, sub: it.Name };
    }
    if (it.Type === "Audio") return { main: it.Name, sub: (it.Artists || []).join(", ") || it.Album || "" };
    return { main: it.Name + (it.ProductionYear ? " (" + it.ProductionYear + ")" : ""), sub: "" };
  }

  // Jellyfin profile picture. /UserImage needs no API key, so the
  // browser loads it straight from Jellyfin on the same host it reached Homepage
  // with. Falls back to the first-letter circle if there is no picture or it fails.
  function avatar(s) {
    var a = el("div", "live-avatar", (s.UserName || "?").charAt(0).toUpperCase());
    if (s.UserId && s.UserPrimaryImageTag) {
      var img = new Image();
      img.alt = "";
      img.decoding = "async";
      img.onload = function () { a.textContent = ""; a.appendChild(img); a.classList.add("has-photo"); };
      img.src = location.protocol + "//" + location.hostname + ":8096/UserImage?userId=" +
        encodeURIComponent(s.UserId) + "&tag=" + encodeURIComponent(s.UserPrimaryImageTag) +
        "&fillWidth=96&fillHeight=96&quality=90";
    }
    return a;
  }

  function renderJellyfin(box, sessions) {
    var playing = (Array.isArray(sessions) ? sessions : []).filter(function (s) { return s.NowPlayingItem && s.UserName; });
    box.innerHTML = "";
    head(box, "Who's watching", playing.length ? playing.length + " streaming" : "");
    if (!playing.length) return empty(box, "Nobody is watching right now.");
    playing.forEach(function (s) {
      var it = s.NowPlayingItem, ps = s.PlayState || {}, t = itemTitle(it);
      var row = el("div", "live-row" + (ps.IsPaused ? " is-muted" : ""));
      row.appendChild(avatar(s));
      var body = el("div", "live-body");
      var top = el("div", "live-top");
      top.appendChild(el("span", "live-name", s.UserName));
      top.appendChild(el("span", "live-pill" + (ps.IsPaused ? " is-idle" : ""), ps.IsPaused ? "Paused" : "Playing"));
      body.appendChild(top);
      body.appendChild(el("div", "live-title", t.main));
      if (t.sub) body.appendChild(el("div", "live-sub", t.sub));
      var total = it.RunTimeTicks || 0, pos = ps.PositionTicks || 0;
      if (total) {
        var bar = el("div", "live-bar"), fill = el("div", "live-fill");
        fill.style.width = Math.min(100, pos / total * 100).toFixed(1) + "%";
        bar.appendChild(fill);
        body.appendChild(bar);
      }
      var method = ps.PlayMethod === "Transcode" ? "Transcoding" : ps.PlayMethod === "DirectStream" ? "Direct stream" : "Direct play";
      var foot = el("div", "live-meta");
      foot.appendChild(el("span", null, [s.DeviceName, s.Client, method].filter(Boolean).join(" · ")));
      if (total) foot.appendChild(el("span", "live-num", clock(pos) + " / " + clock(total)));
      body.appendChild(foot);
      row.appendChild(body);
      box.appendChild(row);
    });
  }

  /* ---------- Internet Outages ------------------------------------------- */

  function renderOutages(box, d) {
    box.innerHTML = "";
    if (!d || !d.hasData) { head(box, "Connection"); return empty(box, "No outage data recorded yet."); }
    var up = d.state === "UP";
    var since = d.sinceTs ? ago(d.sinceTs * 1000).replace(" ago", "") : "";
    head(box, "Connection", (up ? "Online" : "Offline") + (since ? " for " + since : ""), up ? "is-good" : "is-bad");

    var tiles = el("div", "live-tiles");
    [["24 hours", d.w1], ["7 days", d.w7], ["30 days", d.w30]].forEach(function (w) {
      var v = w[1] || {};
      var t = tile(w[0], pct(v.uptime, 2), v.uptime < 99.5 ? "is-warn" : "");
      t.appendChild(el("div", "live-tile-sub", (v.count || 0) + " drop" + (v.count === 1 ? "" : "s") + " · " + dur(v.down)));
      tiles.appendChild(t);
    });
    box.appendChild(tiles);

    var days = d.days || [];
    if (days.length) {
      var maxDown = Math.max.apply(null, days.map(function (x) { return x.down || 0; }).concat([60]));
      var chart = el("div", "live-days");
      days.forEach(function (x) {
        var b = el("div", "live-day" + (!x.tracked ? " is-none" : x.down ? " is-bad" : ""));
        if (x.down) b.style.height = Math.max(18, Math.sqrt(x.down / maxDown) * 100) + "%";
        b.title = x.label + (x.tracked ? " · " + (x.count ? x.count + " drop" + (x.count > 1 ? "s" : "") + ", " + dur(x.down) + " down" : "no drops") : " · not tracked");
        chart.appendChild(b);
      });
      var cap = el("div", "live-meta");
      cap.appendChild(el("span", null, "Last " + days.length + " days"));
      cap.appendChild(el("span", null, "taller = longer down"));
      box.appendChild(chart);
      box.appendChild(cap);
    }

    var log = (d.log || []).slice(0, 5);
    if (log.length) {
      var h2 = el("div", "live-head live-head-sub");
      h2.appendChild(el("span", "svc-pop-label", "Recent drops"));
      if (d.longest) h2.appendChild(el("span", "live-count is-muted", "Longest: " + dur(d.longest.dur) + " · " + d.longest.date.replace(/^\w+ /, "")));
      box.appendChild(h2);
      var list = el("div", "live-list");
      log.forEach(function (o) {
        var r = el("div", "live-line");
        r.appendChild(el("span", "live-dot is-bad"));
        r.appendChild(el("span", "live-line-main", o.date.replace(/ \d{4}$/, "") + " · " + o.start.slice(0, 5) + (o.end ? "–" + o.end.slice(0, 5) : " – ongoing")));
        r.appendChild(el("span", "live-num", dur(o.dur)));
        list.appendChild(r);
      });
      box.appendChild(list);
    }
  }

  /* ---------- Coolify ---------------------------------------------------- */

  function coolStatus(s) {
    s = String(s || "unknown");
    var state = s.split(":")[0], health = s.split(":")[1];
    var map = { running: "Running", exited: "Stopped", restarting: "Restarting", starting: "Starting", degraded: "Degraded" };
    var cls = state === "running" ? (health === "unhealthy" ? "is-warn" : "is-good") : state === "exited" ? "is-bad" : "is-warn";
    return { text: (map[state] || state) + (health && health !== "unknown" ? " · " + health : ""), cls: cls };
  }

  function coolDomains(r) {
    var out = [];
    try {
      var d = typeof r.docker_compose_domains === "string" ? JSON.parse(r.docker_compose_domains) : r.docker_compose_domains;
      Object.keys(d || {}).forEach(function (k) { if (d[k] && d[k].domain) out = out.concat(String(d[k].domain).split(",")); });
    } catch (e) { /* ignore */ }
    if (r.fqdn) out = out.concat(String(r.fqdn).split(","));
    return out.map(function (x) { return x.trim().replace(/^https?:\/\//, "").replace(/\/$/, ""); }).filter(Boolean);
  }

  function renderCoolify(box, list) {
    list = Array.isArray(list) ? list : [];
    box.innerHTML = "";
    var running = list.filter(function (r) { return /^running/.test(r.status || ""); }).length;
    head(box, "Deployed apps", list.length ? running + " of " + list.length + " running" : "", running === list.length ? "is-good" : "is-warn");
    if (!list.length) return empty(box, "Nothing deployed in Coolify yet.");
    list.forEach(function (r) {
      var st = coolStatus(r.status);
      var row = el("div", "live-row");
      row.appendChild(el("div", "live-avatar", (r.name || "?").charAt(0).toUpperCase()));
      var body = el("div", "live-body");
      var top = el("div", "live-top");
      top.appendChild(el("span", "live-name", r.name || r.uuid));
      top.appendChild(el("span", "live-pill " + st.cls, st.text));
      body.appendChild(top);
      var doms = coolDomains(r);
      if (doms.length) body.appendChild(el("div", "live-title live-mono", doms[0]));
      var bits = [
        r.type && r.type.charAt(0).toUpperCase() + r.type.slice(1),
        r.build_pack === "dockercompose" ? "Docker Compose" : r.build_pack,
        r.git_branch && r.git_repository ? String(r.git_repository).replace(/^https?:\/\/github\.com\//, "") + "@" + r.git_branch : null
      ].filter(Boolean);
      var foot = el("div", "live-meta");
      foot.appendChild(el("span", null, bits.join(" · ")));
      var when = r.last_online_at && /^running/.test(r.status || "") ? null : r.last_online_at;
      if (when) foot.appendChild(el("span", "live-num", "seen " + ago(Date.parse(when))));
      body.appendChild(foot);
      row.appendChild(body);
      box.appendChild(row);
    });
  }

  /* ---------- Uptime Kuma ------------------------------------------------ */

  function renderKuma(box, page, beats) {
    box.innerHTML = "";
    var mons = [];
    (page.publicGroupList || []).forEach(function (g) { (g.monitorList || []).forEach(function (m) { mons.push(m); }); });
    var hb = (beats && beats.heartbeatList) || {}, up = (beats && beats.uptimeList) || {};
    var down = mons.filter(function (m) { var l = hb[m.id] || []; return l.length && l[l.length - 1].status === 0; });
    head(box, "Monitors", mons.length ? (down.length ? down.length + " down" : "All " + mons.length + " up") : "", down.length ? "is-bad" : "is-good");
    if (!mons.length) return empty(box, "The status page has no monitors on it yet.");
    var list = el("div", "live-list");
    mons.sort(function (a, b) {
      var da = down.indexOf(a) >= 0 ? 0 : 1, db = down.indexOf(b) >= 0 ? 0 : 1;
      return da - db || String(a.name).localeCompare(b.name);
    }).forEach(function (m) {
      var l = hb[m.id] || [], last = l[l.length - 1] || {};
      var stCls = last.status === 1 ? "is-good" : last.status === 0 ? "is-bad" : last.status === 3 ? "is-idle" : "is-warn";
      var r = el("div", "live-line live-kuma");
      r.appendChild(el("span", "live-dot " + stCls));
      r.appendChild(el("span", "live-line-main", m.name));
      var spark = el("span", "live-beats");
      l.slice(-24).forEach(function (b) {
        var s = el("i", b.status === 1 ? "is-good" : b.status === 0 ? "is-bad" : "is-warn");
        s.title = (b.time || "") + (b.ping != null ? " · " + b.ping + " ms" : "") + (b.msg ? " · " + b.msg : "");
        spark.appendChild(s);
      });
      r.appendChild(spark);
      var u = up[m.id + "_24"];
      r.appendChild(el("span", "live-num", u != null ? pct(u * 100, u >= 0.9995 ? 0 : 1) : "–"));
      r.title = m.name + (last.ping != null ? " · " + last.ping + " ms" : "") + (last.msg ? " · " + last.msg : "");
      list.appendChild(r);
    });
    box.appendChild(list);
    var cap = el("div", "live-meta");
    cap.appendChild(el("span", null, "Last 24 checks"));
    cap.appendChild(el("span", null, "24h uptime"));
    box.appendChild(cap);
  }

  /* ---------- registry --------------------------------------------------- */

  var LIVE = {
    "Jellyfin": {
      label: "Who's watching", every: 5000, hideBars: true,
      load: function () { return getJSON(proxy(groupOf("Jellyfin", "Media"), "Jellyfin", "SessionsV2")); },
      render: renderJellyfin
    },
    "Internet Outages": {
      label: "Connection", every: 30000, hideStats: true,
      load: function () { return getJSON(proxy(groupOf("Internet Outages", "Monitoring"), "Internet Outages")); },
      render: renderOutages
    },
    "Coolify": {
      label: "Deployed apps", every: 15000, hideStats: true,
      load: function () { return getJSON(proxy(groupOf("Coolify", "Monitoring"), "Coolify")); },
      render: renderCoolify
    },
    "Uptime Kuma": {
      label: "Monitors", every: 30000, hideStats: true,
      load: function () {
        return Promise.all([
          getJSON(proxy(groupOf("Uptime Kuma", "Monitoring"), "Uptime Kuma", "status_page")),
          getJSON(proxy(groupOf("Uptime Kuma", "Monitoring"), "Uptime Kuma", "heartbeat"))
        ]);
      },
      render: function (box, d) { renderKuma(box, d[0] || {}, d[1] || {}); },
      fail: function (box, err) {
        var msg = err && err.data && JSON.stringify(err.data);
        box.innerHTML = "";
        head(box, "Monitors");
        empty(box, /Not Found/i.test(msg || "")
          ? "Add a status page with the slug “media-server” in Uptime Kuma (with all monitors) to see them here."
          : "Couldn't load monitors.");
      }
    }
  };

  function refreshSection() {
    var box = panel && panel.querySelector(".live");
    var name = current && current.name, def = LIVE[name];
    if (!box || !def) return;
    def.load().then(function (d) {
      if (!(current && current.name === name)) return;
      var first = !!box.querySelector(".live-load");
      def.render(box, d);
      if (first) { box.classList.add("is-in"); setTimeout(function () { box.classList.remove("is-in"); }, 900); }
    }).catch(function (err) {
      if (!(current && current.name === name)) return;
      if (def.fail) return def.fail(box, err);
      if (!box.querySelector(".live-row, .live-line, .live-tiles")) {
        box.innerHTML = "";
        head(box, def.label);
        empty(box, "Couldn't load live data.");
      }
    });
  }

  /* ---------- popup ------------------------------------------------------ */

  function build() {
    overlay = el("div", "svc-pop-overlay");
    overlay.hidden = true;
    panel = el("div", "svc-pop");
    panel.setAttribute("role", "dialog");
    panel.setAttribute("aria-modal", "true");
    overlay.appendChild(panel);
    document.body.appendChild(overlay);
    overlay.addEventListener("click", function (e) { if (e.target === overlay) close(); });
    document.addEventListener("keydown", function (e) { if (e.key === "Escape" && !overlay.hidden) close(); });
  }

  function findCard(name) {
    var li = document.querySelector('#layout-groups li.service[data-name="' + CSS.escape(name) + '"]');
    return li && li.querySelector(".service-card");
  }

  // copy the card's live widget area (stats / now playing) into the popup
  function refreshStats() {
    if (!current) return;
    var card = findCard(current.name);
    var box = panel.querySelector(".svc-pop-stats");
    if (!card || !box || box.querySelector("details[open]")) return;      // an opened error stays open
    var parts = Array.prototype.filter.call(card.children, function (c) {
      return !c.classList.contains("service-title") && !c.classList.contains("ice");
    });
    box.innerHTML = "";
    parts.forEach(function (p) {
      var c = p.cloneNode(true);
      c.querySelectorAll("a,button").forEach(function (x) { x.removeAttribute("href"); x.tabIndex = -1; });
      box.appendChild(c);
    });
    box.hidden = !box.children.length;
  }

  function open(card) {
    if (!overlay) build();
    if (overlay.hidden) opener = document.activeElement;
    var li = card.closest("li.service");
    var name = li ? li.getAttribute("data-name") : "";
    var link = card.querySelector("a[href]");
    var href = link ? link.getAttribute("href") : "";
    var descEl = card.querySelector(".service-description");
    var iconEl = card.querySelector(".service-icon");
    var def = LIVE[name];
    current = { name: name };

    panel.innerHTML = "";
    panel.className = "svc-pop" + (def && def.hideStats ? " no-stats" : "") + (def && def.hideBars ? " no-bars" : "");
    var hd = el("div", "svc-pop-head");
    var icon = el("div", "svc-pop-icon");
    icon.innerHTML = iconHTML(name, iconEl);
    var titles = el("div", "svc-pop-titles");
    titles.appendChild(el("h3", "svc-pop-name", name));
    if (descEl) titles.appendChild(el("p", "svc-pop-desc", descEl.textContent));
    var x = el("button", "svc-pop-x"); x.innerHTML = X_SVG;
    x.setAttribute("aria-label", "Close");
    x.addEventListener("click", close);
    hd.appendChild(icon); hd.appendChild(titles); hd.appendChild(x);
    panel.appendChild(hd);
    panel.setAttribute("aria-label", name);

    if (ABOUT[name]) panel.appendChild(el("p", "svc-pop-about", ABOUT[name]));

    if (def) {
      var live = el("div", "live");
      head(live, def.label);
      live.appendChild(loading());
      panel.appendChild(live);
    }

    var stats = el("div", "svc-pop-stats");
    panel.appendChild(stats);

    if (href) {
      var addr = el("div", "svc-pop-addr");
      addr.appendChild(el("span", "svc-pop-label", "Address"));
      addr.appendChild(el("code", null, href.replace(/^https?:\/\//, "").replace(/\/$/, "")));
      panel.appendChild(addr);
    }

    var actions = el("div", "svc-pop-actions");
    if (href) {
      var go = el("a", "svc-pop-btn svc-pop-btn-primary", "Open " + name);
      go.href = href;
      go.target = "_blank";
      go.rel = "noreferrer";
      go.addEventListener("click", function () { go.textContent = "Opening " + name + "…"; go.classList.add("is-opening"); setTimeout(function () { if (go.isConnected) close(); }, 1200); });
      actions.appendChild(go);
    }
    if (href) panel.appendChild(actions);

    refreshStats();
    clearInterval(liveTimer);
    liveTimer = setInterval(refreshStats, 2000);
    clearInterval(sectionTimer);
    if (def) {
      refreshSection();
      sectionTimer = setInterval(refreshSection, def.every);
    }

    overlay.hidden = false;
    document.documentElement.classList.add("svc-pop-open");
    (panel.querySelector(".svc-pop-btn-primary") || x).focus();
  }

  function close() {
    if (!overlay) return;
    overlay.hidden = true;
    current = null;
    clearInterval(liveTimer);
    clearInterval(sectionTimer);
    document.documentElement.classList.remove("svc-pop-open");
    if (opener && opener.isConnected && opener !== document.body) opener.focus({ preventScroll: true });
  }

  document.addEventListener("click", function (e) {
    if (e.defaultPrevented || e.button !== 0 || e.ctrlKey || e.metaKey || e.shiftKey || e.altKey) return;
    var card = e.target.closest && e.target.closest("#layout-groups .service-card");
    if (!card) return;
    var pp = e.target.closest(".ice-pp");       // pause / play on the Jellyfin card
    if (pp) { e.preventDefault(); e.stopPropagation(); return playPause(pp); }
    e.preventDefault();
    e.stopPropagation();
    open(card);
  }, true);

  /* ---------- Storage popup ---------------------------------
     Click the storage tile in the stats row -> free space on every disk in the
     media pool. Data comes from Homepage's own resources API; the pool's
     member disks are read from the mergerfs source string (e.g. "1:2" for /mnt/disk1 + /mnt/disk2),
     so a disk added to or removed from the pool shows up without editing this. */

  var POOL = "/mnt/media";
  var HDD_SVG = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><rect x="3" y="4" width="18" height="16" rx="3"/><path d="M3 14h18"/><circle cx="16.5" cy="17" r=".6" fill="currentColor"/><circle cx="13.5" cy="17" r=".6" fill="currentColor"/></svg>';

  function bytes(n) {
    if (n == null || !isFinite(n)) return "–";
    var u = ["B", "KB", "MB", "GB", "TB", "PB"], i = 0;
    while (n >= 1000 && i < u.length - 1) { n /= 1000; i++; }
    return (n >= 100 || i < 3 ? Math.round(n) : n.toFixed(n >= 10 ? 1 : 2)) + " " + u[i];
  }

  function diskApi(target) { return getJSON("/api/widgets/resources?type=disk&target=" + encodeURIComponent(target)); }

  function level(p) { return p >= 90 ? "is-crit" : p >= 75 ? "is-warn" : "is-ok"; }

  function loadStorage() {
    return diskApi(POOL).then(function (d) {
      var pool = d.drive;
      var nums = String(pool.fs || "").split(":").map(function (b) { return (/^(?:\/mnt\/disk)?(\d+)(?:\/|$)/.exec(b) || [])[1]; })
        .filter(Boolean);
      return Promise.all(nums.map(function (n) {
        return diskApi("/host-mnt/disk" + n).then(function (x) { return { n: n, d: x.drive }; })
          .catch(function () { return { n: n, d: null }; });
      })).then(function (disks) { return { pool: pool, disks: disks }; });
    });
  }

  function usedPct(d) { return d && d.size ? (d.size - d.available) / d.size * 100 : 0; }

  function renderStorage(box, data) {
    var p = data.pool, pp = usedPct(p);
    box.innerHTML = "";

    var sum = el("div", "stor-sum");
    sum.appendChild(tile("Free", bytes(p.available), "is-accent"));
    sum.appendChild(tile("Used", bytes(p.size - p.available)));
    sum.appendChild(tile("Total", bytes(p.size)));
    box.appendChild(sum);

    var pb = el("div", "stor-bar stor-bar-lg " + level(pp));
    var pf = el("div", "stor-fill"); pf.style.width = pp.toFixed(1) + "%";
    pb.appendChild(pf);
    pb.setAttribute("role", "img");
    pb.setAttribute("aria-label", "Pool " + Math.round(pp) + "% full");
    box.appendChild(pb);
    var cap = el("div", "stor-cap");
    cap.appendChild(el("span", null, Math.round(pp) + "% used"));
    cap.appendChild(el("span", null, data.disks.length + " disks"));
    box.appendChild(cap);

    head(box, "Disks", "most free first");
    box.lastChild.classList.add("live-head-sub");
    var list = el("div", "stor-list");
    data.disks.slice().sort(function (a, b) {
      return (b.d ? b.d.available : -1) - (a.d ? a.d.available : -1);
    }).forEach(function (x) {
      var row = el("div", "stor-row");
      var ic = el("div", "stor-ic"); ic.innerHTML = HDD_SVG;
      row.appendChild(ic);
      var body = el("div", "stor-body");
      var top = el("div", "stor-top");
      top.appendChild(el("span", "stor-name", "Disk " + x.n));
      if (!x.d) {
        top.appendChild(el("span", "live-pill is-idle", "Not mounted"));
        body.appendChild(top);
        row.appendChild(body);
        row.classList.add("is-muted");
        return list.appendChild(row);
      }
      var up = usedPct(x.d);
      top.appendChild(el("span", "stor-free", bytes(x.d.available) + " free"));
      body.appendChild(top);
      var bar = el("div", "stor-bar " + level(up));
      var f = el("div", "stor-fill"); f.style.width = up.toFixed(1) + "%";
      bar.appendChild(f);
      body.appendChild(bar);
      var meta = el("div", "stor-meta");
      meta.appendChild(el("span", null, bytes(x.d.size - x.d.available) + " of " + bytes(x.d.size)));
      meta.appendChild(el("span", "stor-pct " + level(up), Math.round(up) + "%"));
      body.appendChild(meta);
      row.appendChild(body);
      list.appendChild(row);
    });
    box.appendChild(list);
    box.appendChild(el("p", "stor-note", "New downloads go to the disk with the most free space."));
  }

  LIVE["Storage"] = { label: "Media pool", every: 10000, load: loadStorage, render: renderStorage };

  function openStorage() {
    if (!overlay) build();
    if (overlay.hidden) opener = document.activeElement;
    current = { name: "Storage" };
    panel.innerHTML = "";
    panel.className = "svc-pop no-stats stor-pop";
    var hd = el("div", "svc-pop-head");
    var icon = el("div", "svc-pop-icon"); icon.innerHTML = HDD_SVG;
    var titles = el("div", "svc-pop-titles");
    titles.appendChild(el("h3", "svc-pop-name", "Storage"));
    titles.appendChild(el("p", "svc-pop-desc", "Free space on every media disk"));
    var x = el("button", "svc-pop-x"); x.innerHTML = X_SVG;
    x.setAttribute("aria-label", "Close");
    x.addEventListener("click", close);
    hd.appendChild(icon); hd.appendChild(titles); hd.appendChild(x);
    panel.appendChild(hd);
    panel.setAttribute("aria-label", "Storage");

    var live = el("div", "live");
    head(live, "Media pool");
    live.appendChild(loading());
    panel.appendChild(live);

    clearInterval(liveTimer);
    clearInterval(sectionTimer);
    refreshSection();
    sectionTimer = setInterval(refreshSection, LIVE.Storage.every);
    overlay.hidden = false;
    document.documentElement.classList.add("svc-pop-open");
    x.focus();
  }

  /* ---------- CPU / RAM popup: what is using them ------------
     Data: scripts/taskman.py on the server, port 8796 (names and numbers only). */
  var CPU_SVG = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><rect x="5" y="5" width="14" height="14" rx="2.5"/><rect x="9.5" y="9.5" width="5" height="5" rx="1"/><path d="M9 2v3M15 2v3M9 19v3M15 19v3M2 9h3M2 15h3M19 9h3M19 15h3"/></svg>';
  var RAM_SVG = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><rect x="2" y="6" width="20" height="10" rx="2"/><path d="M7 9.5v3M12 9.5v3M17 9.5v3M5 16v3M9.500 16v3M14.500 16v3M19 16v3"/></svg>';
  var APP_SVG = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><rect x="3" y="4" width="18" height="16" rx="3"/><path d="M7 10l3 2.5L7 15M13 15h4"/></svg>';
  // container name -> card on this page (for its name and icon)
  var CARDS = { jellyfin: "Jellyfin", sonarr: "Sonarr", radarr: "Radarr", lidarr: "Lidarr", prowlarr: "Prowlarr", seerr: "Seerr", qbittorrent: "qBittorrent",
    "uptime-kuma": "Uptime Kuma", flaresolverr: "FlareSolverr", sleepctl: "Night sleep",
    spotweb: "Spotify Downloader", "speedtest-ui": "Speedtest", outages: "Internet Outages" };
  var taskBy = "cpu";   // which card was clicked: cpu or mem

  function gib(b) { var g = b / 1073741824; return g >= 0.995 ? g.toFixed(1) + " GiB" : Math.round(b / 1048576) + " MiB"; }
  function share(p) { return p > 0 && p < 0.1 ? "<0.1%" : p.toFixed(1) + "%"; }

  function loadTasks() {
    return fetch(location.protocol + "//" + location.hostname + ":8796/api", { cache: "no-store" }).then(function (r) { if (!r.ok) throw new Error("HTTP " + r.status); return r.json(); });
  }

  function taskChart(hist, now) {
    var i = taskBy === "cpu" ? 0 : 1, pts = hist.map(function (h) { return h[i]; }).concat([now]), n = 60;
    var xy = pts.slice(-n - 1).map(function (v, k, a) { return ((n - (a.length - 1 - k)) / n * 300).toFixed(1) + "," + (60 - Math.min(100, v) * 0.58).toFixed(1); });
    var first = xy[0].split(",")[0];
    var box = el("div", "task-chart");
    box.innerHTML = '<svg viewBox="0 0 300 61" preserveAspectRatio="none" aria-hidden="true"><path class="g" d="M0 2H300M0 31H300"/>' +
      '<path class="a" d="M' + first + ",61L" + xy.join("L") + 'L300,61Z"/><path class="l" d="M' + xy.join("L") + '"/></svg>';
    var cap = el("div", "stor-cap");
    cap.appendChild(el("span", null, "Last 5 minutes")); cap.appendChild(el("span", null, "Now " + Math.round(now) + "%"));
    box.appendChild(cap);
    return box;
  }

  function renderTasks(box, d) {
    var cpu = taskBy === "cpu", m = d.mem, usedP = m.used / m.total * 100;
    var val = function (a) { return cpu ? a.cpu : a.mem; };
    var apps = d.apps.slice();
    if (!cpu) {
      var rest = m.used - apps.reduce(function (s, a) { return s + a.mem; }, 0);
      if (rest > 0) apps.push({ id: "rest", name: "Linux itself", note: "and memory apps share", cpu: null, mem: rest });
    }
    apps.sort(function (a, b) { return val(b) - val(a); });
    var show = apps.filter(function (a) { return cpu ? a.cpu >= 0.05 : a.mem >= 20 * 1048576; }).slice(0, 14), more = apps.length - show.length;
    var top = show.length ? val(show[0]) : 1;

    var old = box.querySelector(".task-list"), pos = old ? old.scrollTop : 0;
    box.innerHTML = "";
    var sum = el("div", "stor-sum");
    (cpu ? [["In use", d.cpu.toFixed(1) + "%"], ["Temperature", d.temp == null ? "–" : d.temp.toFixed(1) + "°C"], ["Cores", String(d.cores)]]
         : [["In use", gib(m.used)], ["Free", gib(m.free)], ["Total", gib(m.total)]]).forEach(function (t) { sum.appendChild(tile(t[0], t[1])); });
    box.appendChild(sum);
    box.appendChild(taskChart(d.history, cpu ? d.cpu : usedP));

    var list = el("div", "task-list");
    list.tabIndex = 0; list.setAttribute("aria-label", cpu ? "Apps using the CPU" : "Apps using memory");
    show.forEach(function (a) {
      var label = CARDS[a.name] || a.name, src = CARDS[a.name] && findCard(CARDS[a.name]);
      var row = el("div", "stor-row"), ic = el("div", "stor-ic"), pic = src && src.querySelector(".service-icon");
      ic.innerHTML = pic ? iconHTML(label, pic) : APP_SVG;
      var body = el("div", "stor-body"), t = el("div", "stor-top"), meta = el("div", "stor-meta");
      t.appendChild(el("span", "stor-name", label));
      t.appendChild(el("span", "stor-free", cpu ? share(a.cpu) : gib(a.mem)));
      var doing = cpu ? a.topCpu : a.topMem;
      var plain = function (x) { return String(x || "").toLowerCase().replace(/[^a-z0-9]/g, ""); };
      var note = a.note || (doing && plain(label).indexOf(plain(doing).slice(0, 6)) < 0 && plain(doing).indexOf(plain(label).slice(0, 6)) < 0 ? doing : "");
      if (note) meta.appendChild(el("span", null, note));
      var bar = el("div", "stor-bar is-ok"), fill = el("div", "stor-fill");
      fill.style.width = Math.max(1, val(a) / top * 100) + "%";
      bar.appendChild(fill); body.appendChild(t); body.appendChild(bar); if (note) body.appendChild(meta);
      row.appendChild(ic); row.appendChild(body); list.appendChild(row);
    });
    if (!show.length) empty(list, "Nothing is using the CPU right now.");
    box.appendChild(list);
    list.scrollTop = pos;
    if (more > 0) box.appendChild(el("p", "stor-note", more + " more using almost nothing."));
  }

  LIVE["Task Manager"] = { label: "Apps", every: 3000, load: loadTasks, render: renderTasks };

  function openTasks(by) {
    if (!overlay) build();
    if (overlay.hidden) opener = document.activeElement;
    taskBy = by;
    current = { name: "Task Manager" };
    panel.innerHTML = "";
    panel.className = "svc-pop no-stats stor-pop task-pop";
    panel.setAttribute("aria-label", by === "cpu" ? "CPU" : "RAM");
    var hd = el("div", "svc-pop-head"), icon = el("div", "svc-pop-icon"), titles = el("div", "svc-pop-titles");
    icon.innerHTML = by === "cpu" ? CPU_SVG : RAM_SVG;
    titles.appendChild(el("h3", "svc-pop-name", by === "cpu" ? "CPU" : "RAM"));
    titles.appendChild(el("p", "svc-pop-desc", by === "cpu" ? "What is using the processor" : "What is using the memory"));
    var x = el("button", "svc-pop-x"); x.innerHTML = X_SVG;
    x.setAttribute("aria-label", "Close");
    x.addEventListener("click", close);
    hd.appendChild(icon); hd.appendChild(titles); hd.appendChild(x);
    panel.appendChild(hd);

    var live = el("div", "live");
    live.appendChild(loading());
    panel.appendChild(live);

    clearInterval(liveTimer);
    clearInterval(sectionTimer);
    refreshSection();
    sectionTimer = setInterval(refreshSection, LIVE["Task Manager"].every);
    overlay.hidden = false;
    document.documentElement.classList.add("svc-pop-open");
    x.focus();
  }

  // first two tiles of the stats row: CPU and RAM
  function taskTile(t) {
    var tileEl = t.closest && t.closest("#widgets-wrap .information-widget-resource");
    if (!tileEl || !document.contains(tileEl)) return "";
    var wc = document.querySelector("#widgets-wrap .widget-container");
    return ["cpu", "mem"][Array.prototype.indexOf.call(wc.querySelectorAll(".information-widget-resource"), tileEl)] || "";
  }
  document.addEventListener("click", function (e) {
    if (e.defaultPrevented || e.button !== 0) return;
    var by = taskTile(e.target);
    if (!by) return;
    e.preventDefault(); e.stopPropagation();
    openTasks(by);
  }, true);
  (function markTasks(tries) {
    var wc = document.querySelector("#widgets-wrap .widget-container"), all = wc ? wc.querySelectorAll(".information-widget-resource") : [];
    if (all.length > 1) [["cpu", "What is using the CPU"], ["mem", "What is using the RAM"]].forEach(function (p, i) {
      all[i].classList.add("stor-tile");
      all[i].setAttribute("role", "button"); all[i].setAttribute("tabindex", "0"); all[i].setAttribute("aria-label", p[1]);
      all[i].addEventListener("keydown", function (e) { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); openTasks(p[0]); } });
    });
    else if (tries < 80) setTimeout(function () { markTasks(tries + 1); }, 250);
  })(0);

  /* ---------- CPU temperature popup: every core -----------------------------
     Data: scripts/taskman.py, "cores_now": [{n, temp, load}], "limit", and a third number in "history". */
  var TEMP_SVG = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M14 14.500V5a2.500 2.500 0 0 0-5 0v9.500a4.500 4.500 0 1 0 5 0z"/><path d="M11.500 9v8"/><path d="M18 6h2.500M18 10h2.500"/></svg>';

  function deg(t) { return t == null ? "–" : Math.round(t) + "°C"; }

  function renderTemps(box, d) {
    var cores = d.cores_now || [], limit = d.limit || 95, top = cores.reduce(function (a, c) { return !a || c.temp > a.temp ? c : a; }, null);
    box.innerHTML = "";
    var sum = el("div", "stor-sum");
    sum.appendChild(tile("Processor", deg(d.temp)));
    sum.appendChild(tile(top ? "Hottest, core " + top.n : "Busy", top ? deg(top.temp) : Math.round(d.cpu) + "%"));
    sum.appendChild(d.limit ? tile("Slows down at", deg(limit)) : tile("In use", Math.round(d.cpu) + "%"));
    box.appendChild(sum);

    var pts = (d.history || []).map(function (h) { return h[2]; }).filter(function (v) { return v != null; });
    if (pts.length > 1) {
      var lo = Math.min.apply(null, pts), hi = Math.max.apply(null, pts), a = Math.floor((lo - 4) / 10) * 10, b = Math.ceil((hi + 4) / 10) * 10;
      var xy = pts.map(function (v, k) { return (300 - (pts.length - 1 - k) * 5).toFixed(1) + "," + (58 - (v - a) / (b - a) * 54).toFixed(1); });
      var c = el("div", "task-chart");
      c.innerHTML = '<svg viewBox="0 0 300 61" preserveAspectRatio="none" aria-hidden="true"><path class="g" d="M0 4H300M0 31H300"/><path class="a" d="M' + xy[0].split(",")[0] + ",61L" + xy.join("L") + 'L300,61Z"/><path class="l" d="M' + xy.join("L") + '"/></svg>';
      var cap = el("div", "stor-cap");
      cap.appendChild(el("span", null, "Last 5 minutes")); cap.appendChild(el("span", null, "Between " + Math.round(lo) + " and " + deg(hi)));
      c.appendChild(cap); box.appendChild(c);
    }

    head(box, "Cores", cores.length ? "temperature and load" : "", "is-muted");
    box.lastChild.classList.add("live-head-sub");
    if (!cores.length) return empty(box, "This processor reports one temperature for all its cores.");
    var grid = el("div", "cores");
    cores.forEach(function (c) {
      var t = el("div", "core" + (c.temp >= limit - 12 ? " is-hot" : c.temp >= limit - 30 ? " is-warm" : ""));
      t.style.setProperty("--p", Math.max(4, Math.min(100, c.load)) + "%");
      t.appendChild(el("span", null, "Core " + c.n));
      t.appendChild(el("b", null, deg(c.temp)));
      t.appendChild(el("span", null, Math.round(c.load) + "% busy"));
      t.appendChild(el("i"));
      grid.appendChild(t);
    });
    box.appendChild(grid);
  }

  LIVE["Temperature"] = { label: "Cores", every: 3000, load: loadTasks, render: renderTemps };

  function openTemps() {
    openTasks("cpu");
    current = { name: "Temperature" };
    panel.className = "svc-pop no-stats stor-pop";
    panel.setAttribute("aria-label", "CPU temperature");
    panel.querySelector(".svc-pop-icon").innerHTML = TEMP_SVG;
    panel.querySelector(".svc-pop-name").textContent = "CPU temperature";
    panel.querySelector(".svc-pop-desc").textContent = "How warm each core is";
    clearInterval(sectionTimer);
    refreshSection();
    sectionTimer = setInterval(refreshSection, LIVE["Temperature"].every);
  }

  // header() names the tiles; the one called "CPU temp" opens this popup
  function markTemp(r) {
    if (r.__temp || !r.querySelector('[data-l="CPU temp"]')) return;
    r.__temp = true;
    r.classList.add("stor-tile"); r.setAttribute("role", "button"); r.setAttribute("tabindex", "0"); r.setAttribute("aria-label", "Temperature of each core");
    r.addEventListener("click", function (e) { e.stopPropagation(); openTemps(); });
    r.addEventListener("keydown", function (e) { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); openTemps(); } });
  }

  /* ---------- the background follows the clock ------------------------------
     Hour, top colour, bottom colour, two accent colours. In between, the colours blend.
     The cards are dark before DAY_START and after DAY_END. Change the hours or colours here. */
  var DAY_START = 6, DAY_END = 18.5, DAY_SKY = [
    [0, "#05070f", "#0b1022", "#0f4f5e", "#2c2f7d"],          // night
    [5, "#05070f", "#0d1328", "#115766", "#30358a"],
    [5.99, "#16204a", "#2b3566", "#2a7d90", "#5560b4"],       // first light
    [6, "#e6f2ff", "#eef1ff", "#b5ebea", "#c6d2ff"],          // morning
    [10, "#d3e7ff", "#e4e8ff", "#8fe3dc", "#a8c4fd"],
    [15, "#c6defe", "#dfe2ff", "#7cdcd2", "#9dbafb"],         // afternoon
    [18.49, "#bccdfa", "#ecd9f3", "#8fc4ee", "#d0a5e4"],      // sunset
    [18.5, "#1a1d4a", "#35285f", "#22638a", "#6c3f8c"],       // dusk
    [21, "#05070f", "#0b1022", "#0f4f5e", "#2c2f7d"],
    [24, "#05070f", "#0b1022", "#0f4f5e", "#2c2f7d"]
  ];

  function blend(a, b, t) {
    return "#" + [1, 3, 5].map(function (i) {
      var x = parseInt(a.substr(i, 2), 16), y = parseInt(b.substr(i, 2), 16);
      return ("0" + Math.round(x + (y - x) * t).toString(16)).slice(-2);
    }).join("");
  }

  var wasNight;
  function daylight(at) {
    var now = new Date(), h = typeof at === "number" ? at : now.getHours() + now.getMinutes() / 60, k = 1, root = document.documentElement;
    while (k < DAY_SKY.length - 1 && DAY_SKY[k][0] <= h) k++;
    var a = DAY_SKY[k - 1], b = DAY_SKY[k], t = (h - a[0]) / (b[0] - a[0]), night = h < DAY_START || h >= DAY_END;
    var set = function () {
      ["--sky-a", "--sky-b", "--sky-c", "--sky-d"].forEach(function (p, i) { root.style.setProperty(p, blend(a[i + 1], b[i + 1], t)); });
      root.classList.toggle("ice-night", night);
    };
    var flips = wasNight !== night && scene;
    wasNight = night;
    if (flips && document.startViewTransition && !document.hidden && !window.matchMedia("(prefers-reduced-motion: reduce)").matches) document.startViewTransition(set).ready.catch(function () { /* skipped: the colours are set anyway */ });
    else set();
  }

  // the storage tile = the disk resource (cpu, memory, disk order) in the first resources widget
  function storageTile(t) {
    var tileEl = t.closest && t.closest("#widgets-wrap .information-widget-resource");
    if (!tileEl) return null;
    var wc = tileEl.closest(".widget-container");
    var all = wc ? wc.querySelectorAll(".information-widget-resource") : [];
    return all[2] === tileEl ? tileEl : null;
  }

  document.addEventListener("click", function (e) {
    if (e.defaultPrevented || e.button !== 0) return;
    if (!storageTile(e.target)) return;
    e.preventDefault();
    e.stopPropagation();
    openStorage();
  }, true);

  // mark it clickable (cursor, keyboard) once the widgets render
  (function markTile(tries) {
    var wc = document.querySelector("#widgets-wrap .widget-container");
    var t = wc && wc.querySelectorAll(".information-widget-resource")[2];
    if (t) {
      t.classList.add("stor-tile");
      t.setAttribute("role", "button");
      t.setAttribute("tabindex", "0");
      t.setAttribute("aria-label", "Storage details");
      t.addEventListener("keydown", function (e) {
        if (e.key === "Enter" || e.key === " ") { e.preventDefault(); openStorage(); }
      });
    } else if (tries < 80) setTimeout(function () { markTile(tries + 1); }, 250);
  })(0);

  /* ==========================================================================
     The cards. Homepage keeps drawing its own cards and refreshing its own numbers;
     each one gets a drawn face (.ice) on top, and custom.css hides the plain version.
     Numbers come from the hidden original where it has them, and from Homepage's own
     proxy for the rest (now playing, monitors, drops, sleep time, current playlist).
     If this script fails, the plain cards stay visible.
     ========================================================================== */

  function esc(s) { return String(s == null ? "" : s).replace(/[&<>"']/g, function (c) { return "&#" + c.charCodeAt(0) + ";"; }); }
  function plural(n, one, many) { return n + " " + (n === 1 ? one : many || one + "s"); }
  function num(v) { return parseFloat(String(v || "").replace(/[^\d.-]/g, "")); }
  function li(name) { return document.querySelector('#layout-groups li.service[data-name="' + CSS.escape(name) + '"]'); }

  // the name of the group a card sits in, so cards can be moved between groups in services.yaml
  function groupOf(name, fallback) {
    var c = li(name), g = c && c.closest(".services-group"), h = g && g.querySelector(".service-group-name");
    return h ? h.textContent.trim() : fallback;
  }

  // the numbers Homepage shows on a card, by their label: {wanted: "3", queued: "0"}
  function blocks(card) {
    var out = {};
    card.querySelectorAll(".service-block").forEach(function (b) {
      var l = b.querySelector(".service-block-label"), v = b.querySelector(".service-block-value");
      if (l && v && v.textContent.trim() !== "-") out[l.textContent.trim().toLowerCase()] = v.textContent.trim();
    });
    return out;
  }

  /* ---------- drawings --------------------------------------------------- */

  // behind Jellyfin when nothing with a picture is playing
  var FILM = '<svg class="ice-art" viewBox="0 0 700 340" preserveAspectRatio="xMidYMid slice" aria-hidden="true"><defs><linearGradient id="ice-f1" x2="0" y2="1"><stop stop-color="#101a52"/><stop offset=".6" stop-color="#5b4fb5"/><stop offset="1" stop-color="#e59ac0"/></linearGradient><linearGradient id="ice-f2" x2="0" y2="1"><stop stop-color="#5df0d0" stop-opacity="0"/><stop offset="1" stop-color="#5df0d0" stop-opacity=".75"/></linearGradient></defs><rect width="700" height="340" fill="url(#ice-f1)"/><path d="M-20 0Q160 90 300 60T560 70T720 30V130Q600 160 480 118T240 128T-20 110Z" fill="url(#ice-f2)" opacity=".8"/><circle cx="604" cy="138" r="27" fill="#fff4dc"/><path d="M0 232L110 130 170 190 262 92 372 220 450 158 560 236 640 176 700 214V340H0Z" fill="#3c3a92"/><path d="M262 92L300 136 272 150 250 138 228 128ZM110 130L136 156 114 166 90 149Z" fill="#dfe6ff"/><path d="M0 262Q170 214 350 250T700 236V340H0Z" fill="#1b2264"/><g transform="translate(446 168)"><path d="M0 84V34L32 8 64 34V84Z" fill="#0d1440"/><path d="M-9 38L32 2 73 38" fill="none" stroke="#dfe6ff" stroke-width="7" stroke-linecap="round" stroke-linejoin="round"/><rect x="22" y="44" width="20" height="20" fill="#ffd782"/></g></svg>';

  var SKY = '<svg class="ice-art" viewBox="0 0 320 220" preserveAspectRatio="none" aria-hidden="true"><defs><linearGradient id="ice-k"><stop stop-color="#8fd3f7"/><stop offset=".08" stop-color="#2998f5"/><stop offset=".36" stop-color="#55c8e8"/><stop offset=".46" stop-color="#e5b4a8"/><stop offset=".54" stop-color="#6f63bd"/><stop offset=".66" stop-color="#1a2560"/><stop offset=".9" stop-color="#1a2560"/><stop offset="1" stop-color="#7f78bd"/></linearGradient></defs><rect width="320" height="220" fill="url(#ice-k)"/><path d="M0 158Q80 136 160 156T320 150V220H0Z" fill="#123a78" opacity=".85"/><path d="M0 186Q90 168 180 184T320 178V220H0Z" fill="#0a1a4c"/></svg>' +
    '<svg class="ice-art" viewBox="0 0 320 220" aria-hidden="true"><circle cx="92" cy="96" r="19" fill="#ffdf7a"/><path d="M222 70a24 24 0 1 0 26 32 20 20 0 0 1-26-32z" fill="#fff"/></svg>';

  var FLOW = '<svg class="ice-art ice-flow" viewBox="0 0 560 190" preserveAspectRatio="none" aria-hidden="true"><g stroke="#2998f5" stroke-width="5" stroke-dasharray="34 26">' +
    [62, 80, 98].map(function (y, i) { return '<path d="M-20 ' + y + "C140 " + (y - 44) + " 300 " + (y + 44) + " 580 " + (y - 14) + '" style="animation-duration:' + (0.8 + i * 0.25) + 's"/>'; }).join("") + "</g></svg>";

  // a small Wi-Fi sign where each arc is one day, midnight at the left end, today on the outside. Red = offline.
  function wifi(d) {
    var now = d.now || Date.now() / 1000, days = (d.days || []).slice(-7).reverse(), h = "";
    for (var i = 0; i < 7; i++) {
      var x = days[i] || {}, r = 130 - i * 17, d0 = x.d0 || 0, len = (x.d1 - x.d0) || 86400;
      var at = function (t) { var a = (215 + t * 110) * Math.PI / 180; return (150 + Math.cos(a) * r).toFixed(1) + " " + (152 + Math.sin(a) * r).toFixed(1); };
      var arc = function (a, b, cls) { return '<path class="' + cls + '" d="M' + at(a) + "A" + r + " " + r + " 0 0 1 " + at(b) + '"/>'; };
      h += arc(0, 1, "f");
      if (!x.tracked) continue;
      var end = Math.min(1, (now - d0) / len);
      if (end > 0) h += arc(0, end, "u");
      (d.log || []).forEach(function (o) {
        var a = (o.startTs - d0) / len, b = ((o.endTs || now) - d0) / len;
        if (b <= 0 || a >= 1) return;
        a = Math.max(0, a); b = Math.min(1, Math.max(b, a + 0.045));
        h += arc(Math.min(a, 0.955), b, "d");
      });
    }
    return h + '<circle cx="150" cy="150" r="8"/>';
  }

  var PP = { play: '<path d="M8 5.500v13l11-6.500z"/>', pause: '<path d="M7 5h3.600v14H7zM13.400 5H17v14h-3.600z"/>' };

  // these three use a plain symbol in services.yaml; their own pages have a real logo
  var TILE = function (inner, bg) { return "data:image/svg+xml," + encodeURIComponent('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64"><defs><linearGradient id="b" x2="1" y2="1"><stop stop-color="#2998F5"/><stop offset="1" stop-color="#55C8E8"/></linearGradient></defs><rect width="64" height="64" rx="16" fill="' + bg + '"/>' + inner + "</svg>"); };
  var LOGO = {
    "Night sleep": TILE('<path d="M45.5 36.6A15 15 0 1 1 27.4 18.5a11.7 11.7 0 0 0 18.1 18.1z" fill="#fff"/><circle cx="44" cy="17" r="2.2" fill="#fff"/><circle cx="50" cy="25" r="1.4" fill="#fff"/>', "url(#b)"),
    "Speedtest": TILE('<g fill="none" stroke-width="4.5" stroke-linecap="round"><path d="M15 43a18 18 0 1 1 34 0" stroke="#fff" stroke-opacity=".22"/><path d="M15 43a18 18 0 0 1 27-21" stroke="#6FB6FF"/></g><circle cx="42" cy="22" r="3.6" fill="#fff"/>', "#0F1B33"),
    "Internet Outages": TILE('<g fill="none" stroke-width="5" stroke-linecap="round"><path d="M12 27a29 29 0 0 1 40 0" stroke="#fff" stroke-opacity=".28"/><path d="M19.500 35.500a18 18 0 0 1 25 0" stroke="#6FB6FF"/></g><circle cx="32" cy="46" r="4.600" fill="#fff"/>', "#0F1B33")
  };

  function iconHTML(name, iconEl) {
    if (LOGO[name] && !(iconEl && iconEl.querySelector("img"))) return '<img src="' + LOGO[name] + '" alt="">';
    return iconEl ? iconEl.innerHTML : APP_SVG;
  }

  /* ---------- what each card shows ---------------------------------------
     top: extra markup in the name row, body: the rest. data-v marks a text that is
     filled in later, by show(face, {name: value}). */

  var BIG = '<span class="ice-big"><b data-v="n"></b><small data-v="u"></small></span>', SUB = '<span class="ice-sub" data-v="s"></span>';
  var END = '<span class="ice-end">' + BIG + SUB + "</span>";
  var GHOST = '<span class="ice-ghost" aria-hidden="true"></span>';

  function library(what) {
    return { body: GHOST + END, read: function (b) {
      return { n: b[what], u: what, s: plural(num(b.wanted) || 0, "wanted", "wanted") + ", " + (b.queued || 0) + " queued" };
    } };
  }

  var FACE = {
    "Jellyfin": {
      cls: "is-dark", top: '<span class="ice-chip"></span><span class="ice-eq is-tune" aria-hidden="true"><i></i><i></i><i></i><i></i></span>',
      body: '<span class="ice-film">' + FILM + '<span class="ice-shot"></span><i></i></span><span class="ice-end ice-now"></span>',
      read: function (b, f) {
        setHTML(f.querySelector(".ice-chip"), (data.playing > 2 ? "<span><b>" + data.playing + "</b> playing</span>" : "") + ["movies", "series", "episodes"].filter(function (k) { return b[k]; }).map(function (k) { return "<span><b>" + esc(b[k]) + "</b> " + k + "</span>"; }).join(""));
        if (data.sessions) paintJellyfin(data.sessions);
        return {};
      }
    },
    "Sonarr": library("series"),
    "Radarr": library("movies"),
    "Lidarr": library("artists"),
    "Seerr": {
      body: '<span class="ice-end">' + BIG + '<span class="ice-bar3"><i></i><i></i><i></i></span>' + SUB + "</span>",
      read: function (b, f) {
        var done = b.available ? "available" : "completed", v = [b.pending, b.approved, b[done]];
        f.querySelectorAll(".ice-bar3 i").forEach(function (i, k) { var x = num(v[k]) || 0; i.style.flexGrow = Math.sqrt(x); i.hidden = !x; });
        return { n: b.pending, u: "waiting for a yes", s: (b.approved || 0) + " approved, " + (b[done] || 0) + " " + done };
      }
    },
    "qBittorrent": {
      body: FLOW + '<span class="ice-end ice-two"><span><span class="ice-big"><b data-v="n"></b><small data-v="u"></small></span><span class="ice-sub" data-v="s"></span></span>' +
        '<span><span class="ice-big"><b data-v="n2"></b><small data-v="u2"></small></span><span class="ice-sub" data-v="s2"></span></span></span>',
      read: function (b, f) {
        var d = (b.download || "").split(/\s+/), u = (b.upload || "").split(/\s+/);
        f.classList.toggle("is-still", !(num(d[0]) > 0 || num(u[0]) > 0));
        return { n: d[0], u: (d[1] || "") + " down", s: (b.leech || 0) + " downloading", n2: u[0], u2: (u[1] || "") + " up", s2: (b.seed || 0) + " seeding" };
      }
    },
    "Spotify Downloader": {
      cls: "is-spotify is-dark", top: '<span class="ice-eq" aria-hidden="true"><i></i><i></i><i></i></span>',
      body: '<span class="ice-end ice-song"><span class="ice-cover"></span><span class="ice-grow"><b class="ice-title" data-v="t"></b><span class="ice-sub" data-v="p"></span><span class="ice-pr"><i></i></span></span></span>' + END,
      read: function (b, f) {
        var now = data.spotify && data.spotify.now, busy = num(b.active) > 0;
        f.classList.toggle("is-busy", busy); f.classList.toggle("has-song", !!now);
        if (now) {
          setHTML(f.querySelector(".ice-cover"), /^https?:\/\//.test(now.cover || "") ? '<img src="' + esc(now.cover) + '" alt="" referrerpolicy="no-referrer" onerror="this.remove()">' : "");
          f.querySelector(".ice-pr i").style.width = (now.total ? Math.min(100, now.done / now.total * 100) : 0) + "%";
        }
        return { n: b.tracks, u: "songs saved", s: (busy ? plural(num(b.active), "download") + " running, " : "") + plural(num(b.playlists) || 0, "playlist"),
          t: now ? now.name : "", p: now ? (now.total ? now.done + " of " + plural(now.total, "song") : "Getting the list of songs") : "" };
      }
    },
    "Prowlarr": {
      body: END, read: function (b) {
        var bad = (num(b["fail grabs"]) || 0) + (num(b["fail queries"]) || 0);
        return { n: b.grabs, u: "grabs", s: (b.queries || 0) + " searches, " + bad.toLocaleString() + " failed" };
      }
    },
    "FlareSolverr": { body: '<span class="ice-end">' + SUB + "</span>", read: function () { return { s: "Helping Prowlarr past Cloudflare" }; } },
    "Uptime Kuma": {
      body: '<span class="ice-end"><span class="ice-beats"></span>' + BIG + SUB + "</span>",
      noAnswer: "Press for how to set it up",
      read: function (b, f) {
        var m = data.kuma || [], down = m.filter(function (x) { return x.status === 0; });
        setHTML(f.querySelector(".ice-beats"), m.map(function (x) { return '<i class="' + (x.status === 0 ? "is-bad" : x.status === 1 ? "" : "is-wait") + '" title="' + esc(x.name) + '"></i>'; }).join(""));
        f.classList.toggle("is-alert", !!down.length);
        var up = num(b["sites up"]), off = num(b["sites down"]) || 0;
        return { n: b["sites up"], u: isFinite(up) ? "of " + (up + off) + " up" : "", s: down.length ? names(down.map(function (x) { return x.name; })) + (down.length > 1 ? " are down" : " is down") : b.uptime ? b.uptime + " over the last day" : "" };
      }
    },
    "Night sleep": {
      cls: "is-dark", body: SKY + END,
      read: function (b) {
        var s = data.sleep || {}, t = b["sleeps in"], o = { n: t, u: /\d/.test(t || "") ? "left" : "", s: b.uptime ? "On for " + b.uptime : "" };
        if (s.state === "cancelled") { o.n = "Staying on"; o.s = "Tonight's sleep is cancelled"; }
        else if (s.state === "offline") { o.n = "Not running"; o.s = "The sleep timer has stopped"; }
        else if (s.state === "waiting") { if (!o.u) o.n = "Waiting"; o.s = "Someone is still watching"; }
        else if (s.state === "done" || s.state === "off") o.n = "Not tonight";
        else if (s.sleep_at) o.s = new Date(s.sleep_at * 1000).toLocaleTimeString("en-GB", { hour: "2-digit", minute: "2-digit", timeZone: s.tz || undefined }) + (s.wake_hm ? " to " + s.wake_hm : "");
        if (o.n) o.n = o.n.charAt(0).toUpperCase() + o.n.slice(1);
        return o;
      }
    },
    "Speedtest": {
      cls: "is-speed is-dark",
      body: '<span class="ice-lanes">' + ["down", "up", "ping"].map(function (k) { return '<span class="ice-lane" data-k="' + k + '"><b data-v="' + k + '"></b><span data-v="' + k + '-u"></span></span>'; }).join("") + "</span>",
      read: function (b, f) {
        var v = { down: num(b.down), up: num(b.up), ping: num(b.ping) }, top = Math.max(v.down || 0, v.up || 0, 1), o = {};
        f.querySelectorAll(".ice-lane").forEach(function (l) {
          var k = l.getAttribute("data-k"), ok = isFinite(v[k]);
          l.style.setProperty("--w", !ok ? "0%" : k === "ping" ? "52%" : 52 + 36 * v[k] / top + "%");
          l.classList.toggle("is-empty", !ok);
          o[k] = ok ? v[k].toLocaleString(undefined, { maximumFractionDigits: v[k] < 100 ? 1 : 0 }) : "";
          o[k + "-u"] = ok ? { down: "Mbps down", up: "Mbps up", ping: "ms" }[k] : { down: "No test yet", up: "", ping: "" }[k];
        });
        return o;
      }
    },
    "Internet Outages": {
      cls: "is-net", body: '<svg class="ice-wifi" viewBox="36 13 228 150" preserveAspectRatio="xMaxYMax meet" aria-hidden="true"><g></g></svg>' + END,
      read: function (b, f) {
        var d = data.outages, up = (b.internet || "").toUpperCase() !== "DOWN", c = num(b["drops 7d"]);
        f.classList.toggle("is-off", !up);
        if (d && d.hasData) setHTML(f.querySelector(".ice-wifi g"), wifi(d));
        return { n: b.internet ? (up ? "Online" : "Offline") : "", u: "",
          s: !up && d && d.sinceTs ? "For " + dur(Date.now() / 1000 - d.sinceTs) : isFinite(c) ? (c ? plural(c, "drop") : "No drops") + " in 7 days" : "" };
      }
    },
    "Coolify": {
      body: GHOST + END, read: function (b) {
        var l = data.coolify, run = l && l.filter(function (r) { return /^running/.test(r.status || ""); }).length;
        return l ? { n: run, u: "of " + plural(l.length, "app") + " running", s: "" } : { n: b.apps, u: "apps", s: "" };
      }
    }
  };

  // any other card someone adds: its first number big, the next ones under it
  var PLAIN = { body: GHOST + END, read: function (b, f, desc) {
    var k = Object.keys(b);
    return k.length ? { n: b[k[0]], u: k[0], s: k.slice(1, 4).map(function (x) { return b[x] + " " + x; }).join(", ") } : { s: desc };
  } };

  function names(a) { return a.length < 2 ? a.join("") : a.length > 2 ? a.length + " apps" : a.join(" and "); }

  /* ---------- drawing and refreshing ------------------------------------- */

  var still = window.matchMedia("(prefers-reduced-motion: reduce)");

  function setHTML(e, html) { if (e && e.__html !== html) { e.__html = html; e.innerHTML = html; } }

  function show(face, vals) {
    Object.keys(vals).forEach(function (k) {
      var e = face.querySelector('[data-v="' + k + '"]'), t = vals[k] == null ? "" : String(vals[k]);
      if (!e || e.textContent === t) return;
      var first = !e.textContent;
      e.textContent = t;
      // a number that changed slides in softly
      if (!first && e.tagName === "B" && !still.matches && e.animate)
        e.animate([{ transform: "translateY(5px)", opacity: 0.25 }, { transform: "none", opacity: 1 }], { duration: 420, easing: "cubic-bezier(.2,.8,.2,1)" });
    });
  }

  // "", "ok", "wait" or "bad", from the container dot Homepage draws
  function health(card) {
    var d = card.querySelector(".docker-status, .site-monitor-status, .ping-status"), c = d ? d.className : "";
    return !d ? "" : /exited|unhealthy|not-found|dead|-down/.test(c) ? "bad" : /running|-healthy|-up/.test(c) ? "ok" : /starting|restarting|paused|partial/.test(c) ? "wait" : "";
  }

  function face(item) {
    var card = item.querySelector(".service-card"), f = card.querySelector(":scope > .ice");
    if (f) return f;
    var name = item.getAttribute("data-name"), def = FACE[name] || PLAIN, link = card.querySelector("a[href]");
    f = el("div", "ice " + (def.cls || ""));
    f.innerHTML = '<span class="ice-nm"><span class="ice-ic">' + iconHTML(name, card.querySelector(".service-icon")) + "</span><span class=\"ice-name\">" + esc(name) + "</span>" + (def.top || "") + '<em class="ice-dot" hidden></em></span>' + def.body;
    var g = f.querySelector(".ice-ghost");
    if (g) g.innerHTML = f.querySelector(".ice-ic").innerHTML;
    // one link over the whole card: click opens the popup, Ctrl or middle click the app itself
    var hit = el(link ? "a" : "button", "ice-hit");
    if (link) { hit.href = link.href; hit.target = "_blank"; hit.rel = "noreferrer"; } else hit.type = "button";
    hit.setAttribute("aria-label", name + ", details");
    hit.setAttribute("aria-haspopup", "dialog");
    f.appendChild(hit);
    card.appendChild(f);
    return f;
  }

  function paint() {
    if (document.hidden) return;
    var items = Array.prototype.slice.call(document.querySelectorAll("#layout-groups li.service")), bad = [], known = false;
    if (!items.length) return;
    items.forEach(function (item) {
      var card = item.querySelector(".service-card"), name = item.getAttribute("data-name"), f = face(item), def = FACE[name] || PLAIN;
      var waiting = Array.prototype.some.call(card.querySelectorAll(".service-block-value"), function (v) { return v.textContent.trim() === "-"; });
      if (FACE[name] && name !== "Jellyfin" && name !== "FlareSolverr" && !card.querySelector(".service-block, :scope > details")) waiting = true;
      if (waiting && Date.now() - (f.__since = f.__since || Date.now()) < 30000) return;       // still loading: leave the card as it is
      var b = blocks(card), failed = !!card.querySelector(":scope > details"), desc = card.querySelector(".service-description");
      if (failed && !Object.keys(b).length) {
        def.read({}, f, "");
        show(f, { n: "", u: "", s: def.noAnswer || "Not answering", n2: "", u2: "", s2: "", down: "", "down-u": "Not answering" });
      } else if (Object.keys(b).length || name === "FlareSolverr" || !card.querySelector(".service-block"))
        show(f, def.read(b, f, desc ? desc.textContent : ""));
      f.classList.toggle("is-failed", failed);
      var h = health(card), dot = f.querySelector(".ice-dot");
      if (h) known = true;
      if (h === "bad") bad.push(name);
      dot.hidden = !h; dot.className = "ice-dot is-" + h; dot.title = { ok: "Running", wait: "Starting", bad: "Not running" }[h] || "";
    });
    (data.kuma || []).forEach(function (m) { known = true; if (m.status === 0 && bad.indexOf(m.name) < 0) bad.push(m.name); });
    arrange(items);
    header(known, bad);
    document.documentElement.classList.add("ice-on");
  }

  /* ---------- layout: which card goes where ------------------------------
     Jellyfin beside the library apps, then the wide cards, then a row of small ones.
     Works with whatever is installed. 60 columns, so 2, 3, 4 and 5 cards all divide evenly. */

  var WIDE = ["qBittorrent", "Spotify Downloader"], SIDE = ["Prowlarr", "FlareSolverr"], LIB = ["Sonarr", "Radarr", "Lidarr", "Seerr"];

  function arrange(items) {
    var key = items.map(function (i) { return i.getAttribute("data-name"); }).join("|"), grid = document.getElementById("layout-groups");
    if (grid.__plan === key && items.every(function (i) { return i.hasAttribute("data-slot"); })) return;
    grid.__plan = key;
    // Homepage forces this box to "block" from a CSS layer, which only an inline style can undo
    items.forEach(function (i) { var p = i.parentElement.parentElement; if (p !== grid) p.style.setProperty("display", "contents", "important"); });
    var by = {}, rest = [];
    items.forEach(function (i) { by[i.getAttribute("data-name")] = i; });
    var take = function (list) { return list.filter(function (n) { return by[n]; }).map(function (n) { return by[n]; }); };
    var hero = by["Jellyfin"], lib = take(LIB), wide = take(WIDE), side = take(SIDE);
    items.forEach(function (i) { if (i !== hero && lib.concat(wide, side).indexOf(i) < 0) rest.push(i); });
    if (rest.length === 1 && wide.length === 1) wide.push(rest.pop());        // one small card left: no row of its own
    else if (rest.length < 2 || !wide.length) { rest = rest.concat(side); side = []; }

    var order = 0, row = 1, rows = [];
    function place(i, slot, c, w, r, h, tab, tel) {
      i.setAttribute("data-slot", slot);
      i.style.setProperty("--col", c + " / span " + w); i.style.setProperty("--row", r + " / span " + (h || 1));
      i.style.setProperty("--tab", tab); i.style.setProperty("--tel", tel); i.style.setProperty("--n", order); i.style.order = order++;
    }
    // the last card of an odd number fills its line on tablets and phones
    var odd = function (k, n) { return n % 2 && k === n - 1 ? 60 : 30; };

    if (hero || lib.length) {
      var half = hero && lib.length ? 30 : 60;
      if (hero) place(hero, "hero", 1, half, row, 2, 60, 60);
      lib.forEach(function (i, k) {
        var n = lib.length;
        if (!hero) place(i, "lib", 1 + k * 60 / n, 60 / n, row, 2, odd(k, n), odd(k, n));
        else if (n > 2) place(i, "lib", 31 + (k % 2) * 15, n === 3 && k === 2 ? 30 : 15, row + (k > 1), 1, odd(k, n), odd(k, n));
        else place(i, "lib", 31, 30, row + k, n === 1 ? 2 : 1, odd(k, n), odd(k, n));
      });
      rows.push("var(--ra)", "var(--ra)"); row += 2;
    }
    if (wide.length) {
      var stack = wide.length > 1 && side.length > 1, cols = side.length ? (wide.length > 1 ? [25, 20] : [60 - 15 * side.length]) : wide.length > 1 ? [33, 27] : [60], c = 1;
      wide.forEach(function (i, k) { place(i, "wide", c, cols[k], row, 2, odd(k, wide.length), 60); c += cols[k]; });
      side.forEach(function (i, k) { place(i, stack && k ? "slim" : "side", stack ? c : c + k * 15, 15, row + (stack ? k : 0), stack ? 1 : 2, odd(k, side.length), odd(k, side.length)); });
      rows.push("var(--rb)", "var(--rs)"); row += 2;
    }
    // more than five: the drawn cards get a full row, the plain ones a low row under it
    var low = rest.length > 5 ? rest.filter(function (i) { var n = i.getAttribute("data-name"); return !FACE[n] || n === "Coolify"; }) : [];
    var tall = rest.filter(function (i) { return low.indexOf(i) < 0; });
    if (tall.length < 2 || tall.length > 5 || low.length > 5) { tall = rest; low = []; }
    function line(list, slot, size) {
      var per = list.length > 5 ? Math.ceil(list.length / 2) : list.length;
      list.forEach(function (i, k) {
        var r = Math.floor(k / per), n = Math.min(per, list.length - r * per), w = Math.floor(60 / n);
        place(i, slot, 1 + (k - r * per) * w, w, row + r, 1, odd(k, list.length), odd(k, list.length));
        if (k % per === 0) rows.push(size);
      });
      row += per ? Math.ceil(list.length / per) : 0;
    }
    line(tall, "foot", "var(--rc)"); line(low, "low", "var(--rp)");
    document.documentElement.classList.toggle("ice-low", !!low.length);
    grid.style.setProperty("--rows", rows.join(" "));
    phone(items, grid, hero, lib, wide);
  }

  /* Phones get the same picture as a computer, smaller: a big Jellyfin with cards stacked beside it,
     the other drawn cards in mixed widths, and the small tools as a few slim buttons at the bottom.
     Every card is placed, whatever is installed. --pc / --pr = column and row, out of 60 columns. */
  function phone(items, grid, hero, lib, wide) {
    var row = 1, rows = [];
    function put(i, c, w, h, slot) {
      i.style.setProperty("--pc", c + " / span " + w); i.style.setProperty("--pr", row + " / span " + h); i.setAttribute("data-pslot", slot);
    }
    function line(list, widths, slot) {
      var c = 1;
      list.forEach(function (i, k) { put(i, c, widths[k], 1, slot); c += widths[k]; });
      rows.push("var(--p-" + slot + ")"); row++;
    }
    function pairs(list, slot, splits) {
      for (var k = 0; k < list.length; k += 2) line(list.slice(k, k + 2), k + 1 < list.length ? splits[(k / 2) % splits.length] : [60], slot);
    }
    var beside = hero && lib.length > 1 ? lib.slice(0, 2) : [];
    if (hero) {
      put(hero, 1, beside.length ? 37 : 60, 2, "hero");
      beside.forEach(function (i) { put(i, 38, 23, 1, "hero"); rows.push("var(--p-hero)"); row++; });
      if (!beside.length) { rows.push("var(--p-hero)", "var(--p-hero)"); row += 2; }
    }
    pairs(lib.slice(beside.length), "lib", [[23, 37]]);
    pairs(wide, "wide", [[27, 33]]);
    var rest = items.filter(function (i) { return i !== hero && lib.concat(wide).indexOf(i) < 0; }), name = function (i) { return i.getAttribute("data-name"); };
    var small = function (i) { return !FACE[name(i)] || /^(Coolify|Prowlarr|FlareSolverr)$/.test(name(i)); };
    pairs(rest.filter(function (i) { return !small(i); }), "foot", [[27, 33], [33, 27]]);
    // up to three on a line, the longest names where there is most room
    var chips = rest.filter(small).sort(function (a, b) { return name(a).length - name(b).length; });
    for (var left = Math.ceil(chips.length / 3); left > 0; left--) {
      var n = Math.ceil(chips.length / left);
      line(chips.splice(0, n), [60 / n, 60 / n, 60 / n], "chip");
    }
    grid.style.setProperty("--trows", rows.join(" "));
  }

  /* ---------- top: title and the numbers as little tanks ------------------ */

  function header(known, bad) {
    var top = document.getElementById("information-widgets");
    if (!top) return;
    var t = document.getElementById("ice-title");
    if (!t) {
      t = el("div"); t.id = "ice-title";
      t.innerHTML = '<h1></h1><p aria-live="polite"></p>';
      top.insertBefore(t, top.firstChild);
    }
    var set = function (e, s) { if (e.textContent !== s) e.textContent = s; };
    set(t.firstChild, document.title || "Media Server");
    var off = data.outages && data.outages.state === "DOWN";
    if (off) bad = bad.filter(function (n) { return !/internet/i.test(n); });
    set(t.lastChild, bad.length ? names(bad) + (bad.length > 1 ? " are down" : " is down") + (off ? ", and so is the internet" : "") : off ? "The internet is down" : known ? "Everything is up" : "");
    t.classList.toggle("is-bad", !!(bad.length || off));

    var free = 0;
    top.querySelectorAll(".information-widget-resource").forEach(function (r) {
      var v = r.querySelector(".resource-value"), l = v && v.nextElementSibling, bar = r.querySelector(".resource-usage > div");
      if (!l) return;
      var s = l.textContent.trim(), k = s.toLowerCase(), dry = /^up(time)?$/.test(k) || k === "temp";
      if (k === "free") s = free++ ? "disk free" : "memory free";
      else if (/^up(time)?$/.test(k)) s = "running";
      else if (k === "temp") s = "CPU temp";
      if (l.getAttribute("data-l") !== s) l.setAttribute("data-l", s);
      markTemp(r);
      r.style.setProperty("--l", bar && !dry ? bar.style.width || "0%" : "0%");
    });
    top.querySelectorAll('[class*="information-widget-openmeteo"] .widget-inner-text').forEach(function (w) {
      var a = w.children[0], b = w.children[1], m = a && /^(.*), ([^,]+)$/.exec(a.textContent.trim());
      if (!b) return;
      w.setAttribute("data-t", m ? m[2] : a.textContent.trim());
      w.setAttribute("data-w", b.textContent.trim().toLowerCase());
      w.setAttribute("data-s", m ? m[1] + ", " + b.textContent.trim().toLowerCase() : b.textContent.trim());
    });
  }

  /* ---------- the backdrop: a pale sky with soft pools of colour ----------- */

  var scene, skyKey;

  function sky() {
    var W = window.innerWidth, H = window.innerHeight, key = W + "x" + H, h = "";
    if (key === skyKey) return;
    skyKey = key;
    if (!scene) {
      scene = document.createElementNS("http://www.w3.org/2000/svg", "svg"); scene.id = "ice-sky-back"; scene.setAttribute("aria-hidden", "true"); scene.setAttribute("preserveAspectRatio", "none");
      document.body.appendChild(scene);
    }
    // soft pools of colour: cx, cy, rx, ry as parts of the screen
    [["c", 0, .12, .5, .6], ["d", 1, .3, .5, .62], ["c", .82, 1.02, .55, .5], ["d", .1, .95, .42, .5]].forEach(function (g) {
      h += '<ellipse cx="' + W * g[1] + '" cy="' + H * g[2] + '" rx="' + W * g[3] + '" ry="' + H * g[4] + '" fill="url(#ice-' + g[0] + ')"/>';
    });
    var pool = function (c) { return '<radialGradient id="ice-' + c + '"><stop style="stop-color:var(--sky-' + c + ')"/><stop offset=".45" stop-opacity=".62" style="stop-color:var(--sky-' + c + ')"/><stop offset="1" stop-opacity="0" style="stop-color:var(--sky-' + c + ')"/></radialGradient>'; };
    scene.setAttribute("viewBox", "0 0 " + W + " " + H);
    scene.innerHTML = '<defs><linearGradient id="ice-sky" x2="0" y2="1"><stop style="stop-color:var(--sky-a)"/><stop offset="1" style="stop-color:var(--sky-b)"/></linearGradient>' + pool("c") + pool("d") + '</defs><rect width="' + W + '" height="' + H + '" fill="url(#ice-sky)"/>' + h;
  }

  /* ---------- Jellyfin: what is playing, on the card ----------------------- */

  function picture(it) {
    var id = (it.BackdropImageTags || []).length ? it.Id : (it.ParentBackdropImageTags || []).length ? it.ParentBackdropItemId : "";
    return id ? location.protocol + "//" + location.hostname + ":8096/Items/" + encodeURIComponent(id) + "/Images/Backdrop?fillWidth=1000&quality=85" : "";
  }

  function playing(sessions) {
    return (Array.isArray(sessions) ? sessions : []).filter(function (s) { return s.NowPlayingItem && s.UserName; }).sort(function (a, b) {
      return !!(a.PlayState || {}).IsPaused - !!(b.PlayState || {}).IsPaused || String(a.Id).localeCompare(String(b.Id));
    });
  }

  function paintJellyfin(sessions) {
    var item = li("Jellyfin"), f = item && item.querySelector(".ice");
    if (!f) return;
    var all = playing(sessions), now = all.slice(0, 2), box = f.querySelector(".ice-now");
    var can = !!item.querySelector("svg.cursor-pointer");      // media control can be switched off in services.yaml
    setHTML(box, now.length ? now.map(function (s) {
      var it = s.NowPlayingItem, p = !!(s.PlayState || {}).IsPaused, left = Math.max(0, Math.round(((it.RunTimeTicks || 0) - ((s.PlayState || {}).PositionTicks || 0)) / 6e8));
      var main = it.Type === "Episode" && it.SeriesName ? it.SeriesName : it.Name;
      var more = it.Type === "Episode" && it.IndexNumber != null ? (it.ParentIndexNumber != null ? "season " + it.ParentIndexNumber + " " : "") + "episode " + it.IndexNumber : it.Type === "Audio" ? (it.Artists || [])[0] : it.RunTimeTicks ? left + " min left" : "";
      return '<span class="ice-st"><span class="ice-line"><b class="ice-title">' + esc(main) + "</b>" +
        (can ? '<button type="button" class="ice-pp" data-id="' + esc(s.Id) + '" data-do="' + (p ? "Unpause" : "Pause") + '" aria-label="' + (p ? "Play " : "Pause ") + esc(main) + '"><svg viewBox="0 0 24 24" aria-hidden="true">' + (p ? PP.play : PP.pause) + "</svg></button>" : "") +
        '</span><span class="ice-sub">' + esc([p ? "Paused" : s.DeviceName, more].filter(Boolean).join(", ")) + '</span><span class="ice-pr"><i></i></span></span>';
    }).join("") : '<span class="ice-st"><b class="ice-title">Nobody is watching</b></span>');
    box.classList.toggle("is-one", now.length < 2);
    box.querySelectorAll(".ice-pr i").forEach(function (i, k) {
      var s = now[k]; i.style.width = Math.min(100, (s.PlayState.PositionTicks || 0) / (s.NowPlayingItem.RunTimeTicks || 1) * 100) + "%";
    });
    data.playing = all.length;
    // the bars move while anyone is playing, freeze when everyone has paused, and go when nobody is watching
    var moving = all.some(function (s) { return !(s.PlayState || {}).IsPaused; });
    f.classList.toggle("is-playing", moving); f.classList.toggle("is-paused", !!all.length && !moving);

    // backdrop of the first one that has a picture; the drawing stays when there is none or it fails
    var src = now.map(function (s) { return picture(s.NowPlayingItem); }).filter(Boolean)[0] || "", shot = f.querySelector(".ice-shot");
    if (shot.__src === src) return;
    shot.__src = src;
    if (!src) return shot.classList.remove("is-in");
    var img = new Image();
    img.onload = function () { if (shot.__src === src) { shot.style.backgroundImage = 'url("' + src + '")'; shot.classList.add("is-in"); } };
    img.onerror = function () { if (shot.__src === src) shot.classList.remove("is-in"); };
    img.src = src;
  }

  function playPause(btn) {
    btn.disabled = true;
    fetch(proxy(groupOf("Jellyfin", "Media"), "Jellyfin", btn.getAttribute("data-do") + "V2") + "&segments=" + encodeURIComponent(JSON.stringify({ sessionId: btn.getAttribute("data-id") })), { method: "POST" })
      .catch(function () {}).then(function () { setTimeout(function () { btn.disabled = false; poll.jellyfin(); }, 700); });
  }

  /* ---------- data the plain cards don't show ------------------------------ */

  var data = {}, poll = {};

  function feed(key, name, every, endpoint, use) {
    poll[key] = function () {
      if (document.hidden || !li(name)) return;
      getJSON(proxy(groupOf(name), name, endpoint)).then(use || function (d) { data[key] = d; }, function () { if (key !== "jellyfin") data[key] = null; }).then(paint);
    };
    poll[key]();
    setInterval(poll[key], every);
  }

  function startFeeds() {
    feed("jellyfin", "Jellyfin", 5000, "SessionsV2", function (d) { data.sessions = d; });
    feed("spotify", "Spotify Downloader", 10000);
    feed("sleep", "Night sleep", 30000);
    feed("outages", "Internet Outages", 60000);
    feed("coolify", "Coolify", 60000, "", function (d) { data.coolify = Array.isArray(d) ? d : null; });
    var mons = null;
    feed("monitors", "Uptime Kuma", 300000, "status_page", function (d) {
      mons = []; (d.publicGroupList || []).forEach(function (g) { mons = mons.concat(g.monitorList || []); });
      if (!data.kuma) poll.kuma();
    });
    feed("kuma", "Uptime Kuma", 30000, "heartbeat", function (d) {
      data.kuma = mons && mons.map(function (m) { var l = (d.heartbeatList || {})[m.id] || [], x = l[l.length - 1]; return { name: m.name, status: x ? x.status : null }; });
    });
  }

  /* ---------- start: once Homepage has finished building its page ---------- */

  (function start(tries) {
    var c = document.querySelector("#layout-groups .service-card");
    var ready = c && Object.keys(c).some(function (k) { return k.indexOf("__react") === 0; });
    if (!ready && !(c && tries > 60)) { if (tries < 1200) setTimeout(function () { start(tries + 1); }, 50); return; }
    daylight(); setInterval(daylight, 60000); paint(); sky(); startFeeds();
    setInterval(paint, 2000);
    var t;
    window.addEventListener("resize", function () { clearTimeout(t); t = setTimeout(sky, 80); });
    document.addEventListener("visibilitychange", function () { if (!document.hidden) { paint(); Object.keys(poll).forEach(function (k) { poll[k](); }); } });
  })(0);

  // deep link: /#svc=Sonarr opens that service's popup once the cards have rendered
  function fromHash() {
    var m = /(?:^#|&)svc=([^&]+)/.exec(location.hash);
    if (!m) return;
    var name = decodeURIComponent(m[1]);
    if (name === "Storage") return openStorage();
    var tries = 0;
    (function wait() {
      var card = findCard(name);
      if (card) open(card);
      else if (tries++ < 60) setTimeout(wait, 250);
    })();
  }
  window.addEventListener("hashchange", fromHash);
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", fromHash);
  else fromHash();
})();
