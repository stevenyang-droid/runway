# Runway design

## From a purchase to a forecast

The supplied starter contained Flask account and budget routes, SQLite tables, expense CRUD and one average-daily-spending projection. The extended app keeps that foundation. A purchase still belongs to a category, a category to a budget and a budget to a user. The current budget is the most recently created budget for the signed-in account.

| File | Responsibility |
| --- | --- |
| `app.py` | Validates forms, scopes operations to a user's budget, serves pages, saves imports and applies transfers. Registration uses explicit PBKDF2-SHA256 method. Login verifies the algorithm recorded in the stored hash. |
| `schema.sql` | Preserves the four starter tables. Adds recurring schedules, saved predictions, temporary import previews and imported transaction fingerprints. |
| `forecast.py` | Builds a calendar per category, reconciles bills to payments, fits models and calculates daily projections, limits and suggested transfers in cents. |
| `planning.py` | Reads the ledger once per view. Converts category forecasts into chart series, saves the next day's forecast and calculates comparison metrics. |
| `statements.py` | Reads CSVs, validates bank amounts and dates, detects duplicates and guesses categories. |
| `templates/` and `static/` | Render the four budget views and forms. Chart.js draws locally from the same numbers available in the accessible chart tables. |
| `demo.py` and `tests/test_runway.py` | Generate a fictional relative-date budget and exercise forecast math, imports, account isolation and the normal Flask routes. |

To follow one example, start at `add_expense()` in `app.py`. The route checks the date, amount and category and saves the purchase in `expenses`. Opening Overview calls `budget_data()`, then `projection()`. The latter builds each category's model and sums its daily results. The dashboard template formats cents as dollars. Only the final chart payload uses dollar units.

## Forecast selection and uncertainty

`estimate()` implements three candidates. The weighted moving average uses the last seven observed calendar days, including zero-spend days. The oldest value has weight 1 and the newest has weight 7 for a full window. For a shorter history the weights run from 1 through the number of observations. For example, three days of $0, $0 and $6 give a weighted estimate of $3 per day. The other candidates take an ordinary 14-day mean or average the last four matching weekdays.

`fit()` tests each candidate one day at a time against real, subsequent values. The first seven days can supply training data. Once ten days have finished, there are at least three comparable validation dates. The model with the smallest mean absolute error over the most recent 14 eligible dates wins. A tie favors the weighted average. Earlier in a budget the app uses the weighted average directly. This gives regular weekend purchases a chance to favor a weekday model, while keeping the model choices small enough to inspect by hand.

The best- and worst-case daily rates use the selected rate minus or plus a spread. The spread is the larger of recent mean absolute error and 20% of the rate. Before validation is possible, the fallback error is the average absolute deviation from the weighted estimate. Flexible spending is floored at zero. Known purchases and bills stay in every scenario. This choice gives a visible range with limited data, at the cost of having no probability attached to the endpoints. On a completed budget all three totals converge to the logged amount.

The simulator reuses `projection()` with a category, percent change and one-time purchase. It scales the flexible rate for each remaining day and applies the purchase once. It leaves the input rows intact. Other categories' forecasts follow their original pace.

## Recurring bills and a double-counting challenge

A naive implementation adds future subscriptions to the forecast after averaging the entire expense ledger. A weekly $5 pass would then appear twice, once through its historical contribution to the daily rate and once as a scheduled cost.

`daily_ledger()` addresses this by matching a due occurrence to one expense in the same category with the same date and exact amount, and with the schedule name in the expense note. It consumes that match once. A posted bill remains in actual spending and leaves the flexible training series. An unpaid occurrence today or later enters the forecast once. A future-dated ledger expense also reserves money. The regression suite checks that posting an exactly matched charge leaves projected final spending and the safe-to-spend allowance unchanged. It also covers two equal bills with only one posted payment.

One boundary bug turned up during implementation. A starter database can contain a purchase outside its budget dates. The first version filtered the chart by date but could still count such a purchase toward today's allowance before the budget started. Filtering in `daily_ledger()` fixed both calculations at their shared input. The test `test_out_of_period_legacy_entry_never_enters_forecast` compares the complete plan with and without that purchase.

A fuzzy match across dates could catch some late bank postings. It could also consume an unrelated purchase. Exact matching makes the assumption inspectable. The person entering a late or differently named bill can reconcile its date and note in Activity. Monthly recurrence is generated from the original anchor so a February payment cannot shift every subsequent payment.

## Allowances and rebalancing

`limits()` starts with the balance after actual spending and future commitments, adds back today's flexible purchases to obtain the start-of-day pool, divides by days remaining, then subtracts today's flexible purchases. For example, $75 available at the start of a ten-day stretch gives $7.50 for today and $52.50 for the next seven days. After a $5 purchase today, the two amounts become $2.50 and $47.50. This prevents a purchase from receiving a fresh share of today's allowance on each refresh.

`rebalances()` prioritizes the largest projected shortfall, using unallocated funds first. Category donors preserve their high-case requirement and at least one cent of allocation. The algorithm reduces a donor's proposed balance after every suggestion so several recipients cannot claim the same money. Applying a suggestion acquires a database write lock, recalculates the current suggestions and checks the requested source, target and amount. A stale repeat is rejected. Keeping this as an explicit action lets the user decide which allocations actually change.

## CSV review before posting

Each upload creates a short-lived preview scoped to one budget. The signed-in user reviews each guessed category or skips the purchase. Exact past merchant choices take precedence over category-name and merchant keyword rules. Unknown merchants require a choice. Preview data stays server-side so a browser only submits category choices and the preview token.

Confirmation inserts reviewed rows and their unique fingerprints in one SQLite transaction. A retry never posts a consumed preview twice. Keeping a bank ID when available improves matching across exports. Otherwise the fingerprint uses the date, normalized merchant, amount and occurrence number. The occurrence number keeps two equal purchases within one file distinct. Without bank IDs, two partly overlapping exports can contain purchases the data cannot distinguish. Manual entries with matching date, merchant and amount are surfaced during review.

## Measuring accuracy

Saved estimates and reconstructed tests serve different purposes. `record_tomorrow()` stores the next day's all-spending estimate when Overview is opened. Its key is the budget and target date. Another visit the same day may update that estimate. The next calendar day writes a different key. Only completed target dates appear in `accuracy()`, which compares each frozen estimate against the actual ledger and reports mean absolute error in dollars.

A new account has no saved prediction history. The historical replay lets users evaluate up to 14 completed days by selecting and fitting a model with only earlier values available for each date. It compares discretionary spending with discretionary spending, using the current ledger and bill-matching rules. Editing old purchases can therefore change a replay. The interface labels both methods explicitly.

## Looking back

The current implementation assumes an empty calendar day means zero spending. An incomplete bank import can therefore produce an optimistic forecast. A future iteration could let users confirm the dates covered by their statements. Recurrence matching would also benefit from a way to explicitly link a late bank posting to its scheduled bill.

**Team reflection to complete.** Describe one decision you would personally change after trying the finished app and one improvement you would prioritize. Add a challenge your group personally diagnosed if it differs from the implementation case above.

| --- | --- |
| Add a weighted forecast, automatic model choice and a forecast range. | Implemented three model candidates with rolling validation and daily low/high scenarios, and wrote tests using repeatable weekday patterns. |
| Import bank statements and guess categories. | Implemented parsing, merchant matching, a preview and transactional deduplication. Added tests for credits, quoted fields and repeated uploads. | (Starter derived from Claude, but was altered)
| Fix registration using an explicit password-hash method. | Applied the team's proposed PBKDF2-SHA256 call and verified registration, stored hash format and login. |

**Team review to complete.** For each example, record what you personally tested, kept, modified or rejected and why. Add any other AI tools your group used in the starter or later revisions. Fill in the team names and video link i256n the README before submission.

Claude suggested used the proposed PBKDF2-SHA256 to work around MacOS Python lacking scrypt