import type { Metadata } from "next";
import HomelabStats from "@/components/HomelabStats";
import { fetchHomelabStats } from "@/lib/homelab";

export const metadata: Metadata = {
  title: "Homelab",
  description: "Live stats from my self-hosted home server.",
};

export const revalidate = 30;

export default async function HomelabPage() {
  // Server-render the first snapshot so the page isn't empty on load; the
  // client component then polls /api/homelab to keep it live.
  const initial = await fetchHomelabStats().catch(() => null);

  return (
    <main className="relative isolate mx-auto max-w-5xl px-4 py-16 text-slate-100">
      {/* soft light behind the glass cards; the page itself keeps your site's (dark) background */}
      <div aria-hidden className="pointer-events-none absolute inset-0 -z-10 overflow-hidden [mask-image:linear-gradient(to_right,transparent,black_20%,black_80%,transparent)]">
        <div className="absolute -left-24 top-0 h-96 w-96 rounded-full bg-sky-500/25 blur-[110px]" />
        <div className="absolute -right-24 top-1/3 h-[28rem] w-[28rem] rounded-full bg-indigo-500/25 blur-[120px]" />
        <div className="absolute bottom-0 left-1/4 h-80 w-80 rounded-full bg-cyan-400/15 blur-[110px]" />
      </div>
      <h1 className="text-5xl font-bold tracking-tight">Homelab</h1>
      <p className="mt-3 max-w-2xl text-slate-300">
        A self-hosted server running my media stack, request system, and app deployments in Docker. These
        stats are live.
      </p>
      <div className="mt-8">
        <HomelabStats initial={initial} />
      </div>
    </main>
  );
}
