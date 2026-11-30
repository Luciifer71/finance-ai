# Release notes: v0.1 private beta (backend)

**Status: release candidate.** Not tagged yet; Krishay tags `v0.1-private-beta` after review
(`docs/handoff/HUMAN_TODO.md`). Backend only; the mobile app is released separately.

## What it does
A private finance backend for two people. Each person signs in to their own completely separate
space. All numbers come from tested code over your real records; nothing is guessed.

| Journey | What you can do |
|---|---|
| 1 Private sign-in | Supabase sign-in (or a local dev key); another user's data is invisible (404) |
| 2 Accounts | Bank, cash, wallet and credit accounts; opening balance |
| 3 Import statements | CSV upload, "which format is this?", preview with row problems explained, commit; re-importing adds nothing |
| 4 Balances | Each balance is **verified** (matches a statement) or **estimated** (with the reason); statement reconciliation |
| 5 Totals and search | Day / week / month / year totals, by category, time series; search and filters |
| 6 Edits | Category, notes, exclusion; transfers between own accounts, cash withdrawals, refunds; every change audited, facts immutable |
| 7 Budgets | Monthly budgets per category or overall; warning / over; month-end projection |
| 8 Goals | Wishlist and savings goals with history, projected date, "what if I buy this now?" |
| 9 Forecast | Next 1-6 months with a range, confidence and assumptions; "insufficient history" when data is thin |
| 10 Insights | Budget at risk, unusual expense, upcoming recurring payment, top categories; each cites transactions |
| 11 Assistant | Plain-English questions answered from your records with citations; read-only, refuses changes |
| 12 Export and backup | Zip of all your data with a checksum manifest; operator backup and restore |

## Quality
- 577 automated tests, 95% coverage (gate 85%), strict type checking, lint.
- `scripts/dev.py demo` checks journeys 1-12 end to end and that user B sees none of it: 38/38.
- A financial invariants suite: refund, transfer, cash withdrawal, duplicate line, India-time day
  boundary, partial data, negative values, exact paise, missing balance, failed categorizer.
- 50,000-transaction speed test: reads under 0.6 s, a 5,000-row import commit in 0.6 s.
- Security: rate limits, failed sign-in auditing, log leak check over every test, threat model.

## Milestones and pull requests
| Milestone | PR |
|---|---|
| M0-M4 foundation, auth, accounts, CSV import, ledger integrity | #7 |
| M5-M9 jobs, reports, budgets, export, goals, forecast, insights | #8 |
| M10 assistant | #9 |
| M11 security, reliability, performance | #10 |
| M12 provider matrix, import diagnostics | #11 |
| M13 release candidate (this) | next |

## Upgrade notes
Run `scripts/dev.py migrate` after pulling. New settings (all optional, defaults shown in
`.env.example`): rate limits, `AUTH_FAILURE_*`, `TRUST_PROXY_HEADERS`.

## Known limitations
See `docs/runbook.md` section 7. In short: CSV files only, one generic bank profile not yet
verified against a real statement, single API instance, no language model, INR only, not hosted yet.

## Documents
`docs/runbook.md`, `docs/threat-model.md`, `docs/provider-matrix.md`,
`packages/contracts/README.md`, and one learning note per milestone in `docs/learning/`.
