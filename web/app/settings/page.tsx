"use client";
import { useEffect, useState } from "react";
import AppShell from "@/components/AppShell";
import {
  clearStoredAccessToken,
  clearStoredApiKey,
  getStoredAccessToken,
  getStoredApiKey,
  setStoredAccessToken,
  setStoredApiKey,
} from "@/lib/api";

function masked(key: string): string {
  if (key.length < 14) return key;
  return `${key.slice(0, 10)}…${key.slice(-4)}`;
}

export default function SettingsPage() {
  const [key, setKey] = useState("");
  const [existing, setExisting] = useState<string | null>(null);
  const [saved, setSaved] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const [token, setToken] = useState("");
  const [existingToken, setExistingToken] = useState<string | null>(null);
  const [tokenSaved, setTokenSaved] = useState(false);

  useEffect(() => {
    setExisting(getStoredApiKey());
    setExistingToken(getStoredAccessToken());
  }, []);

  function saveToken() {
    const trimmed = token.trim();
    if (!trimmed) {
      clearStoredAccessToken();
      setExistingToken(null);
      setToken("");
      return;
    }
    setStoredAccessToken(trimmed);
    setExistingToken(trimmed);
    setToken("");
    setTokenSaved(true);
    setTimeout(() => setTokenSaved(false), 2500);
  }

  function clearToken() {
    clearStoredAccessToken();
    setExistingToken(null);
    setToken("");
  }

  function save() {
    setError(null);
    const trimmed = key.trim();
    if (!trimmed) {
      setError("Paste your Anthropic API key first.");
      return;
    }
    if (!trimmed.startsWith("sk-ant-")) {
      setError("That doesn't look right — Anthropic keys start with sk-ant-…");
      return;
    }
    setStoredApiKey(trimmed);
    setExisting(trimmed);
    setKey("");
    setSaved(true);
    setTimeout(() => setSaved(false), 2500);
  }

  function clear() {
    clearStoredApiKey();
    setExisting(null);
    setKey("");
  }

  return (
    <AppShell>
      <h1 className="text-2xl font-bold text-navy mb-6">Settings</h1>

      <div className="card p-6 space-y-5 max-w-2xl">
        <div>
          <h2 className="font-semibold text-slate-900">Anthropic API key</h2>
          <p className="text-sm text-slate-500 mt-1">
            Required for analysis and chat. Get one at{" "}
            <a href="https://console.anthropic.com/settings/keys" target="_blank" rel="noreferrer" className="text-blue-600 underline">
              console.anthropic.com
            </a>
            . The key is stored only in your browser&apos;s localStorage and sent
            with each request that needs it. The server holds it encrypted on
            a queued job until the job finishes, then clears it.
          </p>
        </div>

        {existing && (
          <div className="bg-slate-50 border border-slate-200 rounded-md px-3 py-2 text-sm flex items-center justify-between">
            <span className="font-mono text-slate-700">{masked(existing)}</span>
            <button onClick={clear} className="text-xs text-red-600 hover:underline">
              Remove
            </button>
          </div>
        )}

        <div>
          <label className="label">{existing ? "Replace key" : "API key"}</label>
          <input
            type="password"
            placeholder="sk-ant-…"
            value={key}
            onChange={(e) => setKey(e.target.value)}
            autoComplete="off"
            spellCheck={false}
          />
        </div>

        {error && <div className="text-sm text-red-600">{error}</div>}
        {saved && <div className="text-sm text-green-700">Saved ✓</div>}

        <div className="flex gap-2">
          <button onClick={save} className="btn btn-primary">
            {existing ? "Update key" : "Save key"}
          </button>
        </div>
      </div>

      <div className="card p-6 mt-6 space-y-5 max-w-2xl">
        <div>
          <h2 className="font-semibold text-slate-900">Access token</h2>
          <p className="text-sm text-slate-500 mt-1">
            If the server has <code className="bg-slate-100 px-1.5 py-0.5 rounded">ACCESS_TOKEN</code> set,
            paste the same value here. It is sent with every request (and on
            PDF / report links) so this browser can reach the API. Leave blank
            if the server has no token configured. Stored only in this
            browser&apos;s localStorage.
          </p>
        </div>

        {existingToken && (
          <div className="bg-slate-50 border border-slate-200 rounded-md px-3 py-2 text-sm flex items-center justify-between">
            <span className="font-mono text-slate-700">{masked(existingToken)}</span>
            <button onClick={clearToken} className="text-xs text-red-600 hover:underline">
              Remove
            </button>
          </div>
        )}

        <div>
          <label className="label">{existingToken ? "Replace token" : "Access token"}</label>
          <input
            type="password"
            placeholder="paste ACCESS_TOKEN value"
            value={token}
            onChange={(e) => setToken(e.target.value)}
            autoComplete="off"
            spellCheck={false}
          />
        </div>

        {tokenSaved && <div className="text-sm text-green-700">Saved ✓</div>}

        <div className="flex gap-2">
          <button onClick={saveToken} className="btn btn-primary">
            {existingToken ? "Update token" : "Save token"}
          </button>
        </div>
      </div>

      <div className="card p-6 mt-6 max-w-2xl">
        <h2 className="font-semibold text-slate-900 mb-2">About this instance</h2>
        <p className="text-sm text-slate-500">
          This is a self-hosted deployment of <code className="bg-slate-100 px-1.5 py-0.5 rounded">web-app-tester</code>.
          App-level auth is optional: set <code className="bg-slate-100 px-1.5 py-0.5 rounded">ACCESS_TOKEN</code> on
          the server to require the token above on every request. If you leave
          it unset, anyone who can reach this page can see all applications,
          jobs, and reports — in that case put the deployment behind your own
          access proxy (Cloudflare Access, Tailscale, nginx basic auth, etc.).
        </p>
      </div>
    </AppShell>
  );
}
