# Runbook: Finance AI backend (v0.1 private beta)

Everything an operator (Krishay) needs to run, check, back up and recover the backend.
Commands are for **Windows PowerShell** from the repository root; on Linux/macOS use
`.venv/bin/python` instead of `.\.venv\Scripts\python.exe`.

## 1. Set up from zero (Windows)

1. Install **Python 3.12**, **Docker Desktop** (start it once) and **Git**.
2. Get the code and create the virtual environment at the repository root:
   ```powershell
   git clone https://github.com/Luciifer71/finance-ai.git
   cd finance-ai
   py -3.12 -m venv .venv
   .\.venv\Scripts\python.exe -m pip install -e "services/api[dev]"
   Copy-Item .env.example .env
   ```
   `.env` holds local settings and is never committed. Keep `AUTH_MODE=dev` until Supabase is set
   up. **Use `127.0.0.1`, never `localhost`**, in database URLs (on Windows `localhost` hangs
   about two minutes per connection).
3. Start PostgreSQL 17 and create the tables:
   ```powershell
   .\.venv\Scripts\python.exe scripts\dev.py up
   .\.venv\Scripts\python.exe scripts\dev.py migrate
   ```
4. Prove everything works (all 10 steps must say PASS):
   ```powershell
   .\.venv\Scripts\python.exe scripts\dev.py check
   ```
5. Run it:
   ```powershell
   .\.venv\Scripts\python.exe scripts\dev.py serve      # API on http://127.0.0.1:8000/docs
   .\.venv\Scripts\python.exe scripts\dev.py worker     # background jobs (second terminal)
   ```
6. Optional sample data and a token:
   ```powershell
   .\.venv\Scripts\python.exe scripts\dev.py seed
   .\.venv\Scripts\python.exe scripts\dev.py token user.a@example.test
   ```

## 2. Everyday checks

| Command | What it proves |
|---|---|
| `scripts\dev.py check` | Migrations, round trip, 577 tests with coverage gate, lint, types, contract, demo |
| `scripts\dev.py demo` | Journeys 1-12 through the HTTP API on a scratch database: 38/38 PASS |
| `scripts\dev.py perf` | Timings with 50,000 transactions (target under 1 s each) |
| `GET /health` | The process is up (no database) |
| `GET /health/ready` | The database answers and migrations are at head (503 otherwise) |

## 3. Migrations

- Apply: `scripts\dev.py migrate` (dev and test databases), or with a custom URL:
  `$env:DATABASE_URL="..."; cd services\api; ..\..\.venv\Scripts\python.exe -m alembic upgrade head`.
- Check all of them go up and down cleanly: `scripts\dev.py migration-roundtrip`.
- **Never edit a migration that is on `main`.** Add a new one:
  `cd services\api; ..\..\.venv\Scripts\python.exe -m alembic revision -m "what changed"`, edit it,
  then run `scripts\dev.py check` (its "alembic check" step fails if models and migrations differ).
- After pulling new code, run `scripts\dev.py migrate` before `serve`; `/health/ready` reports
  `"migrations": "behind_or_unknown"` (and 503) until you do.

## 4. Backup and restore

- **Back up** (writes `backups\finance-<date>-<time>.dump`, a `pg_dump` custom-format file):
  ```powershell
  .\.venv\Scripts\python.exe scripts\dev.py backup
  ```
  Keep `backups\` on an encrypted disk (BitLocker): the file is a full, unencrypted copy.
- **Restore** (replaces the dev database; destructive, so it needs `--yes`):
  ```powershell
  .\.venv\Scripts\python.exe scripts\dev.py restore backups\finance-YYYYMMDD-HHMMSS.dump --yes
  ```
  Stop `serve` and `worker` first, then `scripts\dev.py migrate`, then start them again.
- A real dry run (backup, restore, row counts equal) is recorded in `docs/handoff/PROGRESS.md`.
- Each user can also download all their own data: `GET /api/v1/export` (zip with a SHA-256
  manifest). The restore test proves an export can be loaded again and re-exported identically.

## 5. Rotating authentication keys

**Supabase (production, `AUTH_MODE=jwks`).** The API never holds a secret: it fetches Supabase's
public keys (JWKS) and caches them for 10 minutes; a token with an unknown key id triggers one
refresh. To rotate:
1. In Supabase, *create* a new signing key (standby). Wait at least 10 minutes so the API has seen it.
2. Make the new key current in Supabase. New tokens use it; old tokens keep working until they expire
   because the old public key is still published.
3. After the longest token lifetime has passed, revoke the old key in Supabase.
If tokens are suspected stolen: revoke the key immediately (everyone signs in again) and check
`access_audit` for `auth_failed_repeatedly` rows.

**Development (`AUTH_MODE=dev`).** The key pair lives in `.dev-keys/` (ignored by Git). To rotate,
stop the API, delete `.dev-keys\`, start it again: a new key is created and old dev tokens stop
working. Production refuses to start in dev mode.

## 6. Incident basics

1. **Look first.** Logs are JSON lines with `request_id`, path template, status, duration and a
   hashed user id. They never contain tokens, amounts or emails; a user can give you the
   `X-Request-ID` from a failed response to find the line.
2. **API down or 5xx:** `GET /health` (process) then `GET /health/ready` (database, migrations).
   Database down: `scripts\dev.py up`. Migrations behind: `scripts\dev.py migrate`.
3. **Sign-in failing for everyone:** check `AUTH_JWKS_URL`/`AUTH_ISSUER`; a JWKS outage answers 503
   (`auth.keys_unavailable`), not 401.
4. **Jobs stuck:** `GET /api/v1/jobs/{id}`. `failed` retries automatically with backoff; `dead` after
   5 attempts (`last_error` holds only the error type). Stale running jobs (worker died) are re-queued
   after 10 minutes. Re-running is safe: handlers are idempotent.
5. **Many 429s:** rate limits are per process and in memory; a restart resets them. Behind a hosting
   proxy, set `TRUST_PROXY_HEADERS=true` so users are not counted as one address.
6. **Suspected data leak or wrong numbers:** stop the API, take a backup, write down what you saw,
   then investigate. Never fix ledger rows by hand: facts are immutable by design; use the audited
   API edits.
7. After any incident, add what you learned to `docs/handoff/PROGRESS.md`.

## 7. Known limitations (v0.1)

- **Statement files only.** No bank or UPI connection; Indian banks offer no lawful free API for this.
  Only CSV imports (no PDF or Excel); one generic bank profile, **not yet verified** against a real
  statement; a second bank profile waits for a redacted sample.
- **Single instance.** Rate limits and the failed sign-in counter live in one process's memory.
- **No language model.** The assistant uses fixed rules; it declines anything it cannot read, and
  some harmless questions (for example mentioning "her" or "friend").
- **Forecasts need history:** 60 days and 2 complete months, otherwise "insufficient history".
- **INR only**, India time for "today", Indian date formats.
- **No server-side token revocation**; sign-outs happen in Supabase.
- **No hosting yet**: the iPhones need an HTTPS host (see `docs/handoff/HUMAN_TODO.md`).
- See also the accepted risks in `docs/threat-model.md`.
