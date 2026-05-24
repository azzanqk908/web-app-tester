"use client";
import Link from "next/link";
import { useEffect, useRef, useState } from "react";
import AppShell from "@/components/AppShell";
import { api, type ChatMessage, type JobDetail, type JobEvent } from "@/lib/api";

const KIND_LABEL: Record<string, string> = {
  "job.queued":              "Job queued",
  "job.started":             "Job started",
  "job.completed":           "Job completed",
  "job.failed":              "Job failed",
  "pipeline.start":          "Pipeline started",
  "discovery.start":         "Discovering routes",
  "discovery.sidebar":       "Sidebar captured",
  "discovery.done":          "Route discovery complete",
  "discovery.error":         "Discovery error",
  "role.login.start":        "Logging in",
  "role.login.success":      "Login success",
  "role.sidebar.captured":   "Sidebar captured",
  "route.captured":          "Route captured",
  "route.error":             "Route error",
  "role.error":              "Role error",
  "pipeline.capture.done":   "Capture done",
  "pipeline.analysis.start": "Analysing with Claude",
  "pipeline.analysis.done":  "Analysis complete",
  "pipeline.pdf.start":      "Building PDF",
  "pipeline.pdf.done":       "PDF ready",
};

function describe(ev: JobEvent): string {
  const base = KIND_LABEL[ev.kind] ?? ev.kind;
  const p = ev.payload as Record<string, unknown>;
  const bits: string[] = [];
  if (p.label) bits.push(`role=${p.label}`);
  if (p.route) bits.push(`route=${p.route}`);
  if (p.status) bits.push(`status=${p.status}`);
  if (p.count !== undefined) bits.push(`count=${p.count}`);
  if (p.routes !== undefined && Array.isArray(p.routes)) bits.push(`${p.routes.length} routes`);
  if (p.error) bits.push(`error=${String(p.error).slice(0, 80)}`);
  if (p.size_kb) bits.push(`${p.size_kb} KB`);
  if (p.model) bits.push(p.model as string);
  if (typeof p.cache_hit_tokens === "number" && p.cache_hit_tokens > 0) {
    bits.push(`cache hit: ${p.cache_hit_tokens.toLocaleString()} tok`);
  }
  if (typeof p.cache_write_tokens === "number" && p.cache_write_tokens > 0) {
    bits.push(`cache write: ${p.cache_write_tokens.toLocaleString()} tok`);
  }
  return bits.length ? `${base} — ${bits.join(", ")}` : base;
}

const STATUS_BADGE: Record<string, string> = {
  queued:    "bg-slate-100 text-slate-700",
  running:   "bg-blue-100 text-blue-700",
  completed: "bg-green-100 text-green-700",
  failed:    "bg-red-100 text-red-700",
  cancelled: "bg-amber-100 text-amber-700",
};

function formatCost(usd: number | null | undefined): string {
  if (usd == null) return "—";
  if (usd < 0.005) return `<$0.01`;
  return `$${usd.toFixed(2)}`;
}

export default function JobDetailPage({ params }: { params: { id: string } }) {
  const jobId = params.id;
  const [job, setJob] = useState<JobDetail | null>(null);
  const [events, setEvents] = useState<JobEvent[]>([]);
  const [error, setError] = useState<string | null>(null);
  const eventBoxRef = useRef<HTMLDivElement | null>(null);

  // Initial detail fetch + periodic refresh (cheap; ensures status reflects after SSE ends).
  useEffect(() => {
    let cancelled = false;
    async function load() {
      try {
        const d = await api.getJob(jobId);
        if (!cancelled) setJob(d);
      } catch (e) {
        if (!cancelled) setError(e instanceof Error ? e.message : String(e));
      }
    }
    load();
    const id = setInterval(load, 4000);
    return () => { cancelled = true; clearInterval(id); };
  }, [jobId]);

  // Poll events. SSE was unreliable through Cloudflare Tunnel + the Next.js
  // proxy rewrite (events buffered until the connection closed). Polling
  // every 2s is plenty for human-paced progress and survives any proxy.
  useEffect(() => {
    let cancelled = false;
    let lastId = 0;
    let timer: ReturnType<typeof setTimeout> | null = null;

    async function tick() {
      try {
        const fresh = await api.listEvents(jobId, lastId);
        if (cancelled) return;
        if (fresh.length > 0) {
          lastId = fresh[fresh.length - 1].id;
          setEvents((prev) => [...prev, ...fresh]);
          setTimeout(() => {
            eventBoxRef.current?.scrollTo({ top: eventBoxRef.current.scrollHeight, behavior: "smooth" });
          }, 50);
        }
      } catch {
        // transient — just retry on next tick
      }
      if (!cancelled) timer = setTimeout(tick, 2000);
    }

    tick();
    return () => {
      cancelled = true;
      if (timer) clearTimeout(timer);
    };
  }, [jobId]);

  if (error) {
    return (
      <AppShell>
        <div className="card p-6 text-red-600">{error}</div>
        <Link href="/" className="text-sm text-blue-600 mt-4 inline-block">← Back to reports</Link>
      </AppShell>
    );
  }
  if (!job) {
    return <AppShell><p className="text-slate-400">Loading…</p></AppShell>;
  }

  return (
    <AppShell>
      <div className="flex items-start justify-between mb-2">
        <div>
          <h1 className="text-2xl font-bold text-navy">{job.title}</h1>
          <p className="text-sm text-slate-500 break-all">{job.target_url}</p>
        </div>
        <span className={`text-xs px-2 py-1 rounded-full font-medium ${STATUS_BADGE[job.status] || ""}`}>
          {job.status}{job.status === "running" ? ` · ${job.progress_pct}%` : ""}
        </span>
      </div>
      <div className="text-xs text-slate-400 mb-6">
        Submitted {new Date(job.created_at + "Z").toLocaleString()}
        {job.finished_at && <> · finished {new Date(job.finished_at + "Z").toLocaleString()}</>}
        {job.cost_usd != null && (
          <> · <span title="Total Anthropic API spend (analysis + any chat)">cost {formatCost(job.cost_usd)}</span></>
        )}
      </div>

      {job.status === "running" && (
        <div className="w-full bg-slate-100 h-2 rounded-full overflow-hidden mb-6">
          <div className="bg-blue-600 h-2 transition-all" style={{ width: `${job.progress_pct}%` }} />
        </div>
      )}

      {job.has_pdf && (
        <div className="card p-4 mb-6 flex items-center justify-between">
          <div>
            <div className="font-semibold">Report ready</div>
            <div className="text-sm text-slate-500">PDF available for download.</div>
          </div>
          <div className="flex gap-2">
            <button
              className="btn btn-secondary text-xs"
              title="Re-render the PDF from the saved analysis. No LLM cost."
              onClick={async () => {
                try {
                  await api.rebuildPdf(job.id);
                } catch (e) {
                  alert(e instanceof Error ? e.message : "rebuild failed");
                }
                location.reload();
              }}
            >Rebuild PDF</button>
            <a href={api.pdfUrl(job.id)} target="_blank" rel="noreferrer" className="btn btn-primary">
              Download PDF
            </a>
          </div>
        </div>
      )}

      {job.status === "failed" && job.error && (
        <div className="card p-4 mb-6 text-red-700 bg-red-50 border-red-200">
          <div className="font-semibold mb-1">Job failed</div>
          <div className="text-sm font-mono whitespace-pre-wrap mb-3">{job.error}</div>
          <button
            className="btn btn-secondary text-xs"
            onClick={async () => {
              let errorMsg: string | null = null;
              try {
                await api.retryAnalysis(job.id);
              } catch (e) {
                errorMsg = e instanceof Error ? e.message : "retry failed";
              }
              if (errorMsg) {
                alert(`${errorMsg}\n\nThe server may have queued the retry anyway — refreshing.`);
              }
              location.reload();
            }}
            title="Re-runs LLM analysis + PDF using the captured screenshots. Free if capture phase completed."
          >Retry analysis (skip capture)</button>
        </div>
      )}

      <div className="grid md:grid-cols-3 gap-6">
        <section className="md:col-span-2 card">
          <div className="px-4 py-2 border-b border-slate-200 text-xs font-semibold uppercase tracking-wide text-slate-500">
            Live progress
          </div>
          <div
            ref={eventBoxRef}
            className="p-4 text-xs font-mono space-y-1 max-h-[480px] overflow-auto"
          >
            {events.length === 0 ? (
              <p className="text-slate-400">Waiting for events…</p>
            ) : (
              events.map((ev) => (
                <div key={ev.id} className="flex gap-3">
                  <span className="text-slate-400 shrink-0">{ev.ts.slice(11, 19)}</span>
                  <span className="text-slate-700">{describe(ev)}</span>
                </div>
              ))
            )}
          </div>
        </section>

        <aside className="card p-4">
          <div className="text-xs font-semibold uppercase tracking-wide text-slate-500 mb-2">
            Submission
          </div>
          {job.brief && (
            <div className="mb-3">
              <div className="text-xs text-slate-400 mb-1">Application brief</div>
              <div className="text-sm whitespace-pre-wrap">{job.brief}</div>
            </div>
          )}
          {job.test_notes && (
            <div className="mb-3">
              <div className="text-xs text-slate-400 mb-1">Test notes (this run)</div>
              <div className="text-sm whitespace-pre-wrap">{job.test_notes}</div>
            </div>
          )}
          <div className="mb-3">
            <div className="text-xs text-slate-400 mb-1">Roles ({job.roles.length})</div>
            <ul className="text-sm space-y-1">
              {job.roles.map((r, i) => (
                <li key={i}>
                  <span className="font-medium">{r.label}</span>
                  <span className="text-slate-400"> · {r.username}</span>
                </li>
              ))}
            </ul>
          </div>
          {job.docs.length > 0 && (
            <div>
              <div className="text-xs text-slate-400 mb-1">Supporting docs</div>
              <ul className="text-sm space-y-1">
                {job.docs.map((d, i) => <li key={i}>{d}</li>)}
              </ul>
            </div>
          )}
        </aside>
      </div>

      {(job.status === "completed" || job.status === "failed") && (
        <div className="mt-6">
          <ChatPanel jobId={jobId} />
        </div>
      )}

      <Link href="/" className="text-sm text-blue-600 mt-6 inline-block">← Back to reports</Link>
    </AppShell>
  );
}

function ChatPanel({ jobId }: { jobId: string }) {
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [draft, setDraft] = useState("");
  const [sending, setSending] = useState(false);
  const [chatError, setChatError] = useState<string | null>(null);
  const boxRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    let cancelled = false;
    api.listChat(jobId)
      .then((m) => { if (!cancelled) setMessages(m); })
      .catch((e) => { if (!cancelled) setChatError(e instanceof Error ? e.message : String(e)); });
    return () => { cancelled = true; };
  }, [jobId]);

  useEffect(() => {
    boxRef.current?.scrollTo({ top: boxRef.current.scrollHeight, behavior: "smooth" });
  }, [messages.length]);

  async function send() {
    const text = draft.trim();
    if (!text || sending) return;
    setSending(true);
    setChatError(null);
    // Optimistic user message; server will assign an id on next refetch.
    setMessages((prev) => [...prev, { id: -Date.now(), role: "user", content: text, cost_usd: null, created_at: "" }]);
    setDraft("");
    try {
      await api.sendChat(jobId, text);
      const fresh = await api.listChat(jobId);
      setMessages(fresh);
    } catch (e) {
      setChatError(e instanceof Error ? e.message : String(e));
      // Roll back the optimistic message on failure.
      setMessages((prev) => prev.filter((m) => m.id > 0));
    } finally {
      setSending(false);
    }
  }

  return (
    <section className="card">
      <div className="px-4 py-2 border-b border-slate-200 flex items-center justify-between">
        <div className="text-xs font-semibold uppercase tracking-wide text-slate-500">
          Ask about this test
        </div>
        <div className="text-[10px] text-slate-400">
          uses the captured screenshots + findings as context
        </div>
      </div>
      <div ref={boxRef} className="p-4 max-h-[420px] overflow-auto space-y-3">
        {messages.length === 0 ? (
          <p className="text-sm text-slate-400">
            Ask follow-up questions — e.g. <i>&ldquo;what did the AUDITOR role see on /reports?&rdquo;</i> or <i>&ldquo;why did you mark X as P0?&rdquo;</i>
          </p>
        ) : (
          messages.map((m) => (
            <div key={m.id} className={m.role === "user" ? "flex justify-end" : "flex"}>
              <div className={
                m.role === "user"
                  ? "bg-blue-600 text-white text-sm rounded-lg px-3 py-2 max-w-[80%] whitespace-pre-wrap"
                  : "bg-slate-100 text-slate-900 text-sm rounded-lg px-3 py-2 max-w-[80%] whitespace-pre-wrap"
              }>
                {m.content}
                {m.role === "assistant" && m.cost_usd != null && (
                  <div className="text-[10px] text-slate-500 mt-1">{formatCost(m.cost_usd)}</div>
                )}
              </div>
            </div>
          ))
        )}
        {sending && (
          <div className="flex">
            <div className="bg-slate-100 text-slate-500 text-sm rounded-lg px-3 py-2">…thinking</div>
          </div>
        )}
      </div>
      {chatError && (
        <div className="px-4 py-2 text-xs text-red-600 border-t border-red-200 bg-red-50">{chatError}</div>
      )}
      <div className="p-3 border-t border-slate-200 flex gap-2">
        <input
          type="text"
          value={draft}
          onChange={(e) => setDraft(e.target.value)}
          onKeyDown={(e) => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); send(); } }}
          placeholder="Ask anything about this run…"
          disabled={sending}
          className="flex-1 border border-slate-300 rounded-md px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-blue-500"
        />
        <button
          onClick={send}
          disabled={sending || !draft.trim()}
          className="btn btn-primary text-sm disabled:opacity-50"
        >
          {sending ? "Sending…" : "Send"}
        </button>
      </div>
    </section>
  );
}
