# M13: Release candidate

## 1. What we built
The finishing layer that makes the backend something you can run, trust and hand over:
- `docs/runbook.md`: set up from zero on Windows, migrations, backup/restore, rotating sign-in keys,
  what to do when something breaks, known limitations.
- `docs/release-notes-v0.1.md` and an updated README.
- `packages/contracts/README.md`: the rules and routes the mobile app must follow.
- `scripts/dev.py demo` now walks all 12 user journeys (38 checks), plus user B seeing nothing.
- `tests/test_financial_invariants.py`: ten money rules, one clearly named test each.

## 2. Why it matters
A beta is only useful if it can be set up again, recovered after a mistake, and shown to be right.
The demo and the invariants suite are the evidence; the runbook is the instructions.

## 3. How it works (read in this order)
1. `docs/release-notes-v0.1.md`: the whole backend on one page.
2. `services/api/tests/test_financial_invariants.py`: each rule with its hand-calculated value.
3. `services/api/app/tools/demo.py`: the journeys, as real HTTP calls.
4. `docs/runbook.md` and `packages/contracts/README.md`.

## 4. Concepts
- **Invariant**: a rule that must always hold, whatever the data. Example: a transfer between your
  own accounts never changes your spending or income.
- **Fixed clock in the demo**: the demo runs as if today were 18 Nov 2026, so "this month" and the
  forecast give the same answers every time.
- **Day boundary**: "today" is decided in India time. At 00:30 on 1 Nov in India it is still 31 Oct
  in UTC; the app says November.
- **Floats vs Decimal**: `0.1 + 0.2 + 0.3` is `0.6000000000000001` as a float, exactly `0.60` as a
  Decimal. Money is never a float here.
- **Release candidate**: everything is ready, but the version is only tagged after a human review.

## 5. Verify it yourself (PowerShell)
```powershell
.\.venv\Scripts\python.exe scripts\dev.py demo
```
Expect a table ending in `38/38 checks passed`. Then:
```powershell
cd services\api
..\..\.venv\Scripts\python.exe -m pytest tests\test_financial_invariants.py -v
```
Ten tests, each named after the rule it checks. They need `TEST_DATABASE_URL` set (`.env` has it).

## 6. Check your understanding
1. You move ₹5,000 from your bank to your wallet. What happens to this month's spending?
2. Why does the demo use a fixed "today"?
3. A statement has no closing-balance column. Is the balance verified?

**Answers:** 1. Nothing: once paired as a transfer, it is neither spending nor income; the bank goes
down ₹5,000 and the wallet up ₹5,000. 2. So its hand-calculated answers (budgets at risk, forecast
history) never change with the real date. 3. No: without a statement balance to compare against,
it is an estimate (reason `no_anchor`).
