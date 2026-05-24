"use client";
import { useEffect, useState } from "react";
import Link from "next/link";
import AppShell from "@/components/AppShell";
import { api, type JobSummary } from "@/lib/api";

const STATUS_BADGE: Record<JobSummary["status"], string> = {
  queued:    "bg-slate-100 text-slate-700",
  running:   "bg-blue-100 text-blue-700",
  completed: "bg-green-100 text-green-700",
  failed:    "bg-red-100 text-red-700",
  cancelled: "bg-amber-100 text-amber-700",
};

export default function AllJobsPage() {
  const [jobs, setJobs] = useState<JobSummary[] | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;
    async function tick() {
      try {
        const list = await api.listJobs();
        if (!cancelled) setJobs(list);
      } catch (e) {
        if (!cancelled) setError(e instanceof Error ? e.message : String(e));
      }
    }
    tick();
    const id = setInterval(tick, 5000);
    return () => { cancelled = true; clearInterval(id); };
  }, []);

  return (
    <AppShell>
      <div className="flex items-center justify-between mb-6">
        <h1 className="text-2xl font-bold text-navy">All reports</h1>
      </div>

      {error && <div className="text-sm text-red-600 mb-4">{error}</div>}

      {!jobs ? (
        <p className="text-slate-400">Loading…</p>
      ) : jobs.length === 0 ? (
        <div className="card p-10 text-center text-slate-500">
          No reports yet. Add an application and run your first review.
        </div>
      ) : (
        <div className="space-y-3">
          {jobs.map((j) => (
            <Link key={j.id} href={`/jobs/${j.id}`} className="card block p-4 hover:border-blue-300">
              <div className="flex items-start justify-between">
                <div className="min-w-0">
                  <div className="font-semibold text-slate-900 truncate">{j.title}</div>
                  <div className="text-xs text-slate-500 truncate">{j.target_url}</div>
                </div>
                <span className={`text-xs px-2 py-1 rounded-full font-medium ${STATUS_BADGE[j.status]}`}>
                  {j.status}{j.status === "running" ? ` · ${j.progress_pct}%` : ""}
                </span>
              </div>
              <div className="flex items-center justify-between mt-2 text-xs text-slate-500">
                <span>{new Date(j.created_at + "Z").toLocaleString()}</span>
                {j.has_pdf && (
                  <a
                    href={api.pdfUrl(j.id)}
                    onClick={(e) => e.stopPropagation()}
                    target="_blank"
                    rel="noreferrer"
                    className="text-blue-600 hover:underline"
                  >Download PDF</a>
                )}
              </div>
              {j.error && <div className="text-xs text-red-600 mt-1">{j.error}</div>}
            </Link>
          ))}
        </div>
      )}
    </AppShell>
  );
}
