/* Service details popup
   Click a service card -> popup with what the service is for, live stats, address and an Open button.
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

  var overlay, panel, liveTimer, sectionTimer, current;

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
      load: function () { return getJSON(proxy("Media", "Jellyfin", "SessionsV2")); },
      render: renderJellyfin
    },
    "Internet Outages": {
      label: "Connection", every: 30000, hideStats: true,
      load: function () { return getJSON(proxy("Monitoring", "Internet Outages")); },
      render: renderOutages
    },
    "Coolify": {
      label: "Deployed apps", every: 15000, hideStats: true,
      load: function () { return getJSON(proxy("Monitoring", "Coolify")); },
      render: renderCoolify
    },
    "Uptime Kuma": {
      label: "Monitors", every: 30000, hideStats: true,
      load: function () {
        return Promise.all([
          getJSON(proxy("Monitoring", "Uptime Kuma", "status_page")),
          getJSON(proxy("Monitoring", "Uptime Kuma", "heartbeat"))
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
    if (!card || !box) return;
    var parts = Array.prototype.filter.call(card.children, function (c) {
      return !c.classList.contains("service-title");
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
    if (iconEl) icon.innerHTML = iconEl.innerHTML;
    var titles = el("div", "svc-pop-titles");
    titles.appendChild(el("h3", "svc-pop-name", name));
    if (descEl) titles.appendChild(el("p", "svc-pop-desc", descEl.textContent));
    var x = el("button", "svc-pop-x", "×");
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
    var closeBtn = el("button", "svc-pop-btn svc-pop-btn-ghost", "Close");
    closeBtn.addEventListener("click", close);
    actions.appendChild(closeBtn);
    if (href) {
      var go = el("a", "svc-pop-btn svc-pop-btn-primary", "Open " + name + " ↗");
      go.href = href;
      go.target = "_blank";
      go.rel = "noreferrer";
      go.addEventListener("click", function () { go.textContent = "Opening " + name + "…"; go.classList.add("is-opening"); setTimeout(function () { if (go.isConnected) close(); }, 1200); });
      actions.appendChild(go);
    }
    panel.appendChild(actions);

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
    (panel.querySelector(".svc-pop-btn-primary") || closeBtn).focus();
  }

  function close() {
    if (!overlay) return;
    overlay.hidden = true;
    current = null;
    clearInterval(liveTimer);
    clearInterval(sectionTimer);
    document.documentElement.classList.remove("svc-pop-open");
  }

  document.addEventListener("click", function (e) {
    if (e.defaultPrevented || e.button !== 0 || e.ctrlKey || e.metaKey || e.shiftKey || e.altKey) return;
    var card = e.target.closest && e.target.closest("#layout-groups .service-card");
    if (!card) return;
    // let the in-card controls (e.g. Jellyfin pause / stop) keep working
    var a = e.target.closest("a");
    if (!a && e.target.closest("button, svg, input, select")) return;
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
    current = { name: "Storage" };
    panel.innerHTML = "";
    panel.className = "svc-pop no-stats stor-pop";
    var hd = el("div", "svc-pop-head");
    var icon = el("div", "svc-pop-icon"); icon.innerHTML = HDD_SVG;
    var titles = el("div", "svc-pop-titles");
    titles.appendChild(el("h3", "svc-pop-name", "Storage"));
    titles.appendChild(el("p", "svc-pop-desc", "Free space on every media disk"));
    var x = el("button", "svc-pop-x", "×");
    x.setAttribute("aria-label", "Close");
    x.addEventListener("click", close);
    hd.appendChild(icon); hd.appendChild(titles); hd.appendChild(x);
    panel.appendChild(hd);
    panel.setAttribute("aria-label", "Storage");

    var live = el("div", "live");
    head(live, "Media pool");
    live.appendChild(loading());
    panel.appendChild(live);

    var actions = el("div", "svc-pop-actions");
    var closeBtn = el("button", "svc-pop-btn svc-pop-btn-ghost stor-close", "Close");
    closeBtn.addEventListener("click", close);
    actions.appendChild(closeBtn);
    panel.appendChild(actions);

    clearInterval(liveTimer);
    clearInterval(sectionTimer);
    refreshSection();
    sectionTimer = setInterval(refreshSection, LIVE.Storage.every);
    overlay.hidden = false;
    document.documentElement.classList.add("svc-pop-open");
    closeBtn.focus();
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
      if (pic) ic.innerHTML = pic.innerHTML; else ic.innerHTML = APP_SVG;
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
    taskBy = by;
    current = { name: "Task Manager" };
    panel.innerHTML = "";
    panel.className = "svc-pop no-stats stor-pop task-pop";
    panel.setAttribute("aria-label", by === "cpu" ? "CPU" : "RAM");
    var hd = el("div", "svc-pop-head"), icon = el("div", "svc-pop-icon"), titles = el("div", "svc-pop-titles");
    icon.innerHTML = by === "cpu" ? CPU_SVG : RAM_SVG;
    titles.appendChild(el("h3", "svc-pop-name", by === "cpu" ? "CPU" : "RAM"));
    titles.appendChild(el("p", "svc-pop-desc", by === "cpu" ? "What is using the processor" : "What is using the memory"));
    var x = el("button", "svc-pop-x", "×");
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


/* Auto-fit: on PC (>=1100px wide) shrink the page just enough that
   everything fits the window, then switch scrolling off (CSS: html.fit-ok).
   Re-fits on resize and whenever widgets load or change size. Never enlarges
   beyond the CSS screen-size scale (--z); phones keep normal scrolling. */
(function () {
  if (window.__autoFit) return;
  window.__autoFit = true;
  var root = document.documentElement, busy = false, timer, cap = 1, tries = 0;
  // no double render. CSS keeps the page hidden (>=1100px) until
  // html.fit-ready; the last fit for this window size is re-applied at once.
  function key() { return "hp-zfit:" + window.innerWidth + "x" + window.innerHeight; }
  try { var saved = localStorage.getItem(key()); if (saved && window.innerWidth >= 1100) root.style.setProperty("--zfit", saved); } catch (e) {}
  function reveal() { root.classList.add("fit-ready"); }

  function container() { return document.querySelector("#inner_wrapper > .container"); }

  function fit(force) {
    var c = container();
    if (!c || busy) return;
    if (window.innerWidth < 1100) {
      root.style.removeProperty("--zfit");
      root.classList.remove("fit-ok");
      reveal();
      return;
    }
    busy = true;
    var cur = parseFloat(getComputedStyle(root).getPropertyValue("--zfit")) || 1;
    var shown = c.getBoundingClientRect().height;          // height at the current fit
    var natural = shown / cur;                              // height at fit = 1
    var avail = window.innerHeight - 2;
    var next = Math.min(1, avail / natural);
    next = Math.max(0.55, Math.floor(next * 100) / 100);    // 1% steps, never unreadable
    // hysteresis so live values (CPU/RAM ticking) can't make the
    // page pulse: shrink only if it really overflows, grow only by >= 3%.
    var overflow = shown > avail + 1;
    if (!force && !overflow && next - cur < 0.03) next = cur;
    // A size that overflowed is not tried again until the window is
    // resized. A bigger page can wrap a number onto a second line, get too tall,
    // shrink, unwrap, grow again... and bounced between two sizes forever.
    if (overflow) cap = Math.min(cap, next);
    next = Math.min(next, cap);
    if (Math.abs(next - cur) > 0.004) root.style.setProperty("--zfit", String(next));
    try { localStorage.setItem(key(), String(Math.abs(next - cur) > 0.004 ? next : cur)); } catch (e) {}
    // only lock scrolling if the content really fits now
    requestAnimationFrame(function () {
      var fits = container() && container().getBoundingClientRect().height <= window.innerHeight + 1;
      root.classList.toggle("fit-ok", !!fits);
      busy = false;
      if (!fits && tries++ < 4) return fit(false);   // settle before showing the page
      tries = 0;
      reveal();
    });
  }
  function soon() { clearTimeout(timer); timer = setTimeout(function () { fit(false); }, 120); }
  function resized() { clearTimeout(timer); timer = setTimeout(function () { cap = 1; fit(true); }, 120); }

  window.addEventListener("resize", resized);
  function start() {
    fit(true);                   // first fit right away, no debounce
    setTimeout(reveal, 1500);    // safety net: never stay hidden
    var c = container();
    if (c && "ResizeObserver" in window) new ResizeObserver(soon).observe(c);
    // no MutationObserver: live widget values change the DOM every few seconds
    // and used to trigger a refit each time. Late-loading content is caught by
    // the ResizeObserver plus two settle passes.
    setTimeout(function () { fit(true); }, 1200);
    setTimeout(function () { fit(true); }, 4000);
  }
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", start);
  else start();
})();

/* Life: marks what is happening right now so custom.css can show it.
   Reads the numbers already on the page every 2 s; makes no requests of its own. */
(function () {
  if (window.__life) return;
  window.__life = true;
  var still = window.matchMedia("(prefers-reduced-motion: reduce)");
  var seen = new WeakMap();

  function mark(el, name, value) {
    if (!el) return;
    if (value) { if (el.getAttribute(name) !== value) el.setAttribute(name, value); }
    else if (el.hasAttribute(name)) el.removeAttribute(name);
  }
  function card(name) { return document.querySelector('#inner_wrapper li.service[data-name="' + name + '"]'); }
  function block(li, label) {
    return li && Array.prototype.filter.call(li.querySelectorAll(".service-block"), function (b) {
      var l = b.querySelector(".service-block-label");
      return l && l.textContent.trim().toLowerCase() === label;
    })[0];
  }
  function value(b) { var v = b && b.querySelector(".service-block-value"); return v ? v.textContent.trim() : ""; }

  function tick() {
    if (document.hidden) return;
    document.querySelectorAll("#inner_wrapper li.service").forEach(function (li, i) {
      if (li.style.getPropertyValue("--n") !== String(i)) li.style.setProperty("--n", i);
    });

    // a number that changed slides in softly
    document.querySelectorAll("#inner_wrapper .service-block-value").forEach(function (v) {
      var t = v.textContent, old = seen.get(v);
      seen.set(v, t);
      if (old !== undefined && old !== t && !still.matches && v.animate)
        v.animate([{ transform: "translateY(5px)", opacity: 0.25 }, { transform: "none", opacity: 1 }], { duration: 420, easing: "cubic-bezier(.2,.8,.2,1)" });
    });

    // Jellyfin: the bars move while anyone is playing and freeze while everyone is paused.
    // Homepage draws the button you could press: a play triangle means that stream is paused.
    var jf = card("Jellyfin"), streams = jf && /\d+:\d\d/.test(jf.textContent) ? Array.prototype.slice.call(jf.querySelectorAll("svg.cursor-pointer path")) : [];
    var paused = streams.length && streams.every(function (p) { return /^m11\.596/i.test(p.getAttribute("d") || ""); });
    mark(jf, "data-playing", !streams.length ? "" : paused ? "paused" : "1");

    var qb = card("qBittorrent");
    [["download", "down"], ["upload", "up"]].forEach(function (p) {
      var b = block(qb, p[0]);
      mark(b, "data-flow", parseFloat(value(b)) > 0 ? p[1] : "");
    });

    var down = block(card("Uptime Kuma"), "sites down");
    mark(down, "data-mood", parseFloat(value(down)) > 0 ? "bad" : "");
    var net = block(card("Internet Outages"), "internet"), s = value(net).toUpperCase();
    mark(net, "data-mood", s === "UP" ? "good" : s === "DOWN" ? "bad" : "");
  }
  tick();
  setInterval(tick, 2000);
  document.addEventListener("visibilitychange", tick);
})();
