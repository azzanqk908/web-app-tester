"use client";

export type RoleDraft = {
  id?: number;            // present when editing existing role
  label: string;
  username: string;
  password: string;       // empty string = keep existing on update
  sort_order?: number;
};

export const blankRole = (): RoleDraft => ({
  label: "", username: "", password: "",
});

export default function RoleEditor({
  roles,
  setRoles,
  max = 10,
  passwordPlaceholderForExisting = "(unchanged)",
}: {
  roles: RoleDraft[];
  setRoles: (next: RoleDraft[]) => void;
  max?: number;
  passwordPlaceholderForExisting?: string;
}) {
  function update(idx: number, field: keyof RoleDraft, value: string) {
    setRoles(roles.map((r, i) => (i === idx ? { ...r, [field]: value } : r)));
  }
  function add() {
    if (roles.length >= max) return;
    setRoles([...roles, blankRole()]);
  }
  function remove(idx: number) {
    if (roles.length === 1) return;
    setRoles(roles.filter((_, i) => i !== idx));
  }

  return (
    <div>
      <div className="flex items-center justify-between mb-3">
        <span className="text-xs text-slate-500">{roles.length}/{max} roles</span>
        <button
          type="button"
          className="btn btn-secondary"
          onClick={add}
          disabled={roles.length >= max}
        >+ Add role</button>
      </div>
      <div className="space-y-3">
        {roles.map((r, idx) => (
          <div key={idx} className="border border-slate-200 rounded-md p-4 grid grid-cols-1 md:grid-cols-12 gap-3 items-start">
            <div className="md:col-span-3">
              <label className="label">Role label</label>
              <input
                value={r.label}
                onChange={(e) => update(idx, "label", e.target.value)}
                placeholder="e.g. COO"
              />
            </div>
            <div className="md:col-span-4">
              <label className="label">Username / email</label>
              <input
                value={r.username}
                onChange={(e) => update(idx, "username", e.target.value)}
                placeholder="user@example.com"
              />
            </div>
            <div className="md:col-span-4">
              <label className="label">Password</label>
              <input
                type="password"
                value={r.password}
                onChange={(e) => update(idx, "password", e.target.value)}
                placeholder={r.id ? passwordPlaceholderForExisting : ""}
              />
            </div>
            <div className="md:col-span-1 flex justify-end md:pt-6">
              <button
                type="button"
                className="text-slate-400 hover:text-red-600 text-sm"
                onClick={() => remove(idx)}
                disabled={roles.length === 1}
              >Remove</button>
            </div>
          </div>
        ))}
      </div>
    </div>
  );
}
