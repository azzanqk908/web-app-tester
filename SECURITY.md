# Security

This is a self-hosted tool that drives a real headless browser against an
operator-supplied target and stores role credentials. Treat the deployment as
sensitive.

## Hardening built in

- **SSRF guard** — the browser is blocked from loopback / link-local / private
  ranges, validated after DNS resolution and re-checked on redirects. Override
  with `ALLOW_PRIVATE_TARGETS=true` to audit apps on private addresses.
- **Optional app auth** — set `ACCESS_TOKEN` to require a shared token on every
  API request. Unset = open (put it behind your own access proxy).
- **API port** binds to `127.0.0.1` on the host.
- **Non-root container** — the API runs as `pwuser`.
- **Encryption at rest** — role passwords and the per-job API key are
  Fernet-encrypted with a scrypt-derived key from `SESSION_SECRET`. Keep
  `SESSION_SECRET` off the data volume.
- **Upload + queue limits** — bounded doc count/size and a cap on concurrent
  jobs.

## Dependency audits

Run before releasing:

```bash
# Python
cd api && pip-audit -r requirements.txt
# Web
cd web && npm audit
```

`.github/dependabot.yml` opens weekly PRs for pip, npm, Docker base images and
GitHub Actions.

### Known residual advisories (npm)

`next` is pinned to the latest **14.2.x** patch, which clears the critical
middleware authorization-bypass and the bulk of the 14.2.15 advisories. A few
`next` advisories are fixed only in **Next 15/16** (a React 19 major upgrade)
and are tracked via Dependabot. They are **not reachable by this app's feature
usage**:

| Advisory | Requires | Used here? |
|----------|----------|------------|
| Image Optimization API DoS / cache / content-injection | `next/image` optimizer | No — no `next/image` |
| WebSocket-upgrade SSRF | WS upgrades | No — only an HTTP `/api` rewrite |
| i18n Pages Router middleware bypass | Pages Router + i18n | No — App Router, no i18n |
| RSC response cache poisoning | Server Components caching | Minimal — mostly client components |

When the Next 15/16 Dependabot PR is reviewed and the App Router code verified
under React 19, take the bump to clear these fully.
