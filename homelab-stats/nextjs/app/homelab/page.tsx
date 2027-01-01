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
    <main className="mx-auto max-w-5xl px-4 py-12">
      <h1 className="text-3xl font-bold">Homelab</h1>
      <p className="mt-2 max-w-2xl text-neutral-400">
        A self-hosted server running my media stack, request system, and app deployments in Docker. These
        stats are live.
      </p>
      <div className="mt-8">
        <HomelabStats initial={initial} />
      </div>
    </main>
  );
}
