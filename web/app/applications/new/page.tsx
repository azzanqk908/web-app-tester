"use client";
import { useRouter } from "next/navigation";
import { useState } from "react";
import AppShell from "@/components/AppShell";
import RoleEditor, { blankRole, type RoleDraft } from "@/components/RoleEditor";
import { api } from "@/lib/api";

export default function NewApplicationPage() {
  const router = useRouter();
  const [name, setName] = useState("");
  const [targetUrl, setTargetUrl] = useState("");
  const [brief, setBrief] = useState("");
  const [roles, setRoles] = useState<RoleDraft[]>([blankRole()]);
  const [docs, setDocs] = useState<FileList | null>(null);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function onSubmit(e: React.FormEvent) {
    e.preventDefault();
    setError(null);
    const cleanRoles = roles
      .map((r, idx) => ({
        label: r.label.trim(),
        username: r.username.trim(),
        password: r.password,
        sort_order: idx,
      }))
      .filter((r) => r.label && r.username && r.password);
    if (cleanRoles.length === 0) {
      setError("At least one role with all three fields filled.");
      return;
    }

    const fd = new FormData();
    fd.set("name", name.trim());
    fd.set("target_url", targetUrl.trim());
    fd.set("brief", brief.trim());
    fd.set("roles_json", JSON.stringify(cleanRoles));
    if (docs) Array.from(docs).forEach((f) => fd.append("docs", f));

    setSubmitting(true);
    try {
      const app = await api.createApplication(fd);
      router.replace(`/applications/${app.id}`);
    } catch (err) {
      setError(err instanceof Error ? err.message : "create failed");
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <AppShell>
      <h1 className="text-2xl font-bold text-navy mb-6">New application</h1>
      <form onSubmit={onSubmit} className="space-y-6">
        <div className="card p-6 space-y-4">
          <div>
            <label className="label">Name</label>
            <input
              value={name}
              onChange={(e) => setName(e.target.value)}
              placeholder="e.g. Invoice Planner (RHL)"
              required
            />
          </div>
          <div>
            <label className="label">Target URL</label>
            <input
              type="url"
              value={targetUrl}
              onChange={(e) => setTargetUrl(e.target.value)}
              placeholder="https://app.example.com"
              required
            />
          </div>
          <div>
            <label className="label">Brief (what the app does, what to look at)</label>
            <textarea
              rows={5}
              value={brief}
              onChange={(e) => setBrief(e.target.value)}
              placeholder="One paragraph: what the app does, who the target customer is, and any specific concerns to examine."
            />
          </div>
          <div>
            <label className="label">Supporting documents (user guides, role specs)</label>
            <input
              type="file"
              accept=".pdf,.md,.txt,.docx"
              multiple
              onChange={(e) => setDocs(e.target.files)}
            />
            <p className="text-xs text-slate-500 mt-1">
              Used as ground-truth for gap analysis. Same docs are re-used on every test run.
            </p>
          </div>
        </div>

        <div className="card p-6">
          <h2 className="font-semibold text-navy mb-3">Roles</h2>
          <RoleEditor roles={roles} setRoles={setRoles} />
        </div>

        {error && <div className="text-sm text-red-600">{error}</div>}

        <div className="flex justify-end gap-3">
          <button type="button" className="btn btn-secondary" onClick={() => router.push("/")}>
            Cancel
          </button>
          <button type="submit" className="btn btn-primary" disabled={submitting}>
            {submitting ? "Saving…" : "Save application"}
          </button>
        </div>
      </form>
    </AppShell>
  );
}
