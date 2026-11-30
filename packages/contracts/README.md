# API contract (v0.1)

`openapi.json` in this folder is the API contract between the backend (`services/api`) and the
mobile app (`apps/mobile`). It is generated from the code and checked in CI: if the code and this
file disagree, the "openapi drift" check fails. Regenerate it with:

```powershell
.\.venv\Scripts\python.exe scripts\dev.py export-openapi
```

Browse it interactively at <http://127.0.0.1:8000/docs> while `scripts/dev.py serve` is running
(development only; production does not serve the docs). Client code can be generated from it with
any OpenAPI 3.1 generator, for example `npx openapi-typescript packages/contracts/openapi.json -o
apps/mobile/src/api/schema.ts`.

## Rules every client must follow

**Authentication.** Every `/api/v1` route needs `Authorization: Bearer <Supabase access token>`.
Without a valid token the answer is always the same `401` (never a hint why). The first request with
a new token creates the user and their default categories. In development, get a token with
`scripts/dev.py token you@example.test` (`AUTH_MODE=dev`).

**Privacy.** A user only ever sees their own data. Another user's id answers `404`, exactly like an
id that does not exist.

**Money is a string**, always with two decimals: `"1250.50"`, never a number. Requests also accept
`"1,23,456.70"` and `"₹ 1,200"`; floats (`1250.5`) are rejected with `422`. Amounts are positive;
`direction` (`debit`/`credit`) says which way the money moved.

**Dates** are `YYYY-MM-DD` calendar dates (India time decides what "today" is). Timestamps are UTC
with a `Z`: `"2026-11-18T06:30:00Z"`. Months are `"2026-11"`.

**Balances are labelled.** Every balance has `status`: `verified` (matches a bank statement
exactly) or `estimated` (with a `reason`). Show estimated balances as estimates. Never show an
account as "connected" or a balance as "live": data only comes from statement files.

**Errors** are RFC 9457 `application/problem+json`:
```json
{"type": "urn:finance-ai:problem:import.no_header", "title": "...", "status": 422,
 "detail": "...", "instance": "urn:finance-ai:request:<id>", "code": "import.no_header"}
```
Branch on `code` (stable), show `detail` to the user. Validation errors (`422`) add `errors` with the
field path. Send `X-Request-ID` if you have one; every response echoes it, which helps debugging.

**Pagination.** `GET /api/v1/transactions` returns `items` and `next_cursor`. Pass
`cursor=<next_cursor>` for the next page; `null` means the end. Cursors are opaque.

**Rate limits.** Per user: 120 requests/minute, 10 imports, 5 exports, 30 assistant questions and 30
format detections per hour; 60 requests/minute per network address before sign-in. Over the limit:
`429` with a `Retry-After` header (seconds). Wait, then retry once.

**Limits.** JSON bodies up to 1 MB; statement uploads up to 5 MB and 20,000 rows, `.csv` only.

## Routes by user journey

| Journey | Routes |
|---|---|
| 1 Sign in | `GET /api/v1/me` |
| 2 Accounts | `GET/POST /accounts`, `GET/PATCH /accounts/{id}`, `POST /accounts/{id}/opening-balance` |
| 3 Import a statement | `GET /import-profiles`, `POST /imports/detect`, `POST /imports` (upload + preview), `POST /imports/{id}/commit`, `POST /imports/{id}/cancel`, `GET /imports`, `GET /imports/{id}`, `GET /jobs/{id}` |
| 4 Balances | `GET /accounts/{id}/balance?as_of=`, `GET /accounts/{id}/reconciliation` |
| 5 Totals, search | `GET /reports/summary`, `/reports/timeseries`, `/reports/categories`; `GET /transactions?q=&from=&to=&category_id=...` |
| 6 Edit, transfers, refunds | `GET/PATCH /transactions/{id}`, `GET /transactions/{id}/events`, `POST /transactions` (manual), `GET /transfers/suggestions`, `POST /transfers`, `POST /transfers/cash-withdrawals`, `DELETE /transfers/{group_id}`, `GET /refunds/suggestions`, `POST /refunds`, `GET/POST /categories`, `PATCH /categories/{id}` |
| 7 Budgets | `GET/POST /budgets`, `GET/PATCH/DELETE /budgets/{id}`, `GET /budgets/status?month=` |
| 8 Goals, "can I buy this?" | `GET/POST /goals`, `GET/PATCH /goals/{id}`, `POST /goals/{id}/events`, `GET /goals/{id}/projection`, `POST /scenarios/purchase` |
| 9 Forecast | `GET /forecasts/cashflow?months=1..6` |
| 10 Insights | `GET /insights` |
| 11 Assistant | `POST /assistant/ask` |
| 12 Export | `GET /export` (zip) |
| Health (no sign-in) | `GET /health`, `GET /health/ready` |

All paths above are under `/api/v1` except health.

## Import flow in the app
1. Optional: `POST /imports/detect` with the file to suggest a `profile_id` and show matched columns.
2. `POST /imports` (multipart: `file`, `account_id`, `profile_id`) returns a preview: counts, rows,
   each problem row with `error_message` and `how_to_fix`. Nothing is saved to the ledger yet.
3. `POST /imports/{id}/commit` adds the valid rows. Committing twice changes nothing.
4. Categorization runs in the background: poll `GET /jobs/{categorize_job_id}` until `succeeded`.

