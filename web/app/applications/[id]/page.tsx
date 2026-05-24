"use client";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import AppShell from "@/components/AppShell";
import { api, type ApplicationDetail, type JobSummary } from "@/lib/api";

const STATUS_BADGE: Record<JobSummary["status"], string> = {
  queued:    "bg-slate-100 text-slate-700",
  running:   "bg-blue-100 text-blue-700",
  completed: "bg-green-100 text-green-700",
  failed:    "bg-red-100 text-red-700",
  cancelled: "bg-amber-100 text-amber-700",
};

export default function ApplicationDetailPage({ params }: { params: { id: string } }) {
  const router = useRouter();
  const appId = params.id;
  const [app, setApp] = useState<ApplicationDetail | null>(null);
  const [jobs, setJobs] = useState<JobSummary[]>([]);
  const [showRun, setShowRun] = useState(false);
  const [runTitle, setRunTitle] = useState("");
  const [testNotes, setTestNotes] = useState("");
  const [running, setRunning] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;
    async function load() {
      try {
        const [a, js] = await Promise.all([
          api.getApplication(appId),
          api.listAppJobs(appId),
        ]);
        if (cancelled) return;
        setApp(a);
        setJobs(js);
      } catch (e) {
        if (!cancelled) setError(e instanceof Error ? e.message : String(e));
      }
    }
    load();
    const id = setInterval(load, 5000);
    return () => { cancelled = true; clearInterval(id); };
  }, [appId]);

  async function startRun() {
    if (!app) return;
    const notes = testNotes.trim();
    const hasAppBrief = (app.brief || "").trim().length > 0;
    if (!hasAppBrief && !notes) {
      setError("This application has no saved brief — write a quick note describing what to check this run.");
      return;
    }
    setRunning(true);
    setError(null);
    try {
      const job = await api.runFromApplication(app.id, {
        title: runTitle.trim() || undefined,
        test_notes: notes || undefined,
      });
      router.push(`/jobs/${job.id}`);
    } catch (e) {
      setError(e instanceof Error ? e.message : "run failed");
    } finally {
      setRunning(false);
    }
  }

  async function deleteApp() {
    if (!app) return;
    if (!confirm(`Delete "${app.name}" and all its credentials and docs? Past job reports will be kept but unlinked.`)) return;
    await api.deleteApplication(app.id);
    router.push("/");
  }

  if (error) return (
    <AppShell>
      <div className="card p-6 text-red-600">{error}</div>
      <Link href="/" className="text-sm text-blue-600 mt-4 inline-block">← Back</Link>
    </AppShell>
  );
  if (!app) return <AppShell><p className="text-slate-400">Loading…</p></AppShell>;

  return (
    <AppShell>
      <div className="flex items-start justify-between mb-2">
        <div>
          <Link href="/" className="text-xs text-slate-500 hover:text-blue-600">← Applications</Link>
          <h1 className="text-2xl font-bold text-navy">{app.name}</h1>
          <p className="text-sm text-slate-500 break-all">{app.target_url}</p>
        </div>
        <div className="flex items-center gap-2">
          <Link href={`/applications/${app.id}/edit`} className="btn btn-secondary">Edit</Link>
          <button className="btn btn-primary" onClick={() => setShowRun((v) => !v)}>
            {showRun ? "Cancel" : "Run new test"}
          </button>
        </div>
      </div>

      {showRun && (
        <div className="card p-5 mt-4 mb-6 bg-blue-50/40">
          <h3 className="font-semibold mb-3">Start a new test</h3>
          <div className="space-y-3">
            <div>
              <label className="label">Title (optional)</label>
              <input
                value={runTitle}
                onChange={(e) => setRunTitle(e.target.value)}
                placeholder={`${app.name} review`}
              />
            </div>
            {app.brief ? (
              <div>
                <label className="label">Application brief (always sent to Claude)</label>
                <div className="text-sm text-slate-600 bg-white border border-slate-200 rounded-md p-3 whitespace-pre-wrap">
                  {app.brief}
                </div>
              </div>
            ) : (
              <div className="text-xs text-amber-700 bg-amber-50 border border-amber-200 rounded p-2">
                This application has no saved brief — add a note below describing what to test.
                You can edit the application to add a permanent brief.
              </div>
            )}
            <div>
              <label className="label">
                What to test this run {app.brief ? "(optional — appended to brief)" : "(required)"}
              </label>
              <textarea
                rows={3}
                value={testNotes}
                onChange={(e) => setTestNotes(e.target.value)}
                placeholder="e.g. Verify the new audit-trail export, focus on the Collection role's permissions."
                required={!app.brief}
              />
            </div>
            <div className="flex justify-end gap-2">
              <button className="btn btn-secondary" onClick={() => setShowRun(false)}>Cancel</button>
              <button className="btn btn-primary" disabled={running} onClick={startRun}>
                {running ? "Starting…" : "Start"}
              </button>
            </div>
          </div>
        </div>
      )}

      <div className="grid md:grid-cols-3 gap-6 mt-4">
        <section className="md:col-span-2 card p-5">
          <h2 className="font-semibold text-navy mb-3">Test history ({jobs.length})</h2>
          {jobs.length === 0 ? (
            <p className="text-slate-500 text-sm">
              No tests yet. Click <strong>Run new test</strong> above to start the first one.
            </p>
          ) : (
            <div className="space-y-2">
              {jobs.map((j) => (
                <Link key={j.id} href={`/jobs/${j.id}`}
                      className="block border border-slate-200 rounded p-3 hover:border-blue-300">
                  <div className="flex items-center justify-between">
                    <span className="font-medium text-sm">{j.title}</span>
                    <span className={`text-xs px-2 py-0.5 rounded-full font-medium ${STATUS_BADGE[j.status]}`}>
                      {j.status}{j.status === "running" ? ` · ${j.progress_pct}%` : ""}
                    </span>
                  </div>
                  <div className="flex items-center justify-between mt-1 text-xs text-slate-500">
                    <span>{new Date(j.created_at + "Z").toLocaleString()}</span>
                    {j.has_pdf && (
                      <a
                        href={api.pdfUrl(j.id)}
                        target="_blank"
                        rel="noreferrer"
                        className="text-blue-600 hover:underline"
                        onClick={(e) => e.stopPropagation()}
                      >Download PDF</a>
                    )}
                  </div>
                </Link>
              ))}
            </div>
          )}
        </section>

        <aside className="space-y-4">
          <div className="card p-5">
            <h3 className="font-semibold text-navy mb-2">Brief</h3>
            <p className="text-sm whitespace-pre-wrap text-slate-700">
              {app.brief || <span className="text-slate-400">(none)</span>}
            </p>
          </div>
          <div className="card p-5">
            <h3 className="font-semibold text-navy mb-2">Roles ({app.roles.length})</h3>
            <ul className="text-sm space-y-1">
              {app.roles.map((r) => (
                <li key={r.id}>
                  <span className="font-medium">{r.label}</span>
                  <span className="text-slate-400"> · {r.username}</span>
                </li>
              ))}
            </ul>
          </div>
          <div className="card p-5">
            <h3 className="font-semibold text-navy mb-2">Supporting docs ({app.docs.length})</h3>
            {app.docs.length === 0 ? (
              <p className="text-sm text-slate-400">(none)</p>
            ) : (
              <ul className="text-sm space-y-1">
                {app.docs.map((d) => <li key={d.id}>{d.filename}</li>)}
              </ul>
            )}
          </div>
          <button onClick={deleteApp} className="text-xs text-slate-400 hover:text-red-600">
            Delete this application
          </button>
        </aside>
      </div>
    </AppShell>
  );
}
