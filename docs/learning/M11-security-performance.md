# M11: Security hardening, reliability and performance

## 1. What we built
- **Rate limits**: each user may make 120 requests a minute, 10 imports, 5 exports and 30
  assistant questions an hour; before sign-in, 60 requests a minute per network address.
  Over the limit, the API answers `429 Too Many Requests` with a `Retry-After` header.
- **Failed sign-in record**: 5 failed sign-ins from one address within 15 minutes write one row
  in `access_audit`, with a scrambled (keyed hash) form of the address.
- **Log leak check**: every log line written during the whole test run is checked; the run fails
  if a token, key, password or email address appears in one.
- **Speed test** `scripts/dev.py perf`: one user with 50,000 transactions; all reads and a
  5,000-row import commit are timed.
- **Two real bugs fixed**, both found by the speed test (section 3).
- **Threat model**: `docs/threat-model.md` lists what we protect, from whom, how, and which test
  proves it.

## 2. Why it matters
A finance app is a target even with two users: a leaked token, a script hammering the server,
or a log file shared for debugging could expose everything. And an app that takes minutes to
import a year of statements is not usable.

## 3. How it works (read in this order)
1. `services/api/app/core/ratelimit.py`: the token bucket, failed sign-in counter, address hash.
2. `services/api/app/api/limits.py` and `app/api/deps.py`: where limits meet each request.
3. `services/api/tests/conftest.py` (`pytest_sessionfinish`): the log leak check.
4. `services/api/app/tools/perf.py`: the speed test.
5. `services/api/app/services/imports.py` (`commit_import`) and
   `app/services/transfers.py` (`candidate_pairs`): the two fixes.
6. `services/api/migrations/versions/5e1a9c3b7d20_transaction_match_indexes.py`: the new indexes.

**Bug 1, big statements failed to import.** The commit sent all rows in one `INSERT` with 11
values per row. PostgreSQL accepts at most 65,535 values in one statement, so a statement with
more than about 5,900 rows crashed. Now one `INSERT ... SELECT` copies the rows the preview
already stored in the database, so nothing is sent from Python at all.

**Bug 2, importing into a big ledger took over 10 minutes.** After an import, the app looks for
transfers between your own accounts: same amount, within 3 days. PostgreSQL's statistics did not
know the 5,000 rows inserted moments earlier in the same transaction, so it chose a plan that
compared every row with every other row. Now the query starts from the new rows and finds the
other side with an index on (user, amount, date), so it is fast whatever PostgreSQL believes.

| Step (50,000 transactions) | Before | After |
|---|---|---|
| Commit a 5,000-row statement | over 10 minutes (and >5,900 rows crashed) | 0.6 s |
| Transaction list, reports, balances | | 0.01 to 0.06 s |
| Insights (heaviest read) | | 0.55 s |

## 4. Concepts
- **Token bucket**: a bucket holds up to N tokens and refills at a steady rate. Each request takes
  one; an empty bucket means "wait". It allows short bursts but caps the average.
- **HMAC**: a hash mixed with a secret key. Without the key, nobody can work backwards from the
  hash to the address, not even by trying all 4 billion IPv4 addresses.
- **`X-Forwarded-For`**: a header proxies add with the caller's address. Anyone can also send it,
  so we only trust it when told we are behind our own proxy (`TRUST_PROXY_HEADERS`).
- **Query plan / `EXPLAIN ANALYZE`**: PostgreSQL picks *how* to run a query from its statistics.
  `EXPLAIN ANALYZE` shows the plan it picked and how long each step really took.
- **Index**: a sorted copy of some columns so PostgreSQL can jump to matching rows instead of
  reading all of them. Each index speeds up reads and slows down writes a little, so each one has a
  comment saying which query it serves.
- **STRIDE**: a checklist of threat types: Spoofing, Tampering, Repudiation, Information
  disclosure, Denial of service, Elevation of privilege.

Krishay's choices: 5 failures in 15 minutes, address stored only as a hash; proxy header off until
hosting; every import/export attempt counts toward the limit.

## 5. Verify it yourself (PowerShell)
```powershell
.\.venv\Scripts\python.exe scripts\dev.py perf
```
It builds a temporary database with 50,000 synthetic transactions, prints a table of timings
(PASS under 1 s) and deletes the database. Then, with the server running, call
`GET /health` 61 times quickly: the 61st answers 429 with `Retry-After`.

## 6. Check your understanding
1. The general limit is 120 a minute. After using them all, how long until the next request is
   allowed?
2. Why is a plain SHA-256 of an IP address not private enough?
3. Why was the transfer query fast in a quick test but slow right after an import?

**Answers:** 1. 120 per 60 s is one token every 0.5 s, so `Retry-After: 1` (whole seconds,
rounded up). 2. There are only about 4 billion IPv4 addresses; anyone can hash them all and look
the hash up. A secret key (HMAC) prevents that. 3. PostgreSQL plans from statistics; right after
inserting 5,000 rows in the same transaction it still thought the table was tiny and chose a plan
that is only fine for tiny tables.
