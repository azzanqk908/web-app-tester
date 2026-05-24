"use client";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import AppShell from "@/components/AppShell";
import RoleEditor, { blankRole, type RoleDraft } from "@/components/RoleEditor";
import { api, type ApplicationDetail } from "@/lib/api";

export default function EditApplicationPage({ params }: { params: { id: string } }) {
  const router = useRouter();
  const appId = params.id;
  const [name, setName] = useState("");
  const [targetUrl, setTargetUrl] = useState("");
  const [brief, setBrief] = useState("");
  const [roles, setRoles] = useState<RoleDraft[]>([blankRole()]);
  const [existingDocs, setExistingDocs] = useState<ApplicationDetail["docs"]>([]);
  const [docsToDelete, setDocsToDelete] = useState<Set<number>>(new Set());
  const [newDocs, setNewDocs] = useState<FileList | null>(null);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [ready, setReady] = useState(false);

  useEffect(() => {
    api.getApplication(appId)
      .then((a) => {
        setName(a.name);
        setTargetUrl(a.target_url);
        setBrief(a.brief || "");
        setRoles(a.roles.map((r) => ({
          id: r.id,
          label: r.label,
          username: r.username,
          password: "",        // empty = unchanged
          sort_order: r.sort_order,
        })));
        setExistingDocs(a.docs);
      })
      .catch((e) => setError(e instanceof Error ? e.message : String(e)))
      .finally(() => setReady(true));
  }, [appId]);

  function toggleDocDelete(id: number) {
    setDocsToDelete((prev) => {
      const next = new Set(prev);
      next.has(id) ? next.delete(id) : next.add(id);
      return next;
    });
  }

  async function onSubmit(e: React.FormEvent) {
    e.preventDefault();
    setError(null);
    const cleanRoles = roles
      .map((r, idx) => ({
        id: r.id,
        label: r.label.trim(),
        username: r.username.trim(),
        password: r.password,   // may be empty for unchanged
        sort_order: idx,
      }))
      .filter((r) => r.label && r.username);
    if (cleanRoles.length === 0) {
      setError("Need at least one role with label + username filled.");
      return;
    }
    const newRolesMissingPw = cleanRoles.filter((r) => !r.id && !r.password);
    if (newRolesMissingPw.length > 0) {
      setError("New roles need a password.");
      return;
    }

    const fd = new FormData();
    fd.set("name", name.trim());
    fd.set("target_url", targetUrl.trim());
    fd.set("brief", brief.trim());
    fd.set("roles_json", JSON.stringify(cleanRoles));
    if (docsToDelete.size > 0) {
      fd.set("delete_doc_ids", Array.from(docsToDelete).join(","));
    }
    if (newDocs) Array.from(newDocs).forEach((f) => fd.append("docs", f));

    setSubmitting(true);
    try {
      await api.updateApplication(appId, fd);
      router.replace(`/applications/${appId}`);
    } catch (err) {
      setError(err instanceof Error ? err.message : "update failed");
    } finally {
      setSubmitting(false);
    }
  }

  if (!ready) return <AppShell><p className="text-slate-400">Loading…</p></AppShell>;

  return (
    <AppShell>
      <Link href={`/applications/${appId}`} className="text-xs text-slate-500 hover:text-blue-600">
        ← Back to application
      </Link>
      <h1 className="text-2xl font-bold text-navy mb-6">Edit application</h1>

      <form onSubmit={onSubmit} className="space-y-6">
        <div className="card p-6 space-y-4">
          <div>
            <label className="label">Name</label>
            <input value={name} onChange={(e) => setName(e.target.value)} required />
          </div>
          <div>
            <label className="label">Target URL</label>
            <input type="url" value={targetUrl} onChange={(e) => setTargetUrl(e.target.value)} required />
          </div>
          <div>
            <label className="label">Brief</label>
            <textarea rows={5} value={brief} onChange={(e) => setBrief(e.target.value)} />
          </div>

          <div>
            <label className="label">Supporting documents</label>
            {existingDocs.length > 0 ? (
              <ul className="text-sm space-y-1 mb-2">
                {existingDocs.map((d) => (
                  <li key={d.id} className="flex items-center justify-between">
                    <span className={docsToDelete.has(d.id) ? "line-through text-slate-400" : ""}>
                      {d.filename}
                    </span>
                    <button
                      type="button"
                      className="text-xs text-slate-400 hover:text-red-600"
                      onClick={() => toggleDocDelete(d.id)}
                    >
                      {docsToDelete.has(d.id) ? "Undo" : "Remove"}
                    </button>
                  </li>
                ))}
              </ul>
            ) : (
              <p className="text-xs text-slate-400 mb-2">(no existing docs)</p>
            )}
            <input
              type="file"
              accept=".pdf,.md,.txt,.docx"
              multiple
              onChange={(e) => setNewDocs(e.target.files)}
            />
            <p className="text-xs text-slate-500 mt-1">Selected files will be appended.</p>
          </div>
        </div>

        <div className="card p-6">
          <h2 className="font-semibold text-navy mb-3">Roles</h2>
          <RoleEditor roles={roles} setRoles={setRoles} />
          <p className="text-xs text-slate-500 mt-3">
            Leave a role's password blank to keep the existing one.
          </p>
        </div>

        {error && <div className="text-sm text-red-600">{error}</div>}

        <div className="flex justify-end gap-3">
          <button type="button" className="btn btn-secondary" onClick={() => router.push(`/applications/${appId}`)}>
            Cancel
          </button>
          <button type="submit" className="btn btn-primary" disabled={submitting}>
            {submitting ? "Saving…" : "Save changes"}
          </button>
        </div>
      </form>
    </AppShell>
  );
}
