# web-app-tester

A self-hosted tool that audits a web application **role by role** and ships a
PDF report. You give it a URL, a brief, and a credential set for each role.
Playwright logs in as each one, walks every sidebar route, captures
screenshots (including hidden-but-accessible pages), and Claude produces a
prioritised P0/P1/P2 report. You can then chat with the run to drill in.

Built for the case where you maintain a multi-role product and want a quick
"what does each role actually see" sweep before every release.

## Features

- **Role-by-role capture** — logs in as each role, captures sidebar items,
  visits every discovered route, classifies status (ok / blocked / empty /
  error / hidden-but-accessible).
- **Vision analysis** — Claude reviews the screenshots directly, not OCR.
- **Saved applications** — define a target + roles + docs once, re-run
  reviews with one click.
- **Supporting documents** — drop in user guides / role specs; the model
  treats them as the *promise* the app makes and flags drift.
- **Chat about the run** — ask follow-up questions; prompt caching keeps
  cost low across messages.
- **Bring your own API key** — your Anthropic key, stored only in your
  browser. The server holds it encrypted on a job row until the job
  finishes, then clears it.

## Architecture

Two containers, both behind a single `docker compose up`.

```
┌──────────────┐    /api/*    ┌──────────────┐
│  tester-web  │ ───────────► │  tester-api  │
│  Next.js 14  │              │  FastAPI     │
│  (port 3000) │              │  Playwright  │
│              │              │  Anthropic   │
└──────────────┘              │  reportlab   │
                              │  SQLite      │
                              └──────────────┘
```

- **API key** lives in `localStorage`, forwarded as
  `X-Anthropic-API-Key` on every request that needs it.
- **Role passwords + the job's API key** are encrypted at rest with a
  per-deployment `SESSION_SECRET` (Fernet with a scrypt-derived key).
- **Optional app-level auth.** Set `ACCESS_TOKEN` and every API request must
  carry it (`X-Access-Token` header, or `?access_token=…` on direct PDF /
  report links — paste the same value into Settings). Leave it unset to keep
  the API open and put the deployment behind your own access proxy
  (Cloudflare Access, Tailscale, nginx basic auth, etc.).
- **SSRF guard.** The headless browser is blocked from loopback / link-local /
  private network ranges (after DNS resolution, redirects included). Set
  `ALLOW_PRIVATE_TARGETS=true` to audit apps on private addresses.
- **API port** is bound to `127.0.0.1` on the host; only the web UI port is
  reachable externally.

## Quickstart

You need Docker + Docker Compose, plus an [Anthropic API
key](https://console.anthropic.com/settings/keys).

```bash
git clone https://github.com/azzanqk908/web-app-tester.git
cd web-app-tester
bash scripts/start.sh
```

That generates a `SESSION_SECRET`, writes `.env`, and brings the stack up.

Open <http://localhost:8764>, click **Settings**, paste your Anthropic API
key (`sk-ant-…`). You're ready.

To change ports or the default model, edit `.env` after the first run, or
pre-set the env vars before running `start.sh`:

```bash
WEB_PORT=9000 API_PORT=9001 DEFAULT_MODEL=claude-opus-4-7 bash scripts/start.sh
```

## Submitting a job

1. Create an Application: name, target URL, an optional brief, role
   credentials (label + username + password), and any supporting docs.
2. From the Application page, click **Run new test** and add a one-line
   note about what to check this run.
3. Watch the live progress log. When it finishes you get a PDF and a
   chat panel.

The PDF lives at `data/reports/<job-id>.pdf` inside the container's
volume; the UI also serves it via `GET /api/jobs/{id}/pdf`.

## Cost

You're billed by Anthropic per the model you pick. Rough budget for one
medium-sized app (3 roles, ~20 routes each) using Sonnet 4.6:

| Step             | Tokens (typical) | Cost |
|------------------|------------------|------|
| Analysis call    | ~150k in / 5k out | ~$0.55 |
| Each chat reply  | ~5k cache-read + ~1k out | ~$0.03 |

Opus is ~5× more expensive; Haiku is ~3× cheaper. Switch via Settings →
default model, or per-job from the Application page.

## Model options

- `claude-haiku-4-5` — cheapest, fine for simple sites.
- `claude-sonnet-4-6` — **default**; best price/quality for this workload.
- `claude-opus-4-7` — most capable; use when you've seen Sonnet miss
  subtle access-control issues you care about.

## Data + retention

- All state lives in `./data/` (mounted into the API container).
- Jobs auto-purge after `RETENTION_DAYS` (default 30 — change in
  `docker-compose.yml`).
- **Saved Applications (and their stored role passwords) are kept until you
  delete them** — by design, since they're reusable test templates. Deleting
  an Application removes its credentials and docs. There is intentionally no
  time-based expiry for saved credentials; if you want one, see the note in
  `api/app/cleanup.py`.
- Role passwords + the per-job API key are Fernet-encrypted with a
  **scrypt**-derived key from `SESSION_SECRET`. If you lose the secret you
  lose access to existing stored credentials.
- **Keep `SESSION_SECRET` off the data volume.** It is the key that decrypts
  everything in `./data`; set it via the environment / `.env`, never write it
  into the mounted data directory. Data written under the previous SHA-256
  derivation still decrypts (a MultiFernet keeps the legacy key) and upgrades
  to scrypt the next time it's re-saved, so no password re-entry is needed.

## Gotchas

- **Discovery sometimes misses sidebar items on a fresh login** (page not
  hydrated). The per-role pass catches it.
- **Never put long free-text in a reportlab `Table` cell** — they can't
  page-break. The PDF builder already renders long fields outside tables.
- **Subpath-mounted apps**: post-login URLs with a path component used to
  produce 404s; the runner now resolves routes against the URL origin.

## License

MIT.
