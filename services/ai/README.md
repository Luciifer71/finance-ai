# AI engine

The "AI" features live in the API package and are deterministic, tested code:

- Categorization rules (built, M5): `services/api/app/services/categorization.py`
- Forecasts and insights (built, M9): `services/api/app/domain/forecast.py`, `insights.py`
- Read-only assistant (built, M10): `services/api/app/domain/assistant.py` (reads the question)
  and `services/api/app/services/assistant.py` (answers it)

AI is never the source of truth for money. Every number comes from the ledger through tested
Python/SQL code; the assistant only chooses which report to run and fills in a template. An
optional language model (stretch goal S3) may only map a question to an allowed intent or rephrase
an answer that already exists.
