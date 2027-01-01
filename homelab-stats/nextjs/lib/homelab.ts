export type ContainerState = {
  state: string;
  health: "healthy" | "unhealthy" | "health: starting" | null;
  status?: string;
};

export type ServiceStats = Record<string, number>;

export type Service = ContainerState & {
  name: string;
  description: string | null;
  icon: string | null;
  widgetType: string | null;
  stats: ServiceStats | null;
  error?: string;
};

export type HomelabStats = {
  generatedAt: string;
  system: {
    hostname: string;
    uptimeSeconds: number;
    cpu: { percent: number; cores: number; load: [number, number, number] };
    memory: { total: number; used: number; percent: number };
    disk: { total: number; used: number; free: number; percent: number } | null;
  };
  containers: {
    total: number;
    running: number;
    healthy: number;
    unhealthy: number;
    list: (ContainerState & { name: string; image: string })[];
  };
  groups: { name: string; services: Service[] }[];
};

export async function fetchHomelabStats(): Promise<HomelabStats> {
  const url = process.env.HOMELAB_STATS_URL;
  const token = process.env.HOMELAB_STATS_TOKEN;
  if (!url || !token) throw new Error("HOMELAB_STATS_URL / HOMELAB_STATS_TOKEN not set");

  const res = await fetch(`${url.replace(/\/$/, "")}/stats`, {
    headers: { Authorization: `Bearer ${token}` },
    next: { revalidate: 30 },
    signal: AbortSignal.timeout(8000),
  });
  if (!res.ok) throw new Error(`homelab stats responded ${res.status}`);
  return res.json();
}

export function formatBytes(bytes: number, decimals = 1): string {
  if (!bytes) return "0 B";
  const units = ["B", "KB", "MB", "GB", "TB"];
  const i = Math.min(Math.floor(Math.log(bytes) / Math.log(1024)), units.length - 1);
  return `${(bytes / 1024 ** i).toFixed(decimals)} ${units[i]}`;
}

export function formatUptime(seconds: number): string {
  const d = Math.floor(seconds / 86400);
  const h = Math.floor((seconds % 86400) / 3600);
  const m = Math.floor((seconds % 3600) / 60);
  return d ? `${d}d ${h}h` : h ? `${h}h ${m}m` : `${m}m`;
}
