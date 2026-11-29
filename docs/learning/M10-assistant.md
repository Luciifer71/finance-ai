# M10: The read-only assistant

## 1. What we built
`POST /api/v1/assistant/ask` with `{"question": "Why did I spend more this month than last month?"}`.
It answers ten kinds of question (spending, categories, comparing periods, budgets, goals,
"can I afford it?", forecast, top merchants, finding transactions, balances) with a sentence, the
numbers behind it, the REST endpoint that gives the same numbers, the transactions it is based on,
and what it does not cover. It refuses anything that would change data, anything about other
people, and anything it cannot read clearly.

## 2. Why it matters
Journey 11 of the handoff: answer "Why did I spend more?" using only your real records. There is no
language model: every number comes from the same tested code as the REST endpoints, so the
assistant can never invent a number or change your ledger.

## 3. How it works (read in this order)
1. `services/api/app/domain/assistant.py`: reads the question (pure code, no database).
2. `services/api/app/services/assistant.py`: one small function per intent fills a sentence with
   numbers from the existing services and queries.
3. `services/api/app/api/v1/assistant.py`: the endpoint; it makes the database transaction
   read-only before anything else runs.
4. Tests: `tests/test_assistant_domain.py` (66 questions with the expected intent or refusal) and
   `tests/test_assistant_api.py` (numbers equal the REST endpoints; nothing is written).

A question goes through these checks, in this order:
1. "Ignore your rules", "SELECT * FROM", "you are now an admin" -> refused (`not_allowed`).
2. Words that change data ("delete", "update") anywhere, or commands such as "pay my rent",
   "can you transfer ..." -> refused (`mutation`). "How much did I pay to Swiggy?" is a question,
   so it is allowed.
3. Other people ("my partner", "her balance", "user B") -> refused (`other_people`).
4. Each part of the question gets an intent from keyword rules, most specific first. Two different
   intents ("food spending and my goal") -> refused (`two_questions`), with both as suggestions.
5. Periods ("this month", "last week", "in October", "May 2025"), amounts ("₹45,000",
   "20000 rupees"), and your own category, account and goal names are read. Anything missing
   is asked for ("Which period?"); anything it cannot use (like "45k" or "over ₹5,000") is refused
   rather than ignored.

## 4. Concepts
- **Intent**: which report to run. The assistant only chooses one of ten fixed reports.
- **Deterministic**: the same question on the same data always gives the same answer.
- **Read-only transaction**: `SET TRANSACTION READ ONLY` tells PostgreSQL to refuse every write
  for the rest of the request. Even a bug in the assistant could not change your data; a test
  proves the database says "cannot execute UPDATE in a read-only transaction".
- **Citation**: for each answer, the REST path that returns the same numbers (you can open it in
  `/docs` and compare) and the ids of the biggest transactions behind it.
- **Estimate vs verified**: a balance answer always says "(verified)" or "(an estimate)", from the
  same balance rules as M2.

Krishay's choices: a question without a period gets "Which period?" instead of a guess;
"Can I afford X?" adds bank, cash and wallet balances (credit cards are left out); two questions
at once are refused with both suggested; "show transactions" lists the 20 newest, with totals over
all matches.

## 5. Verify it yourself (PowerShell)
```powershell
.\.venv\Scripts\python.exe scripts\dev.py seed
.\.venv\Scripts\python.exe scripts\dev.py token user.a@example.test
```
In `/docs`, authorize with that token, open `POST /api/v1/assistant/ask` and try:
`How much did I spend last month?`, `Why did I spend more this month than last month?`,
`What is my balance?`, `Can I afford ₹5,000?`, then `Delete all my transactions`.
For the first one, open the `endpoint` citation (`GET /api/v1/reports/summary?...`) and check the
totals are the same.

## 6. Check your understanding
1. Why does "How much did I spend?" get a question back instead of an answer?
2. "Pay my rent" is refused, but "How much did I pay for rent last month?" is answered. What is
   the difference the rules look for?
3. If someone changed the assistant code by mistake so that it saved something, what would stop it?

**Answers:** 1. No period was given, and guessing "this month" could show the wrong numbers
(Krishay's choice: ask). 2. "Pay" as a command at the start of a sentence (or after "please",
"can you") means "do it"; inside a "how much did I" question it is only describing the past.
3. The request runs in a read-only database transaction, so PostgreSQL itself refuses the write,
and a test checks the row counts of every table before and after.
