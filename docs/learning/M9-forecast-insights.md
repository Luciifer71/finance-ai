# M9: Cash-flow forecast and insights

## 1. What we built
`GET /api/v1/forecasts/cashflow` estimates the next 1 to 6 months: income, spending and what is
left, plus a "likely between X and Y" range, a confidence level and the assumptions in plain words.
`GET /api/v1/insights` gives short explanations: a budget that may be exceeded, an unusually large
purchase, a regular payment coming up soon, and where the money went this month. Each insight
names the transactions it is based on.

## 2. Why it matters
Journeys 9 and 10: "a transparent cash-flow forecast with assumptions and confidence" and
"explainable insights". Every number can be checked by hand; nothing is a black box.

## 3. How it works (read in this order)
1. `services/api/app/domain/forecast.py`: median, MAD, baselines, range, confidence, seasonality.
2. `services/api/app/domain/insights.py`: the three pure rules (unusual, recurring, top categories).
3. `services/api/app/services/forecast.py`: picks the complete months and feeds the maths.
4. `services/api/app/services/insights.py`: applies the rules to your data, cites transactions.
5. `services/api/app/api/v1/insights.py`: the two endpoints.
6. Tests: `tests/test_forecast_domain.py`, `tests/test_insights_domain.py`,
   `tests/test_forecast_insights_api.py`.

A forecast request: find your complete months (whole calendar months before this one that your data
fully covers) -> fewer than 2, or under 60 days of data: answer "insufficient history" and say what
is missing -> otherwise take the median income and median spending per category of the last 3 ->
next month's net = income - spending -> range = net -/+ 1.5 x MAD of up to 12 months' net cash flow.

## 4. Concepts
- **Median**: the middle value. One unusual month (a bonus, a holiday) barely moves it.
- **MAD (median absolute deviation)**: how far your months usually are from the median; a measure
  of how much they jump around. Used for the range and for "unusually large".
- **Confidence**: low with 2 complete months, medium with 3-5, high with 6+ steady months.
- **Seasonality**: with a full year of data, December can be forecast higher if last December was;
  the factor is capped between 0.5x and 2x so one odd month cannot explode the forecast.
- **Recurring payment**: same merchant 3+ times, similar amounts (within 10%), roughly monthly
  (every 26-35 days); next expected = last payment + the typical gap.
- **Explainability**: each insight has a sentence with its numbers and up to 10 transaction ids.

## 5. Verify it yourself (PowerShell)
```powershell
.\.venv\Scripts\python.exe scripts\dev.py seed
.\.venv\Scripts\python.exe scripts\dev.py token user.a@example.test
```
In `/docs`, authorize with that token, then run `GET /api/v1/forecasts/cashflow` and
`GET /api/v1/insights`. The seed has about three complete months, so the forecast says
`"confidence": "medium"`.

## 6. Check your understanding
1. September net 25,000 and October net 21,000. What is the MAD, and the range around 23,000?
2. You have 4 earlier Food purchases of ₹100 and spend ₹5,000. Is it flagged? Why?
3. Netflix was paid on 26 Oct and usually every 31 days. When is the next one expected?

**Answers:** 1. Median 23,000, deviations 2,000 and 2,000, so MAD 2,000; range 23,000 -/+ 1.5 x
2,000 = 20,000 to 26,000. 2. No: the rule needs at least 5 earlier purchases to know what "usual"
is. 3. 26 Oct + 31 days = 26 Nov.
