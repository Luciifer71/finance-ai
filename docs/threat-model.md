# Threat model: Finance AI backend (private beta)

Scope: the API (`services/api`), its background worker, the PostgreSQL database and the
developer tooling, for two users on a single hosted instance. The mobile app is its partner's
own document. Last reviewed: 2026-11-30 (M11).

Test paths below are relative to `services/api/tests/`.

## 1. Assets

| Asset | Why it matters |
|---|---|
| Ledger: transactions, balances, statement snapshots | Personal financial history; numbers people act on |
| Imported statement rows (`import_rows`) | Raw bank narrations: merchant names, UPI handles, references |
| Goals, budgets, categories, rules | Personal plans and habits |
| Identity mapping (`users`: auth subject, email) | Links a person to their data |
| Access tokens (Supabase JWTs) | Whoever holds one acts as that user until it expires |
| Signing keys (Supabase JWKS; local dev key in `.dev-keys/`) | Can mint tokens |
| Database credentials, backups (`backups/`) | Full copy of everything above |
| Audit trail (`access_audit`, `transaction_events`, `goal_events`) | Evidence of who changed or took what |

## 2. Actors

- **The two users**: trusted with their own data only, never each other's.
- **A user's stolen or leaked token**: someone else acting as that user.
- **Anonymous internet caller**: can reach public routes and send any request.
- **Malicious file content**: a statement CSV crafted to break parsing or a spreadsheet later.
- **Operator (Krishay)**: runs the host, database and backups; trusted.
- **Supply chain**: Python packages, GitHub Actions, Docker images.

## 3. Entry points

1. `GET /health`, `GET /health/ready`: public.
2. `/api/v1/*`: every route requires a valid bearer token (router-level dependency).
3. `POST /api/v1/imports`: multipart file upload (the riskiest input).
4. `GET /api/v1/export`: returns all of a user's data in one zip.
5. `POST /api/v1/assistant/ask`: free text.
6. Worker (`python -m app.worker`): reads the `jobs` table; no network listener.
7. Developer commands (`scripts/dev.py`): local only; `token` works only with `AUTH_MODE=dev`.
8. CI (GitHub Actions) and the Git history.

## 4. Threats by STRIDE category

### Spoofing (pretending to be someone)
| Threat | Mitigation | Proof |
|---|---|---|
| Forged, tampered, expired or wrongly issued JWT | Local verification against JWKS: asymmetric algorithms only (ES256/RS256, never HS* or `none`), `kid` required, issuer, audience, `exp`/`iat`/`nbf` checked against the injected clock with 30 s leeway | `test_auth.py` (`test_tampered_payload_is_rejected`, `test_hs256_token_is_rejected_even_with_a_known_kid`, `test_unsigned_token_is_rejected`, `test_wrong_issuer_is_rejected`, `test_expired_token_is_rejected`, ...) |
| Dev-mode tokens used in production | Production refuses to start with `AUTH_MODE=dev` or without JWKS settings | `test_foundation.py::test_production_requires_jwks_settings_and_database` |
| Guessing tokens / credential stuffing against the API | Same 401 for every reason; per-address limit (60/min) before sign-in; 5 failures in 15 min from one address write an `access_audit` row | `test_security.py::test_five_failed_sign_ins_in_15_minutes_write_one_audit_row`, `test_repeated_failures_also_hit_the_address_limit` |
| Faking the caller address with `X-Forwarded-For` to dodge limits | Header ignored unless `TRUST_PROXY_HEADERS=true` (hosting behind a known proxy) | `test_security.py::test_forwarded_header_is_ignored_unless_trusted` |

### Tampering (changing data that should not change)
| Threat | Mitigation | Proof |
|---|---|---|
| Changing a transaction's facts (amount, date, account) | Database trigger rejects it, even through raw SQL; only category, notes, exclusion and type are editable, each with an audit event | `test_ledger_integrity.py::test_database_rejects_changes_to_source_facts_even_through_raw_sql` |
| Rewriting history | `transaction_events` and `goal_events` are append-only (triggers) | `test_ledger_integrity.py::test_events_are_append_only` |
| Writing into another user's account, category or transaction | Composite `(id, user_id)` foreign keys; every query user-scoped | `test_postgres_integrity.py::test_cannot_use_another_users_account`, `test_ledger_integrity.py::test_other_users_transactions_cannot_be_paired_or_linked` |
| The assistant (free text) changing data | Deterministic intents only; mutation words declined; the request runs in a PostgreSQL read-only transaction | `test_assistant_api.py::test_the_database_refuses_writes_during_a_question`, `test_no_question_writes_anything` |
| Importing the same rows twice, or racing two imports | Fingerprints with occurrence numbers, unique `(account_id, fingerprint)`, idempotent commit | `test_imports_api.py::test_property_import_twice_equals_import_once`, `test_rows_imported_by_another_file_between_preview_and_commit_are_skipped` |
| SQL injection | SQLAlchemy parameterized queries only; `LIKE` wildcards escaped | `test_transactions_api.py::test_filters_and_search`; review rule in `CLAUDE.md` |
| CSV formula injection when a user opens the export in a spreadsheet | Cells starting with `=`, `+`, `-`, `@`, `'`, tab or CR are prefixed with `'` | `test_export.py::test_csv_cells_are_escaped_against_formula_injection` |

### Repudiation (denying an action)
| Threat | Mitigation | Proof |
|---|---|---|
| "I never exported / imported that" | `access_audit` row per export and import (no amounts, tokens or file contents) | `test_export.py::test_export_contents_manifest_and_audit`, `test_imports_api.py` |
| "I never changed that category" | One `transaction_events` row per edit, with before/after and actor | `test_ledger_integrity.py::test_each_edit_writes_exactly_one_event_with_before_and_after` |

### Information disclosure (seeing what you should not)
| Threat | Mitigation | Proof |
|---|---|---|
| User B reading user A's data | Every repository query filters by `user_id`; another user's record is 404, never 403; isolation harness over every resource | `test_isolation.py`, `test_export.py::test_export_never_contains_another_users_data`, `test_assistant_api.py::test_another_users_data_is_never_seen` |
| Tokens, keys or personal data in logs | JSON logs with redaction (bearer tokens, JWTs, secret keys, 6+ digit runs); user id hashed; **every log line of the whole test run is checked** and the run fails on a token, key, password or email | `conftest.py::pytest_sessionfinish`, `test_security.py::test_the_log_check_sees_every_request_and_would_catch_a_leak`, `test_auth.py::test_tokens_never_appear_in_logs` |
| Error messages leaking internals or data | RFC 9457 problem responses with stable codes; job errors store only the exception type | `test_foundation.py::test_problem_error_becomes_rfc9457_problem`, `test_jobs.py::test_failing_handler_ends_dead_and_leaves_everything_usable` |
| Responses cached by a browser or proxy | `Cache-Control: no-store`, `X-Content-Type-Options: nosniff`, `Referrer-Policy: no-referrer` on `/api/v1` | `test_foundation.py::test_api_responses_carry_security_headers` |
| Secrets committed to Git | `.env` ignored; Gitleaks scans history in CI; fixtures synthetic only | CI "Secret scanning" job |
| IP addresses stored in the audit table | Only an HMAC of the address with a random in-memory key | `test_security.py::test_address_hash_is_keyed_and_stable` |

### Denial of service (making it unusable)
| Threat | Mitigation | Proof |
|---|---|---|
| Flooding the API | 120 requests/min per user; 60/min per address before sign-in; 429 with `Retry-After` | `test_security.py::test_general_limit_per_user_with_retry_after`, `test_public_routes_are_limited_per_address` |
| Expensive endpoints | 10 imports, 5 exports, 30 assistant questions per user per hour; every attempt counts | `test_security.py::test_every_import_attempt_counts_even_rejected_files`, `test_export_limit`, `test_assistant_limit` |
| Huge bodies or files | 1 MB body limit (413) on JSON routes; uploads 5 MB and 20,000 rows | `test_foundation.py::test_body_over_limit_is_rejected_with_413`, `test_imports_api.py::test_file_over_the_size_limit_is_rejected`, `test_file_over_the_row_limit_is_rejected` |
| Slow queries on a big ledger | `dev.py perf`: 50,000 transactions, every read under 0.6 s, a 5,000-row commit in 0.6 s; indexes chosen with `EXPLAIN ANALYZE` (see `PROGRESS.md`) | `scripts/dev.py perf`, `test_regressions.py::test_committing_a_large_statement_inserts_every_row` |
| A failing background job blocking the queue | `FOR UPDATE SKIP LOCKED`, backoff with jitter, dead-letter after max attempts, stale-lock recovery | `test_jobs.py::test_two_workers_never_claim_the_same_job`, `test_failed_job_waits_for_its_backoff`, `test_stale_running_jobs_are_requeued_or_dead` |

### Elevation of privilege (doing more than allowed)
| Threat | Mitigation | Proof |
|---|---|---|
| A route added without authentication | Authentication is a router-level dependency; a test walks the OpenAPI spec and expects 401 on every `/api/v1` route without a token | `test_auth.py::test_every_api_route_returns_401_without_a_token`, `test_security.py::test_import_export_and_assistant_need_sign_in` |
| Prompt injection turning the assistant into an agent | No language model; injection-style text is declined; the database refuses writes for the request | `test_assistant_domain.py` table (`not_allowed` rows) |
| CORS letting another website call the API with a user's browser | Only origins listed in `CORS_ALLOW_ORIGINS`; tokens are bearer headers, not cookies | `app/main.py` |

## 5. Job retry review (M11)

- A job's handler changes and its `succeeded` status commit in **one** transaction, so a crash
  either keeps both or neither.
- `categorize_import` locks the rows it changes (`FOR UPDATE SKIP LOCKED`) and only touches rows
  whose category source is still `none`, so running it twice (or two workers after a stale-lock
  re-queue) changes nothing the second time and never overwrites a user's choice
  (`test_jobs.py::test_rerunning_a_succeeded_job_is_a_no_op`,
  `test_user_categorized_rows_are_never_overwritten_by_rules`).
- A worker that is merely slow (over 10 minutes) can have its job re-queued; the second run is a
  no-op for the reason above. Accepted.

## 6. Accepted risks (private beta)

1. **Rate limits are per process and in memory**: a restart forgets them and two API processes
   would double them. Fine for one instance; move to the database or a shared store before
   scaling out.
2. **The address-hash key is random per process**: after a restart, repeated failures from the same
   address are no longer linked to earlier audit rows. Accepted to avoid storing another secret.
3. **No encryption at the application level**: data is protected by the database host
   (disk encryption and access control are the hosting provider's). Local backups in `backups/`
   are plain `pg_dump` files: keep them on an encrypted disk.
4. **A stolen token works until it expires** (Supabase default lifetime). There is no server-side
   revocation list; signing out everywhere is done in Supabase.
5. **The assistant declines some harmless questions** (any mention of "her", "friend", ...):
   conservative on purpose.
6. **Single region, single database**: no failover; restore from backup (`scripts/dev.py restore`)
   is the recovery path, dry-run recorded in `PROGRESS.md`.
7. **Dependencies** are pinned with compatible ranges, not hashes; reviewed when updated.

## 7. When to revisit

Before hosting publicly, before adding a third user or any sharing between users, before adding a
language model (stretch S3), and whenever a new entry point is added.
