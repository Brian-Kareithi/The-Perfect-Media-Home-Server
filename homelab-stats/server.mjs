// Public-safe homelab stats API.
// Reads Homepage's services.yaml for service list + widget credentials,
// queries each app over the docker network, and returns only aggregate
// numbers, names and descriptions. No hrefs, hostnames or keys leave here.

import http from "node:http";
import fs from "node:fs/promises";
import crypto from "node:crypto";
import YAML from "yaml";

const PORT = Number(process.env.PORT ?? 8787);
const TOKEN = process.env.STATS_TOKEN ?? "";
const SERVICES_FILE = process.env.SERVICES_FILE ?? "/config/services.yaml";
const DISK_PATH = process.env.DISK_PATH ?? "/mnt/media";
const DOCKER_SOCKET = process.env.DOCKER_SOCKET ?? "/var/run/docker.sock";
const CACHE_MS = Number(process.env.CACHE_MS ?? 15000);
const HOSTNAME = process.env.DISPLAY_HOSTNAME || "homelab";

if (!TOKEN) {
  console.error("STATS_TOKEN is required");
  process.exit(1);
}

// ---------- helpers ----------

async function fetchJson(url, opts = {}, timeoutMs = 5000) {
  const res = await fetch(url, { ...opts, signal: AbortSignal.timeout(timeoutMs) });
  if (!res.ok) throw new Error(`${res.status} ${url.split("?")[0]}`);
  return res.json();
}

function dockerGet(path) {
  return new Promise((resolve, reject) => {
    const req = http.request({ socketPath: DOCKER_SOCKET, path, method: "GET" }, (res) => {
      let body = "";
      res.on("data", (c) => (body += c));
      res.on("end", () => {
        try {
          resolve(JSON.parse(body));
        } catch (e) {
          reject(e);
        }
      });
    });
    req.on("error", reject);
    req.setTimeout(5000, () => req.destroy(new Error("docker timeout")));
    req.end();
  });
}

// ---------- system ----------

let cpuPercent = 0;
let lastCpu = null;

async function readCpuTimes() {
  const line = (await fs.readFile("/proc/stat", "utf8")).split("\n")[0];
  const nums = line.trim().split(/\s+/).slice(1).map(Number);
  const idle = nums[3] + (nums[4] ?? 0);
  const total = nums.reduce((a, b) => a + b, 0);
  return { idle, total };
}

async function sampleCpu() {
  try {
    const now = await readCpuTimes();
    if (lastCpu) {
      const dTotal = now.total - lastCpu.total;
      const dIdle = now.idle - lastCpu.idle;
      if (dTotal > 0) cpuPercent = Math.round(((dTotal - dIdle) / dTotal) * 1000) / 10;
    }
    lastCpu = now;
  } catch {}
}
setInterval(sampleCpu, 3000);
sampleCpu();

async function systemStats() {
  const meminfo = await fs.readFile("/proc/meminfo", "utf8");
  const kb = (k) => Number(meminfo.match(new RegExp(`^${k}:\\s+(\\d+)`, "m"))?.[1] ?? 0) * 1024;
  const memTotal = kb("MemTotal");
  const memAvailable = kb("MemAvailable");

  const [load1, load5, load15] = (await fs.readFile("/proc/loadavg", "utf8")).split(" ").map(Number);
  const uptimeSeconds = Math.floor(Number((await fs.readFile("/proc/uptime", "utf8")).split(" ")[0]));
  const cores = (await fs.readFile("/proc/cpuinfo", "utf8")).match(/^processor\s*:/gm)?.length ?? 1;

  let disk = null;
  try {
    const s = await fs.statfs(DISK_PATH);
    const total = s.blocks * s.bsize;
    const free = s.bavail * s.bsize;
    disk = { total, used: total - free, free, percent: Math.round(((total - free) / total) * 1000) / 10 };
  } catch {}

  return {
    hostname: HOSTNAME,
    uptimeSeconds,
    cpu: { percent: cpuPercent, cores, load: [load1, load5, load15] },
    memory: {
      total: memTotal,
      used: memTotal - memAvailable,
      percent: Math.round(((memTotal - memAvailable) / memTotal) * 1000) / 10,
    },
    disk,
  };
}

// ---------- widgets (mirrors Homepage's widget fields) ----------

const widgets = {
  async jellyfin({ url, key }) {
    const h = { Authorization: `MediaBrowser Token="${key}"` };
    const [counts, sessions] = await Promise.all([
      fetchJson(`${url}/Items/Counts`, { headers: h }),
      fetchJson(`${url}/Sessions`, { headers: h }),
    ]);
    return {
      movies: counts.MovieCount,
      series: counts.SeriesCount,
      episodes: counts.EpisodeCount,
      songs: counts.SongCount,
      streaming: sessions.filter((s) => s.NowPlayingItem).length,
    };
  },

  async sonarr({ url, key }) {
    const h = { "X-Api-Key": key };
    const [series, wanted, queue] = await Promise.all([
      fetchJson(`${url}/api/v3/series`, { headers: h }),
      fetchJson(`${url}/api/v3/wanted/missing?pageSize=1`, { headers: h }),
      fetchJson(`${url}/api/v3/queue?pageSize=1`, { headers: h }),
    ]);
    return { series: series.length, wanted: wanted.totalRecords, queued: queue.totalRecords };
  },

  async radarr({ url, key }) {
    const h = { "X-Api-Key": key };
    const [movies, queue] = await Promise.all([
      fetchJson(`${url}/api/v3/movie`, { headers: h }, 10000),
      fetchJson(`${url}/api/v3/queue/status`, { headers: h }),
    ]);
    const monitored = movies.filter((m) => m.monitored);
    return {
      movies: movies.filter((m) => m.hasFile).length,
      wanted: monitored.filter((m) => !m.hasFile && m.isAvailable).length,
      missing: monitored.filter((m) => !m.hasFile).length,
      queued: queue.totalCount,
    };
  },

  async lidarr({ url, key }) {
    const h = { "X-Api-Key": key };
    const [artists, wanted, queue] = await Promise.all([
      fetchJson(`${url}/api/v1/artist`, { headers: h }),
      fetchJson(`${url}/api/v1/wanted/missing?pageSize=1`, { headers: h }),
      fetchJson(`${url}/api/v1/queue/status`, { headers: h }),
    ]);
    return { artists: artists.length, wanted: wanted.totalRecords, queued: queue.totalCount };
  },

  async prowlarr({ url, key }) {
    const h = { "X-Api-Key": key };
    const [indexers, stats] = await Promise.all([
      fetchJson(`${url}/api/v1/indexer`, { headers: h }),
      fetchJson(`${url}/api/v1/indexerstats`, { headers: h }),
    ]);
    const sum = (k) => (stats.indexers ?? []).reduce((a, i) => a + (i[k] ?? 0), 0);
    return {
      indexers: indexers.filter((i) => i.enable).length,
      grabs: sum("numberOfGrabs"),
      queries: sum("numberOfQueries"),
      failedGrabs: sum("numberOfFailedGrabs"),
    };
  },

  async seerr({ url, key }) {
    const c = await fetchJson(`${url}/api/v1/request/count`, { headers: { "X-Api-Key": key } });
    return { pending: c.pending, approved: c.approved, available: c.available, total: c.total };
  },

  async qbittorrent({ url, username, password }) {
    const h = { Referer: url };
    if (username) {       // no username in services.yaml = qBittorrent lets the Docker network in without one
      const login = await fetch(`${url}/api/v2/auth/login`, {
        method: "POST",
        headers: { "Content-Type": "application/x-www-form-urlencoded", Referer: url },
        body: new URLSearchParams({ username, password }),
        signal: AbortSignal.timeout(5000),
      });
      const cookie = login.headers.get("set-cookie")?.split(";")[0];
      if (!cookie) throw new Error("qbittorrent login failed");
      h.Cookie = cookie;
    }
    const [transfer, torrents] = await Promise.all([
      fetchJson(`${url}/api/v2/transfer/info`, { headers: h }),
      fetchJson(`${url}/api/v2/torrents/info`, { headers: h }),
    ]);
    const leeching = torrents.filter((t) => t.progress < 1).length;
    return {
      downloadSpeed: transfer.dl_info_speed,
      uploadSpeed: transfer.up_info_speed,
      leeching,
      seeding: torrents.length - leeching,
    };
  },
};

// ---------- services + containers ----------

async function loadServiceConfig() {
  // {{HOMEPAGE_VAR_X}} is filled in from the environment, the same way Homepage does it
  const text = (await fs.readFile(SERVICES_FILE, "utf8")).replace(/\{\{(HOMEPAGE_VAR_\w+)\}\}/g, (_, k) => process.env[k] ?? "");
  const doc = YAML.parse(text) ?? [];
  const groups = [];
  for (const groupObj of doc) {
    const [groupName, items] = Object.entries(groupObj)[0];
    const services = [];
    for (const itemObj of items ?? []) {
      const [name, cfg] = Object.entries(itemObj)[0];
      services.push({ name, cfg: cfg ?? {} });
    }
    groups.push({ name: groupName, services });
  }
  return groups;
}

function matchContainer(name, cfg, containers) {
  const wanted = (cfg.container ?? name).toLowerCase().replace(/\s+/g, "-");
  return containers.find((c) => c.Names.some((n) => n.replace(/^\//, "").toLowerCase() === wanted));
}

function containerHealth(c) {
  if (!c) return { state: "unknown", health: null };
  const health = c.Status.match(/\((healthy|unhealthy|health: starting)\)/)?.[1] ?? null;
  return { state: c.State, health, status: c.Status.replace(/\s*\(.*\)$/, "") };
}

async function servicesStats(containers) {
  const groups = await loadServiceConfig();
  return Promise.all(
    groups.map(async (g) => ({
      name: g.name,
      services: await Promise.all(
        g.services.map(async ({ name, cfg }) => {
          const w = cfg.widget;
          let stats = null;
          let error = undefined;
          if (w && widgets[w.type]) {
            try {
              stats = await widgets[w.type](w);
            } catch (e) {
              error = "unavailable";
              console.warn(`[widget] ${name}: ${e.message}`);
            }
          }
          return {
            name,
            description: cfg.description ?? null,
            icon: cfg.icon ?? null,
            widgetType: w?.type ?? null,
            ...containerHealth(matchContainer(name, cfg, containers)),
            stats,
            ...(error && { error }),
          };
        })
      ),
    }))
  );
}

function containerList(containers) {
  return containers
    .map((c) => ({
      name: c.Names[0].replace(/^\//, ""),
      image: c.Image.split("@")[0].split("/").pop(),
      ...containerHealth(c),
    }))
    .sort((a, b) => a.name.localeCompare(b.name));
}

// ---------- assemble + cache ----------

let cache = { at: 0, data: null, pending: null };

async function buildStats() {
  const containers = await dockerGet("/containers/json?all=1").catch(() => []);
  const [system, groups] = await Promise.all([systemStats(), servicesStats(containers)]);
  const list = containerList(containers);
  return {
    generatedAt: new Date().toISOString(),
    system,
    containers: {
      total: list.length,
      running: list.filter((c) => c.state === "running").length,
      healthy: list.filter((c) => c.health === "healthy").length,
      unhealthy: list.filter((c) => c.health === "unhealthy").length,
      list,
    },
    groups,
  };
}

async function getStats() {
  if (cache.data && Date.now() - cache.at < CACHE_MS) return cache.data;
  if (!cache.pending) {
    cache.pending = buildStats()
      .then((data) => {
        cache = { at: Date.now(), data, pending: null };
        return data;
      })
      .catch((e) => {
        cache.pending = null;
        throw e;
      });
  }
  return cache.pending;
}

// ---------- http ----------

function authorized(req) {
  const header = req.headers.authorization ?? "";
  const given = Buffer.from(header.replace(/^Bearer\s+/i, ""));
  const expected = Buffer.from(TOKEN);
  return given.length === expected.length && crypto.timingSafeEqual(given, expected);
}

function send(res, status, body) {
  res.writeHead(status, { "Content-Type": "application/json", "Cache-Control": "no-store" });
  res.end(JSON.stringify(body));
}

http
  .createServer(async (req, res) => {
    const { pathname } = new URL(req.url, "http://x");
    if (req.method !== "GET") return send(res, 405, { error: "method not allowed" });
    if (pathname === "/health") return send(res, 200, { ok: true });
    if (pathname !== "/stats") return send(res, 404, { error: "not found" });
    if (!authorized(req)) return send(res, 401, { error: "unauthorized" });
    try {
      send(res, 200, await getStats());
    } catch (e) {
      console.error(e);
      send(res, 500, { error: "failed to collect stats" });
    }
  })
  .listen(PORT, () => console.log(`homelab-stats listening on :${PORT}`));
