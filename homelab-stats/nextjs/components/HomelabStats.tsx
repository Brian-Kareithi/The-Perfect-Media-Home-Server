"use client";

import { useEffect, useState } from "react";
import type { HomelabStats as Stats, Service } from "@/lib/homelab";
import { formatBytes, formatUptime } from "@/lib/homelab";

const REFRESH_MS = 30_000;

// One clear pane on a dark page: light catches the top-left edge, the colour behind shows through.
const GLASS =
  "rounded-3xl border border-white/10 bg-gradient-to-br from-white/[0.10] via-white/[0.04] to-white/[0.07] " +
  "shadow-[inset_1px_1px_0_rgba(255,255,255,0.14),0_24px_48px_-28px_rgba(0,0,0,0.7)] backdrop-blur-xl";

// Labels for each widget's stat keys, in display order (matches Homepage).
const STAT_LABELS: Record<string, [string, string, ((v: number) => string)?][]> = {
  jellyfin: [["movies", "Movies"], ["series", "Series"], ["episodes", "Episodes"], ["songs", "Songs"], ["streaming", "Streaming"]],
  sonarr: [["series", "Series"], ["wanted", "Wanted"], ["queued", "Queued"]],
  radarr: [["movies", "Movies"], ["wanted", "Wanted"], ["missing", "Missing"], ["queued", "Queued"]],
  lidarr: [["artists", "Artists"], ["wanted", "Wanted"], ["queued", "Queued"]],
  prowlarr: [["indexers", "Indexers"], ["grabs", "Grabs"], ["queries", "Queries"], ["failedGrabs", "Failed"]],
  seerr: [["pending", "Pending"], ["approved", "Approved"], ["available", "Available"]],
  qbittorrent: [
    ["downloadSpeed", "Down", (v) => `${formatBytes(v)}/s`],
    ["uploadSpeed", "Up", (v) => `${formatBytes(v)}/s`],
    ["leeching", "Leech"],
    ["seeding", "Seed"],
  ],
};

export default function HomelabStats({ initial }: { initial?: Stats | null }) {
  const [data, setData] = useState<Stats | null>(initial ?? null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;
    const load = async () => {
      try {
        const res = await fetch("/api/homelab", { cache: "no-store" });
        const json = await res.json();
        if (cancelled) return;
        if (!res.ok) throw new Error(json.error);
        setData(json);
        setError(null);
      } catch (e) {
        if (!cancelled) setError(e instanceof Error ? e.message : "Failed to load");
      }
    };
    if (!initial) load();
    const id = setInterval(load, REFRESH_MS);
    return () => {
      cancelled = true;
      clearInterval(id);
    };
  }, [initial]);

  if (!data) {
    return (
      <div className={`${GLASS} p-6 text-sm text-slate-300`}>
        {error ?? "Connecting to homelab…"}
      </div>
    );
  }

  const { system, containers, groups } = data;

  return (
    <section className="space-y-8 tabular-nums">
      <header className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-2">
          <span className={`h-2.5 w-2.5 rounded-full ${error ? "bg-amber-400" : "bg-emerald-400 animate-pulse"}`} />
          <h2 className="text-lg font-semibold tracking-tight">{system.hostname}</h2>
        </div>
        <p className="text-xs text-slate-400">
          {error ? "Showing last known stats · " : ""}Updated {new Date(data.generatedAt).toLocaleTimeString()}
        </p>
      </header>

      <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
        <Meter label="CPU" percent={system.cpu.percent} detail={`${system.cpu.cores} cores · load ${system.cpu.load[0]}`} />
        <Meter
          label="Memory"
          percent={system.memory.percent}
          detail={`${formatBytes(system.memory.used)} / ${formatBytes(system.memory.total)}`}
        />
        {system.disk && (
          <Meter
            label="Storage"
            percent={system.disk.percent}
            detail={`${formatBytes(system.disk.free)} free of ${formatBytes(system.disk.total)}`}
          />
        )}
        <Tile label="Uptime" value={formatUptime(system.uptimeSeconds)} detail={`${containers.running}/${containers.total} containers up`} />
      </div>

      {groups.map((group) => (
        <div key={group.name}>
          <h3 className="mb-3 text-lg font-semibold tracking-tight">{group.name}</h3>
          <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
            {group.services.map((s) => (
              <ServiceCard key={s.name} service={s} />
            ))}
          </div>
        </div>
      ))}
    </section>
  );
}

function Meter({ label, percent, detail }: { label: string; percent: number; detail: string }) {
  const color = percent > 85 ? "bg-rose-400" : percent > 65 ? "bg-amber-300" : "bg-gradient-to-r from-sky-400 to-cyan-300";
  return (
    <div className={`${GLASS} p-5`}>
      <div className="flex flex-wrap items-baseline justify-between gap-x-2">
        <span className="text-sm text-slate-400">{label}</span>
        <span className="text-3xl font-light tracking-tight">{percent.toFixed(0)}%</span>
      </div>
      <div className="mt-3 h-1.5 overflow-hidden rounded-full bg-white/10">
        <div className={`h-full ${color} transition-all duration-700`} style={{ width: `${Math.min(percent, 100)}%` }} />
      </div>
      <p className="mt-2 truncate text-xs text-slate-400">{detail}</p>
    </div>
  );
}

function Tile({ label, value, detail }: { label: string; value: string; detail: string }) {
  return (
    <div className={`${GLASS} p-5`}>
      <span className="text-sm text-slate-400">{label}</span>
      <p className="text-3xl font-light tracking-tight">{value}</p>
      <p className="mt-1 truncate text-xs text-slate-400">{detail}</p>
    </div>
  );
}

function StatusDot({ service }: { service: Service }) {
  const { state, health } = service;
  const [color, title] =
    state !== "running"
      ? state === "unknown"
        ? ["bg-slate-500", "Not containerized"]
        : ["bg-red-500", state]
      : health === "unhealthy"
        ? ["bg-red-500", "Unhealthy"]
        : health === "healthy"
          ? ["bg-emerald-400", "Healthy"]
          : ["bg-sky-400", "Running"];
  return <span title={title} className={`h-2 w-2 shrink-0 rounded-full ${color}`} />;
}

function ServiceCard({ service }: { service: Service }) {
  const labels = service.widgetType ? STAT_LABELS[service.widgetType] : undefined;
  const icon = service.icon && !service.icon.startsWith("mdi-")
    ? `https://cdn.jsdelivr.net/gh/homarr-labs/dashboard-icons/png/${service.icon.replace(/\.png$/, "")}.png`
    : null;

  return (
    <div className={`${GLASS} p-5`}>
      <div className="flex items-center gap-3">
        {icon ? (
          // eslint-disable-next-line @next/next/no-img-element
          <img src={icon} alt="" className="h-8 w-8 object-contain" loading="lazy" />
        ) : (
          <div className="h-8 w-8 rounded-full bg-white/10" />
        )}
        <div className="min-w-0 flex-1">
          <div className="flex items-center gap-2">
            <p className="truncate font-medium">{service.name}</p>
            <StatusDot service={service} />
          </div>
          {service.description && <p className="truncate text-xs text-slate-400">{service.description}</p>}
        </div>
      </div>

      {labels && service.stats && (
        <div className="mt-4 flex gap-1 border-t border-white/10 pt-3 text-center">
          {labels.map(([key, label, fmt]) => (
            <div key={key} className="min-w-0 flex-1">
              <p className="truncate text-sm font-semibold">
                {service.stats![key] == null ? "–" : fmt ? fmt(service.stats![key]) : service.stats![key].toLocaleString()}
              </p>
              <p className="truncate text-[11px] text-slate-400">{label}</p>
            </div>
          ))}
        </div>
      )}
      {service.error && <p className="mt-3 text-xs text-amber-400/80">Stats unavailable</p>}
    </div>
  );
}
