# M12: Bank export research and import diagnostics

## 1. What we built
- `docs/provider-matrix.md`: for HDFC, ICICI, Kotak, SBI, Bank of Baroda, Google Pay, Paytm,
  BHIM and PhonePe, how you download your own statement and in which file types. Each line is
  **verified** (quoted from the provider's own help page, with the link and the date read) or
  **unverified**. There is also a short note on the RBI's Account Aggregator system.
- `POST /api/v1/imports/detect`: send a CSV and the API says which import profile fits it, on
  which line the header is, which columns it recognised and which are missing. It reads only the
  first 30 lines and saves nothing.
- Clearer import problems: a bad row now says what it found ("the date '31/02/26'") and what it
  expected, and every row with a problem has a `how_to_fix` hint.

## 2. Why it matters
Importing statements is the only way data gets in. If a file is rejected with "invalid row",
you are stuck. Now the app tells you which format your file looks like, and what to change.

## 3. How it works (read in this order)
1. `docs/provider-matrix.md`: what each provider offers, with sources.
2. `services/api/app/importers/profiles.py`: `matched_columns` finds a profile's columns in a line.
3. `services/api/app/importers/detect.py`: scores every profile on the first 30 lines; also holds
   the `ROW_HELP` advice per error code.
4. `services/api/app/importers/parser.py`: the row and "no header" messages.
5. `services/api/app/api/v1/imports.py`: the detect endpoint and `how_to_fix`.
6. Tests: `tests/test_import_diagnostics.py`.

Detect, step by step: decode the file (UTF-8 or Windows-1252) -> read up to 30 CSV lines -> for
each profile, find the line that matches the most of its column names -> a profile *fits* if all
its required columns are there -> suggest the fitting profile that matched the most columns.

## 4. Concepts
- **Verified vs unverified**: a fact counts as verified only when the provider's own page says it.
  Blogs and search summaries never count. Several bank pages were unreachable from our cloud
  environment, so those stay unverified rather than guessed.
- **`.bank.in`**: Indian banks are moving their websites to `.bank.in` addresses (an RBI
  requirement), for example `hdfc.bank.in`. The old addresses redirect.
- **Account Aggregator (AA)**: an RBI-regulated way to share bank data with consent. AAs cannot
  keep your data or see your passwords. Only regulated institutions can receive the data, so it is
  not an option for this private app.
- **Header row**: the line with column names. Banks often put a few lines about the account above
  it; we look at the first 30 lines.

## 5. Verify it yourself (PowerShell)
Start the server (`scripts\dev.py serve`), get a token (`scripts\dev.py token user.a@example.test`),
open `/docs`, authorize, then use `POST /api/v1/imports/detect` with
`services/api/tests/fixtures/statements/preamble_footer.csv`. The answer suggests
`generic_indian_bank_v1`, with the header on line 7. Then upload `malformed.csv` with
`POST /api/v1/imports` and read `error_message` and `how_to_fix` on the bad rows.

## 6. Check your understanding
1. Your bank file has the columns `Txn Date, Description, Debit, Credit`. Does
   `generic_indian_bank_v1` fit?
2. Why is SBI "unverified" in the provider matrix?
3. Can the app import a Google Pay statement?

**Answers:** 1. Yes. `Txn Date` is an accepted name for the date, `Description` for the narration,
and `Debit`/`Credit` for withdrawal/deposit; those four are the required ones. 2. Its official
site did not answer from our environment, and we never mark anything verified without reading the
official page. 3. Not directly: Google Pay gives a PDF, and the app imports CSV. Import your bank
statement instead; it has the same payments.
