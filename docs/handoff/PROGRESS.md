# Backend progress

Claude Code: read this at the start of every session and update it after every completed task.
Keep it short and current. Newest entries at the top of each list.

MERGE_POLICY: auto-after-green-ci
<!-- Change to "wait-for-human" if Krishay wants to review each PR before it merges. -->

## Status
- Current milestone: none left: M0-M13 done (second bank profile blocked on a sample); release
  candidate waiting for Krishay's review and tag
- Status: RELEASE CANDIDATE
- Branch: `claude/hopeful-euler-ro7kla`, restarted from main after each merge (M0-M4 PR #7,
  M5-M9 PR #8, M10 PR #9, M11 PR #10, M12 PR #11); Krishay pushes a `feat/m<N>-...` copy and the PR comes from it
- Last updated: 2026-11-30

## Milestones
| ID | Name | Status | PR | Learning note |
|---|---|---|---|---|
| pre | Ledger schema v2, fingerprints | done | #6 | (explained in chat) |
| M0 | Foundation and guardrails | done | #7 | docs/learning/M0-foundation.md |
| M1 | Authentication and user isolation | done | #7 | docs/learning/M1-authentication.md |
| M2 | Accounts, categories, balances, transaction reads | done | #7 | docs/learning/M2-accounts-balances.md |
| M3 | CSV import pipeline | done | #7 | docs/learning/M3-csv-import.md |
| M4 | Ledger integrity | done | #7 | docs/learning/M4-ledger-integrity.md |
| M5 | Jobs and categorization | done | #8 | docs/learning/M5-jobs-categorization.md |
| M6 | Reports and budgets | done | #8 | docs/learning/M6-reports-budgets.md |
| M7 | Week-2 gate: export, restore, isolation, end-to-end | done | #8 | docs/learning/M7-export-restore-seed.md |
| M8 | Goals, wishlist, projections, purchase scenario | done | #8 | docs/learning/M8-goals-scenarios.md |
| M9 | Forecast and insights | done | #8 | docs/learning/M9-forecast-insights.md |
| M10 | Assistant | done | #9 | docs/learning/M10-assistant.md |
| M11 | Security, reliability, performance | done | #10 | docs/learning/M11-security-performance.md |
| M12 | Provider matrix and import diagnostics | done (2nd profile blocked) | #11 | docs/learning/M12-providers-diagnostics.md |
| M13 | Release candidate and acceptance | done | #12 | docs/learning/M13-release-candidate.md |

## Current task checklist
(Write the current milestone's task list here as you plan it; tick items as they finish.)

## Decisions
(Date, decision, reason. Include every dependency added and every deviation from the handoff.)
- 2026-11-30 M13: the demo runs with a fixed "today" (18 Nov 2026, like the tests) so journeys 9-10
  (forecast, insights) have stable hand-calculated answers; it previously used the real clock. The
  export check compares the manifest's transaction count with the transaction list instead of a
  hard-coded number. No release tag created (handoff rule); listed in HUMAN_TODO.
- 2026-11-30 Krishay's answer for M12: `POST /imports/detect` has its own limit, 30 per hour per
  user (`RATE_LIMIT_DETECT_PER_HOUR`), separate from the 10 imports per hour.
- 2026-11-30 M12: detect reads only the first 30 CSV lines, saves nothing, writes no audit row
  (nothing is imported). Suggestion = the fitting profile with the most matched columns; a verified
  profile wins a tie. Row messages now quote the offending cell (the user's own file; never logged)
  and show date examples in the profile's own formats; `how_to_fix` is a plain response field filled
  from `ROW_HELP` (no computed property, to avoid a `type: ignore`). Second bank profile: **blocked**,
  no redacted real sample yet (HUMAN_TODO).
- 2026-11-30 M12 provider research: this session's Default environment blocked every bank and
  app site. Krishay approved a personal environment `finance-ai` (exact hosts only) and then the new
  `.bank.in` addresses. Verified from official pages: HDFC, Kotak, Google Pay, Paytm; ICICI path and
  Bank of Baroda feature only. Unverified: SBI (site unreachable), PhonePe (help page unreachable),
  BHIM (no export described). RBI AA directions quoted for context; AA is out of scope.
- 2026-11-30 Krishay's answers for M11: (1) 5 failed sign-ins from one address within 15 minutes
  write one `access_audit` row (`auth_failed_repeatedly`, user_id null) with an HMAC of the address,
  never the address; (2) `X-Forwarded-For` ignored unless `TRUST_PROXY_HEADERS=true` (for hosting
  behind a known proxy; then the last entry is used); (3) every import/export/assistant attempt counts
  toward its limit, also rejected ones.
- 2026-11-30 M11: rate limits are in-process token buckets keyed by the token subject (general) or
  user id (imports/exports/assistant), per address before sign-in and on health routes; single
  instance only (documented accepted risk). The HMAC key is random per process (no new secret to
  manage; repeats are not linked across restarts). A missing token counts as a failed sign-in.
  Tests and the demo keep `RATE_LIMIT_ENABLED=false`; `tests/test_security.py` turns it on with a
  fake monotonic clock. The session-wide log check also forbids email addresses in logs.
- 2026-11-30 M11 performance fixes (from `dev.py perf` + EXPLAIN ANALYZE): import commit uses one
  `INSERT ... SELECT` from `import_rows` (was one multi-VALUES INSERT that broke above ~5,900 rows:
  65,535-parameter limit); "imported meanwhile" rows are found by comparing returned fingerprints in
  Python instead of a NOT EXISTS update (stale statistics gave it a 1.9 s plan). Transfer matching with
  `touching` runs one query per side starting from the given ids, with `posted_on BETWEEN d-3 AND
  d+3` instead of `abs(...) <= 3`. New migration 5e1a9c3b7d20: `ix_transactions_user_amount_posted`
  (transfer matching) and partial `ix_transactions_refund_of` (refund checks). Other IN lists stay
  under the limit at the 20,000-row maximum (largest ~40,000 values).
- 2026-11-30 M11 job retry review: no change needed. Handler changes and `succeeded` commit together;
  `categorize_import` locks rows (`SKIP LOCKED`) and only touches `category_source = 'none'`, so a
  second run (or a re-queued slow job) is a no-op. Recorded in `docs/threat-model.md` section 5.
- 2026-11-29 Krishay's answers for M10: (1) a question without a period is answered with "Which
  period?" (no guess); (2) "Can I afford X?" without a named account adds bank, cash and wallet
  balances (credit accounts left out), status estimated if any is; the balance answer shows the same
  total; (3) two questions at once are declined with both as suggestions; (4) "show transactions"
  lists the 20 newest, totals over all matches.
- 2026-11-29 M10: no LLM (stretch S3 not started). The assistant request runs in a PostgreSQL
  read-only transaction (`SET TRANSACTION READ ONLY`), on top of the row-count test. Budget status
  and forecast without a period use the same defaults as their REST endpoints (current month, 3
  months). Amount filters, "last N days", "45k"/"lakh" shorthand and day numbers are declined as
  `unsupported`/`needs_amount` instead of being ignored. "How much did I spend at Swiggy?" (words left
  after the known ones) becomes a transaction search with totals. Top merchants are expenses before
  refunds (no REST endpoint; checked by hand). Category names match by full name or first word
  ("food" -> Food & Dining), expense categories only; "cash flow" never matches "Cash withdrawal".
  Other-people words include pronouns (her, his, their), so some harmless questions are declined:
  conservative on purpose. Transaction repository filters moved into one `_conditions` helper so the
  list and the new totals use identical filters.
- 2026-11-29 Krishay's answers for M9: (1) forecast range MAD uses up to the last 12 complete months'
  net cash flow; (2) the unusual-spending rule checks expenses posted in the last 30 days; (3) 6+
  complete months but MAD not below 25% of mean absolute net -> confidence `medium`; (4) each insight
  cites up to its 10 largest transactions.
- 2026-11-29 M9: Forecast eligibility: at least 60 days from the first transaction to today and at
  least 2 complete months (same "complete month" rule as goal projections, shared code). Uses up to
  the last 12 complete months; forecasts start next month (the current month is not forecast).
  Seasonality factor is 1 when the 12-month mean is 0 or negative. Insights are computed on request
  (no `detect_recurring` job: not needed, simpler). Recurring gap median is rounded half-up to whole
  days; a payment is "due" when next_expected is today..today+14. Insight order: budget at risk,
  unusual, recurring due, top categories.
- 2026-11-29 Krishay's answer on commits: this cloud session's own signing is turned off for this repo
  (its key is not on his GitHub account, so GitHub showed "Unverified"); commits are unsigned with
  author name `Luciifer71` <krishayshah77@gmail.com>; merges done on GitHub are signed (Verified).
- 2026-11-29: Krishay's decision: the four Karpathy working principles are now part of the project
  `CLAUDE.md`, and **when something is unclear, ask him first** (simple words, clear options, say if
  it affects money, privacy or security). Nothing is deleted without his approval. M9 paused until
  the code review findings are approved.
- 2026-11-29: Code review cleanup approved by Krishay. Deleted dead code: `get_owned()`,
  `next_period_start()`, `database.get_session()`, `app/domain/finance.py` + `tests/test_finance.py`
  (replaced by fingerprints and `domain/reports.py`), `docs/day-01-checklist.md`. Fixed: seed rule
  priority uses its constant; services/ai README marks M9/M10 files as planned; budgets take both
  timestamps from the injected clock (test added); HUMAN_TODO lists Krishay's open items; PROMPTS.md
  follows the ask-first rule. Kept for M9-M13: rate-limit settings, access_audit, parser header
  counts, format_money, merchant normalization, report queries, job runner, external_id column.
- 2026-11-18: From M5 on, commits carry a `Co-Authored-By: Claude` trailer (Krishay's request);
  author stays Krishay. Each milestone is pushed when done.
- 2026-11-18 M8: Extra goal event type `details_changed` (name, priority, link) so that every
  change is in the history; the handoff's list covers only target, date, status and notes.
- 2026-11-18 M8: Contributions/withdrawals are refused on abandoned goals (409); allowed on achieved
  ones. Lowering the target to at or below the saved amount also auto-achieves (actor system).
- 2026-11-18 M8: "Complete month" for the default saving rate: a calendar month before the current
  one, starting on or after the user's first transaction date (a first month that starts mid-month
  is skipped, so it cannot understate saving).
- 2026-11-18 M8: `whole_months_between` counts completed months (18 Nov -> 17 May = 5); a past target
  date gives `months_until_target = 1` plus `target_date_passed: true`.
- 2026-11-18 M8: Purchase scenario takes an optional `category_id` so the right category budget is
  checked; the all-spending budget is always checked. Balance after = base balance - amount, and
  it keeps the base balance's verified/estimated status. Response says `written: false`.
- 2026-11-18 M7: Export adds `transaction_events.json` (audit history is the user's data too) and
  puts balance snapshots inside `accounts.json`. Not exported: jobs, import staging rows,
  categorization rules, access_audit (operational). The manifest has no timestamp, and the zip uses
  fixed entry timestamps, so identical data gives an identical file.
- 2026-11-18 M7: CSV escaping also prefixes cells that start with `'`, so un-escaping is exact.
- 2026-11-18 M7: The restore function is test-only (`tests/export_restore.py`), restoring as a new
  user into a scratch database `finance_restore_scratch`.
- 2026-11-18 M7: Seed users `user.a@example.test` / `user.b@example.test`: 3 complete months before
  the current one plus the current month up to today; deterministic per user and month; ATM
  withdrawals paired to the wallet; one Amazon order with a linked partial refund; budgets for the
  current month.
- 2026-11-18: `scripts/dev.py demo` (app/tools/demo.py) built early (handoff lists it for M13)
  because manual testing in /docs was tiring and error-prone (Swagger pre-fills placeholder ids).
  It runs journeys 1-7 on a scratch database with 26 checked values; also a pytest, a CI step and
  the last step of `dev.py check`. M13 extends it to journeys 8-12.
- 2026-11-18 fix: found while Krishay tried /docs by hand. (1) Access log showed "/accounts"
  instead of "/api/v1/accounts" (FastAPI 0.16x reports routes without router prefixes); the
  middleware now rebuilds the full template. (2) Redaction mangled our own request ids (hex with 6+
  digits); request_id/user/job_id are exempt. (3) OpenAPI documented FastAPI's `{"detail": [...]}`
  422 shape; it now documents the real `application/problem+json` Problem/ValidationProblem and a
  401 on every /api/v1 operation (`core/openapi.py`).
- 2026-11-18 M6: Reports use SQL aggregation; a test checks SQL totals equal the pure Python
  definitions (`domain/reports.py`) for every day/week/month/year bucket of the fixture.
- 2026-11-18 M6: Timeseries returns every period in the range (empty ones as zeros); the first and
  last buckets are clipped to `from`/`to`; at most 400 buckets (422 `report.too_many_buckets`).
- 2026-11-18 M6: Category share percent is relative to total net spending, `null` when that total
  is 0 or negative. Expenses with no category and those in "Uncategorized" are one bucket.
- 2026-11-18 M6: Budget `spent` = the whole month's net spending (section 6.8 literally), so
  future-dated manual rows in the current month count. Budgets for income categories are refused.
  Budget month and category are fixed after creation (delete and recreate); budgets can be
  deleted (plans, not ledger facts). Projection outside the current month: `not_current_month`.
- 2026-11-18 M6: The isolation harness now treats every `*_id` field as an id (stricter leak check).
- 2026-11-18 M5: A claim counts as an attempt (attempts + 1 when a job starts), so a worker crash
  also uses an attempt; after an exception the job is `failed` until `run_after`, then the next
  poll returns it to `queued` (the handoff's "failed -> back to queued").
- 2026-11-18 M5: Jitter: delay = min(2^attempts, 900 s) x (0.75 + 0.25 x random).
- 2026-11-18 M5: `jobs.last_error` stores only the exception type name (messages may hold user data).
- 2026-11-18 M5: `enqueue` takes `run_after` from the injected clock (not the DB's `now()`); found
  because tests with a frozen clock failed once the real time passed the frozen time.
- 2026-11-18 M5: Rule precedence: user > seed, then lower priority (user 10, seed 100), then longer
  pattern. A rule only applies when its category kind fits the type (expense/refund -> expense,
  income -> income); transfers are never categorized. Rules match whole words of all merchant
  tokens. `create_rule` uses the 3-token normalized merchant as pattern and upserts.
- 2026-11-18 M4: Immutable fact columns (trigger): id, user_id, account_id, amount, direction,
  posted_on, occurred_at, description, source, external_id, fingerprint, import_id,
  import_row_number, created_at. DELETE on transactions is not blocked by a trigger (no code path
  deletes; a future "delete my account" may need it) - recorded as an accepted gap.
- 2026-11-18 M4: Transfer group validity is enforced in the service and by a DEFERRABLE INITIALLY
  DEFERRED constraint trigger (fires at commit; tests use SET CONSTRAINTS ALL IMMEDIATE).
- 2026-11-18 M4: `transaction_events.seq` (identity) orders events; `created_at` is identical for
  every event written in one DB transaction. One PATCH = one event (`category_changed`,
  `notes_changed`, `exclusion_changed`, `type_changed`, or `edited` for several fields); a no-op
  PATCH writes nothing. Other types: transfer_paired/unpaired, refund_linked.
- 2026-11-18 M4: PATCH type changes are limited to income <-> refund on credits; transfers only
  via pairing. If the current category no longer fits the new type it is cleared (in the event).
- 2026-11-18 M4: Auto-pair (actor system) runs inside the import commit transaction and requires
  mutual uniqueness: the new row has exactly one candidate and that candidate has exactly one.
  Manual pairing does not require the 3-day window (bank transfers can be slow).
- 2026-11-18 M4: Cash withdrawal confirmation (`POST /transfers/cash-withdrawals`) creates the cash
  side as a new row (source `cash_withdrawal`) and pairs it. Such a group cannot be unpaired (409):
  rows cannot be deleted, and leaving an "income" row would invent income. Fix via an adjustment.
- 2026-11-18 M4: Refund linking: original must be an expense; refund a non-transfer credit; any of
  the user's accounts (suggestions use the same account and a 60-day window). Linking the same pair
  twice is a no-op; an income-kind category on the refund is cleared.
- 2026-11-18 M4: Merchant normalization (6.12) implemented now for refunds: strips the `@provider`
  part of UPI handles but keeps the name, removes 6+ digit runs, filler words (incl. REFUND/ORDER)
  and repeated tokens, keeps 3 tokens. Number hints (last 4) use digit boundaries ("XX4321" matches).
- 2026-11-18 M3: A failed, cancelled or never-committed import of the same file (same account,
  same hash) is **deleted and replaced** on re-upload (its staging rows cascade); only a completed
  import gives 409 `import.already_imported`. A file rejected while parsing is recorded as a
  `failed` import (hash, size, message only) so the history shows it.
- 2026-11-18 M3: `duplicate_in_file` = an identical row (date, amount, direction, description) that
  also repeats a non-empty, non-placeholder reference number. Identical rows without a reference
  are all kept (occurrence numbers). References of all zeros are treated as "no reference".
- 2026-11-18 M3: CSV references are not written to `transactions.external_id` (banks reuse
  placeholder numbers, and a reversal can share its original's reference, which would hit
  `uq_tx_external_reference`). The reference still feeds the fingerprint and the preview.
- 2026-11-18 M3: Footer handling: rows starting "statement summary", "total", "***" or "end of
  statement" end the data; "opening balance"/"closing balance" rows are skipped. CSV is parsed with
  `strict=True` so an unterminated quote is an error instead of silently swallowing later rows.
- 2026-11-18 M3: Closing balance = balance of the last row in date order (newest-first files are
  detected). A second statement giving a different balance for a date that already has a statement
  snapshot keeps the first and adds warning `import.closing_balance_conflict`.
- 2026-11-18 M3: Accepted upload MIME types: text/csv, application/csv, text/plain,
  application/vnd.ms-excel (Windows labels .csv this way), application/octet-stream, empty.
- 2026-11-18 M3: The handoff's "cp1252 file with ₹" is impossible (₹ is not in cp1252); the fixture
  uses é and an en dash in cp1252, and ₹ is tested in UTF-8 files.
- 2026-11-18 M3: `jobs` and `access_audit` tables created now (handler in M5, rate limits in M11).
- 2026-11-18 M2: Balance reason when the anchor is user-entered: `no_statement` if the account has
  no statement snapshot on or before the date, else `user_entered_anchor`. Reason precedence:
  no_anchor > (user anchor) > reconciliation_mismatch > transactions_after_statement. Verification
  checks every consecutive statement pair up to the requested date.
- 2026-11-18 M2: Excluded transactions (M4) will still count in balances: exclusion hides a row from
  reports, but the money really moved. (Section 6.7 only says "disappears from reports".)
- 2026-11-18 M2: `POST /accounts/{id}/opening-balance` for a date that already has a user-entered
  snapshot replaces it (it is the user's own number, not a ledger fact).
- 2026-11-18 M2: Manual transactions may be income, expense or refund; transfers only come from
  pairing (M4). A category must be active and of matching kind (expense/refund -> expense
  category, income -> income category). `occurred_at` must include a time zone.
- 2026-11-18 M2: `Uncategorized` can be neither archived nor renamed (other code relies on it).
  Category names are unique per user ignoring case (service check; DB keeps the exact-match unique).
- 2026-11-18 M2: Money query parameters (`min_amount`, `max_amount`) use the same strict parser as
  bodies. The transaction DTO does not expose `fingerprint` (internal dedup detail).
- 2026-11-18 M1: Supabase facts checked via search of supabase.com docs (the docs host itself is
  blocked from the cloud session): JWKS at `<project>/auth/v1/.well-known/jwks.json`, issuer
  `<project>/auth/v1`, keys ES256 or RS256, and the JWKS may also list a legacy HS256 secret, which we
  never accept. JWKS cached 10 minutes (`PyJWKClient(lifespan=600)`).
- 2026-11-18 M1: `exp`, `iat`, `nbf` are checked against the injected `Clock` (30 s leeway), not by
  PyJWT against the wall clock, so tests with a frozen clock are deterministic. `nbf` is optional
  (Supabase does not document it as always present); `exp, iat, sub, iss, aud` are required.
- 2026-11-18 M1: Each key is pinned to one algorithm (JWK `alg`), defeating algorithm confusion.
  JWKS outage returns 503 `auth.keys_unavailable`, not 401.
- 2026-11-18 M1: A token without an `email` claim cannot create a user (401
  `auth.email_required`); an email already used by another `sub` gives 409 `auth.email_in_use`.
  Email is stored as first seen (lower-case) and not updated from later tokens.
- 2026-11-18 M1: `categorization_rules` table created in M1 (not M5) because the handoff wants seed
  rules created at provisioning. Rule patterns match whole words of the normalized merchant ("OLA"
  must not match "COCA COLA"); stricter than "substring" in section 10.
- 2026-11-18 M1: Existing `users` rows (dev databases only) get `auth_subject = 'legacy:<id>'` so the
  column can be NOT NULL without requiring an empty table.
- 2026-11-18 M1: The 401 route walk reads the OpenAPI spec (as the handoff says), not FastAPI's route
  objects (FastAPI 0.16x wraps included routers in private classes).
- 2026-11-18 M1: Dev tokens: same email -> same user id (`uuid5`), 24 h lifetime, issuer
  `finance-ai-dev`. The private key lives in `.dev-keys/` (ignored by Git), created on first use.
- 2026-11-18: **Git workflow deviation (Krishay's choice).** The cloud session may only push to
  `claude/hopeful-euler-ro7kla` and must not merge into `main`. All milestones are commits on that
  one branch (commit subjects say which milestone), pushed after each milestone, with ONE pull
  request to `main` at the end for Krishay to review and merge. Commits are authored as Krishay.
- 2026-11-18: Added `tzdata` (runtime): Windows has no system time zone database, and
  `zoneinfo.ZoneInfo("Asia/Kolkata")` fails without it.
- 2026-11-18: Settings read environment variables only; `scripts/dev.py` loads a repo-root `.env`
  into the environment for its subcommands (so `uvicorn` and tests never read `.env` implicitly).
- 2026-11-18: Ruff rules widened for `app/` and `tests/` (bugbear, bandit `S`, pyupgrade, `DTZ`
  naive-datetime ban, `RUF`). `E501` ignored for `migrations/` because merged revisions cannot be
  edited; `UP042` ignored to keep `TransactionType(str, Enum)` behaviour unchanged.
- 2026-11-18: Problem `type` is a URN (`urn:finance-ai:problem:<code>`) and `instance` is
  `urn:finance-ai:request:<request id>`, so errors never echo paths or ids.
- 2026-11-18: Log redaction replaces runs of 6+ digits (account/card/UTR numbers), bearer tokens,
  JWT-shaped strings and secret-named keys. Request ids are limited to `[A-Za-z0-9._-]{1,64}`.
- 2026-11-18: Migration round trip goes further than the handoff's `head -> -1 -> head`: it also
  runs `downgrade base -> upgrade head`, on a `finance_scratch` database (`dev.py
  migration-roundtrip`, also in CI). `dbadmin drop` refuses any database not named `*_scratch`.
- 2026-11-12: Auth provider is Supabase Auth, verified locally with JWKS (Krishay's choice).
- 2026-11-12: Money stays NUMERIC(18,2) + Decimal (ADR-0002); JSON money is a string.

## Blockers
(none)

## Evidence log
(Commands run and their results that prove a milestone works, e.g. test counts, timings, backup dry run.)
- 2026-11-30 after v0.1 tag: on Krishay's laptop `dev.py demo` (and `perf`) crashed because his `.env`
  has AUTH_MODE=dev. Both tools now build settings with an explicit `auth_mode` (`tool_settings`,
  regression test). `AUTH_MODE=dev dev.py check`: all 10 PASS, 578 tests, demo 38/38. The tag
  `v0.1-private-beta` was pushed by Krishay before this fix; the fix only affects developer tools.
- 2026-11-30 M13: `dev.py check` all 10 PASS; 577 tests; coverage 95%; demo 38/38 (journeys 1-12 +
  user B). Invariants by hand: refund 1000-400 = net 600, income 0; transfer 5000 -> all totals 0,
  balances -5000/+5000; ATM 2000 -> cash 2000, spending 0; re-import 12 lines -> 0 added; 00:30 IST
  1 Nov -> November; 0.10+0.20+0.30 = 0.60 exactly; no balance column -> 30000.00 estimated.
- 2026-11-30 M12: `dev.py check` all 10 PASS; 567 tests; coverage 95%; demo 30/30. Detect checked
  by hand on fixtures (clean file -> generic, header line 1; preamble -> header line 7; simple
  spreadsheet -> simple_v1; unknown layout -> none, missing columns listed). Provider pages read
  2026-11-30 (URLs in docs/provider-matrix.md).
- 2026-11-30 M11: `dev.py check` all 10 PASS; 556 tests; coverage 95%; demo 30/30; the
  session-wide log check passes (and fails a deliberate email leak: verified by hand).
  `dev.py perf` (one user, 50,000 transactions, median of 5, this cloud container): transactions
  first page 49 ms, next page 52 ms, search 48 ms, category+year 12 ms; reports summary 18 ms,
  3-year monthly series 41 ms, categories 30 ms; accounts with balances 37 ms; budgets 13 ms;
  forecast 130 ms; insights 551 ms; assistant 43 ms; 5,000-row upload+preview 624 ms; 5,000-row
  commit 591 ms (was: >10 min, and >5,900 rows failed). EXPLAIN ANALYZE of transfer matching on a
  fresh table: nested loops over 25,000 x 2,500 rows (>60 s) before; index lookups after.
- 2026-11-29 M10: `dev.py check` all 10 PASS; 537 tests; coverage 96%; demo 30/30. 66-question
  table (supported, ambiguous, mutation, other people, injection). Numbers equal /reports/summary,
  /reports/categories, /budgets/status, /goals/{id}/projection, /scenarios/purchase,
  /forecasts/cashflow, /transactions, /accounts/{id}/balance. Hand-checked: Nov vs Oct +5300.00
  (Shopping +3000, Food +2000, Uncategorized +300); goal 90000 at 30000/month -> 2027-02-18.
  Read-only proven: a write inside the request fails with "read-only transaction".
- 2026-11-29 M9: `dev.py check` all 10 PASS; 441 tests (~43 s); coverage 97%; demo 30/30.
  Hand-checked: 2-month forecast 23000 (20000..26000), confidence low/medium/high cases, unusual
  threshold 150.00, Netflix late month -> next 2026-11-26, budget at risk 1500.00 projected.
- 2026-11-29 cleanup: `dev.py check` all 10 steps PASS; 415 tests (9 removed with dead code, 1 added);
  coverage 97%; demo 30/30.
- 2026-11-18 M8: `dev.py check` all 10 steps PASS; demo 30/30 (adds journey 8); 423 tests (~50 s);
  coverage 96%. Purchase scenario row counts identical in 7 tables before and after.
- 2026-11-18 M7: `dev.py check` all 10 steps PASS (incl. demo 26/26); 388 tests (~42 s); coverage
  96%. Export -> restore -> export manifests identical (17 transactions, events, refund, transfer,
  budgets). Seed run twice on the dev DB: 105/101 added, then 0/0. Operator backup dry run: backup
  88 KB (pg_dump 17.12), deleted budgets (6 -> 0), restore --yes -> 4 users / 231 transactions /
  179 events / 6 budgets, identical to before.
- 2026-11-18 M6: `dev.py check` all PASS; 371 tests (~35 s); coverage 97%. Feb 2028 fixture: month
  net 4250.00, leap day net -700.50, ISO week 28 Feb-5 Mar net -250.50, year net 6400.00;
  budget boundaries 799.99 ok / 800.00 warning / 1000.00 over; too_early before day 7.
- 2026-11-18 M5: `dev.py check` all PASS; 349 tests (~31 s); coverage 97%. Failing handler -> dead
  after 5 attempts, import still completed, 12 transactions and balance 34125.00 readable; SKIP LOCKED
  test with 3 real sessions; GitHub CI green for PR #7 before merge.
- 2026-11-18 M4: `dev.py check` all PASS; 330 tests (~25 s); coverage 97%. DB rejects raw-SQL
  updates to 7 fact columns; refund boundary 600+400=1000 ok, +0.01 rejected; auto-pair only with
  hint and a single candidate.
- 2026-11-18 M3: `dev.py check` all PASS; 263 tests; coverage 97%. Acceptance: clean import -> 12
  rows, balance 34125.00 verified; re-import -> 0; overlap -> +4, 91418.50 verified, reconciles;
  property test (25 random statements) import twice == import once.
- 2026-11-18 M2: `dev.py check` all PASS; 214 tests; coverage 97%. Isolation harness covers
  accounts (+balance, reconciliation, opening balance), categories, transactions.
- 2026-11-18 M1: `dev.py check` all PASS; 163 tests; coverage 95%. Concurrency test: 4 threads
  first-request the same `sub`, exactly 1 user and 21 categories exist afterwards.
- 2026-11-18 M0: `scripts/dev.py check` all 9 steps PASS on PostgreSQL 17.12 (Docker), Python
  3.12.3, Linux cloud session. 88 tests pass in ~2 s; coverage 92%; mypy --strict clean.
- 2026-11-18 baseline: before any change, the existing 48 tests passed against PostgreSQL 17.
