"use client";

import { useEffect, useState } from "react";
import type { HomelabStats as Stats, Service } from "@/lib/homelab";
import { formatBytes, formatUptime } from "@/lib/homelab";

const REFRESH_MS = 30_000;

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
      <div className="rounded-xl border border-neutral-800 p-6 text-sm text-neutral-400">
        {error ?? "Connecting to homelab…"}
      </div>
    );
  }

  const { system, containers, groups } = data;

  return (
    <section className="space-y-6">
      <header className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-2">
          <span className={`h-2.5 w-2.5 rounded-full ${error ? "bg-amber-400" : "bg-emerald-400 animate-pulse"}`} />
          <h2 className="font-mono text-lg font-semibold">{system.hostname}</h2>
        </div>
        <p className="text-xs text-neutral-500">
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
          <h3 className="mb-2 text-xs font-semibold uppercase tracking-wider text-neutral-500">{group.name}</h3>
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
  const color = percent > 85 ? "bg-red-500" : percent > 65 ? "bg-amber-400" : "bg-emerald-400";
  return (
    <div className="rounded-xl border border-neutral-800 bg-neutral-900/50 p-4">
      <div className="flex items-baseline justify-between">
        <span className="text-xs text-neutral-400">{label}</span>
        <span className="font-mono text-lg">{percent.toFixed(0)}%</span>
      </div>
      <div className="mt-2 h-1.5 overflow-hidden rounded-full bg-neutral-800">
        <div className={`h-full ${color} transition-all duration-700`} style={{ width: `${Math.min(percent, 100)}%` }} />
      </div>
      <p className="mt-2 truncate text-xs text-neutral-500">{detail}</p>
    </div>
  );
}

function Tile({ label, value, detail }: { label: string; value: string; detail: string }) {
  return (
    <div className="rounded-xl border border-neutral-800 bg-neutral-900/50 p-4">
      <span className="text-xs text-neutral-400">{label}</span>
      <p className="font-mono text-lg">{value}</p>
      <p className="mt-1 truncate text-xs text-neutral-500">{detail}</p>
    </div>
  );
}

function StatusDot({ service }: { service: Service }) {
  const { state, health } = service;
  const [color, title] =
    state !== "running"
      ? state === "unknown"
        ? ["bg-neutral-600", "Not containerized"]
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
    <div className="rounded-xl border border-neutral-800 bg-neutral-900/50 p-4">
      <div className="flex items-center gap-3">
        {icon ? (
          // eslint-disable-next-line @next/next/no-img-element
          <img src={icon} alt="" className="h-8 w-8 object-contain" loading="lazy" />
        ) : (
          <div className="h-8 w-8 rounded-lg bg-neutral-800" />
        )}
        <div className="min-w-0 flex-1">
          <div className="flex items-center gap-2">
            <p className="truncate font-medium">{service.name}</p>
            <StatusDot service={service} />
          </div>
          {service.description && <p className="truncate text-xs text-neutral-500">{service.description}</p>}
        </div>
      </div>

      {labels && service.stats && (
        <div className="mt-3 grid grid-cols-4 gap-1 rounded-lg bg-neutral-800/50 p-2 text-center">
          {labels.map(([key, label, fmt]) => (
            <div key={key} className="min-w-0">
              <p className="truncate font-mono text-sm">
                {service.stats![key] == null ? "–" : fmt ? fmt(service.stats![key]) : service.stats![key].toLocaleString()}
              </p>
              <p className="truncate text-[10px] uppercase text-neutral-500">{label}</p>
            </div>
          ))}
        </div>
      )}
      {service.error && <p className="mt-3 text-xs text-amber-400/80">Stats unavailable</p>}
    </div>
  );
}
