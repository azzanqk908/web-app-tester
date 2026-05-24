"use client";
import { useEffect, useState } from "react";
import Link from "next/link";
import AppShell from "@/components/AppShell";
import { api, type ApplicationSummary } from "@/lib/api";

const STATUS_BADGE: Record<string, string> = {
  queued:    "bg-slate-100 text-slate-700",
  running:   "bg-blue-100 text-blue-700",
  completed: "bg-green-100 text-green-700",
  failed:    "bg-red-100 text-red-700",
  cancelled: "bg-amber-100 text-amber-700",
};

export default function ApplicationsPage() {
  const [apps, setApps] = useState<ApplicationSummary[] | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;
    async function tick() {
      try {
        const list = await api.listApplications();
        if (!cancelled) setApps(list);
      } catch (e) {
        if (!cancelled) setError(e instanceof Error ? e.message : String(e));
      }
    }
    tick();
    const id = setInterval(tick, 8000);
    return () => { cancelled = true; clearInterval(id); };
  }, []);

  return (
    <AppShell>
      <div className="flex items-center justify-between mb-6">
        <div>
          <h1 className="text-2xl font-bold text-navy">Applications</h1>
          <p className="text-sm text-slate-500 mt-1">
            Saved test targets. Add a target once with its role credentials, then run repeat reviews with one click.
          </p>
        </div>
        <Link href="/applications/new" className="btn btn-primary">+ New application</Link>
      </div>

      {error && <div className="text-sm text-red-600 mb-4">{error}</div>}

      {!apps ? (
        <p className="text-slate-400">Loading…</p>
      ) : apps.length === 0 ? (
        <div className="card p-10 text-center">
          <p className="text-slate-500 mb-4">
            No applications yet. Add one to start running role-by-role reviews.
          </p>
          <Link href="/applications/new" className="btn btn-primary">Add your first application</Link>
        </div>
      ) : (
        <div className="grid sm:grid-cols-2 gap-4">
          {apps.map((a) => (
            <Link key={a.id} href={`/applications/${a.id}`}
                  className="card block p-5 hover:border-blue-300 transition">
              <div className="flex items-start justify-between mb-2">
                <div className="font-semibold text-slate-900">{a.name}</div>
                {a.last_job && (
                  <span className={`text-xs px-2 py-0.5 rounded-full font-medium ${STATUS_BADGE[a.last_job.status] || ""}`}>
                    {a.last_job.status}
                  </span>
                )}
              </div>
              <div className="text-xs text-slate-500 break-all mb-3">{a.target_url}</div>
              <div className="flex items-center gap-3 text-xs text-slate-500">
                <span>{a.role_count} {a.role_count === 1 ? "role" : "roles"}</span>
                <span>·</span>
                <span>{a.doc_count} {a.doc_count === 1 ? "doc" : "docs"}</span>
                {a.last_job && (
                  <>
                    <span>·</span>
                    <span>last run {new Date(a.last_job.created_at + "Z").toLocaleDateString()}</span>
                  </>
                )}
              </div>
            </Link>
          ))}
        </div>
      )}
    </AppShell>
  );
}
