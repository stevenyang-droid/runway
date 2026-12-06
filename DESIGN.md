# Runway design

Runway helps someone answer two questions about their budget. How much can I spend today, and where will I end up if I keep spending at this pace? We built on a Flask and SQLite starter app that already supported accounts, budgets, categories, and expenses. The starter projected spending using a single daily average. We kept its account and budget structure and expanded how the app handles spending patterns, upcoming bills, and changes a user might want to try.

## Overview. How a purchase reaches the dashboard

Let's suppose a user buys lunch and enters it under Food. In `app.py`, `add_expense()` checks the date and amount and makes sure Food belongs to the user's current budget. The current budget is the most recently created one for that account. Once those checks pass, the route saves the purchase in the `expenses` table.

When the user opens Overview, `dashboard()` in `app.py` calls `budget_data()` in `planning.py` to load the categories, expenses, and recurring bills for that budget. The route passes those records to `projection()` in `forecast.py`, which forecasts each category separately and adds the daily results together. This lets Food and Rent follow different spending patterns while still contributing to one budget forecast. We calculate forecasts in cents and convert to dollars for display. The Chart.js graphs and the tables below them use the same numbers, so users can read the values either way.

We split the rest of the work by what it does. `schema.sql` defines the original four tables and the additional tables for recurring bills, saved predictions, import previews, and duplicate detection. `statements.py` handles bank CSVs. The routes in `app.py` connect those pieces to the forms and pages in `templates/` and `static/`. We also updated registration to use `generate_password_hash(password, method="pbkdf2:sha256")`. At login, the app checks the submitted password using the method recorded in the stored hash.

## Key design decisions

*Choose a forecasting model for each category.*

The starter used one daily average. That works for fairly steady spending, but a student who buys groceries every Saturday has a pattern that a daily average can miss. Runway compares three models using past prediction errors. The tradeoff is that a new budget needs ten completed days before the app has enough history to choose among them, so it starts with the weighted average.

*Match recurring bills using exact details.*

Allowing a payment to match a bill a few days before or after its due date could catch late bank postings. It could also match an unrelated purchase for the same amount. We use the category, exact date, exact amount, and schedule name in the note. That makes it easier to explain why a payment matched, although a late posting can require a manual correction.

*Distinguish identical purchases during CSV import.*

Using only the date, merchant, and amount would treat two $5 coffees bought at the same café on the same day as one purchase. When the bank supplies no transaction ID, we include an occurrence number in the fingerprint so both rows can be imported. The limitation is that partially overlapping exports can still be ambiguous if each contains only one of those purchases.

## How we choose a forecast

Our starting model is a weighted moving average. It looks at the last seven calendar days in a category and gives more recent days more influence. With a full week of history, the oldest day gets a weight of 1 and the newest gets a weight of 7. With only three days, the weights are 1, 2, and 3. A day with no recorded spending counts as $0.

For example, suppose someone spent $0, $0, and $6 over the last three days. The estimate is `(0 * 1 + 0 * 2 + 6 * 3) / (1 + 2 + 3)`, or **$3 per day**. An ordinary average would give $2. The weighted estimate is higher because the $6 purchase happened on the most recent day.

A recent average works for some habits, but consider someone who buys groceries every Saturday. Their last few days of spending may tell us less about next Saturday than their previous Saturdays do. That is why `estimate()` supports two other options. One takes an ordinary average over the last 14 days. The other averages the last four occurrences of the weekday being predicted.

To choose among them, `fit()` goes back through completed days and asks what each model would have predicted using only the information available before that day. It then measures how many cents each prediction missed by, whether it was too high or too low. The model with the smallest average miss, called mean absolute error, wins. The app allows seven days for initial history and needs at least three later days to compare predictions. Once ten days are complete, it can choose a model using up to the latest 14 eligible comparison days. Until then, it uses the weighted average. The weighted average also wins a tie if it is among the best-scoring models.

A single daily average is simpler to calculate and explain. Comparing three models takes more history, but it lets a category with a regular Saturday expense use a different forecast from a category with recent changes in spending.

## What the forecast range and simulator mean

The dashboard shows a lower and upper spending estimate alongside the main forecast. To set the distance on either side, we use whichever is larger: the model's recent average miss or 20% of its predicted daily rate. When there is too little history to score the model, we use the average distance between the observed values and the weighted estimate as the fallback error.

Only flexible spending changes across the three scenarios, and its daily rate can only go as low as zero. Purchases already recorded and bills already scheduled count in every scenario. The endpoints show how the budget would look at a lower or higher spending pace. We do not assign a probability to either outcome. Once the budget period is over, all three totals equal the recorded spending.

The what-if simulator calls the same `projection()` function as the dashboard. A user can try something like “What if I spend 20% less on Food for the rest of the budget and make one extra $30 purchase?” The simulator adjusts Food's flexible rate for each remaining day and adds the $30 once. Other categories keep their original pace, and trying the scenario leaves the saved budget intact.

## How we avoid counting a bill twice

One challenge was deciding what to do when a scheduled bill also appears in the expense history. For example, if a weekly $5 pass contributes to the daily spending average and we also add the next $5 payment as a scheduled bill, the forecast effectively budgets for the pass twice.

`daily_ledger()` handles this by trying to match each scheduled payment to a recorded expense. The category, date, and amount must match, and the expense note must contain the schedule name. Each expense can satisfy one scheduled payment. A matched payment still counts toward actual spending, but the app removes it from the data used to estimate flexible spending. A bill due today or later that has not been paid yet is included as an upcoming cost. The app also sets money aside for expenses entered with a future date.

We tested this by comparing a budget immediately before and after posting a matching bill. Both the projected final total and today's safe-to-spend amount should stay the same because the forecast had already accounted for the payment. We also tested a case with two identical bills and one posted expense. One bill should still be outstanding.

Matching within a window of dates could recognize a bill posted a day late. It could also mistake an unrelated purchase with the same name and amount for a payment. The exact date rule makes it easier to see why a bill matched, with the tradeoff that late charges may need review in Activity. For monthly bills, we calculate each occurrence from the original scheduled date so a shorter month like February does not permanently shift the schedule.

## A challenge we overcame

A separate bug involved older databases that contained a purchase outside the budget period. The chart filtered out the purchase, but it could still affect the allowance shown before the budget began. We figured that the problem had to do with not recognizing the date within the budgeted period. We got a suggestion from OpenAI/Chatgpt after troubleshooting ourselves for a bit. We then moved the date check into `daily_ledger()`, where both calculations get their data. The test `test_out_of_period_legacy_entry_never_enters_forecast` checks that the full plan comes out the same with or without that purchase.

## How much is safe to spend?

`limits()` works out how much money is available after recorded spending and future commitments. To calculate today's allowance, it adds back any flexible spending from today, divides that start-of-day amount across the remaining days, and then subtracts what the user has already spent today.

For example, if there is $75 available at the start of a ten-day stretch, the user has $7.50 for today and $52.50 for the next seven days, including today. If they spend $5 on lunch, those figures drop to $2.50 and $47.50. Adding the $5 back before dividing matters because it lets us recover the original daily allowance and show exactly how much of it lunch used up.

If a category is projected to go over budget, `rebalances()` looks at the largest projected shortfall first. It starts with money the user has not assigned to any category. If more is needed, it looks for a category that can cover its own higher spending estimate and still contribute. A contributing category keeps at least one cent of its allocation. After each suggestion, the app reduces the amount that source can offer, which prevents it from promising the same dollars to two categories.

The user decides whether to apply a transfer. When they do, the app takes a database write lock, recalculates the suggestions, and checks the source, destination, and amount again. If another change has made the suggestion stale, the transfer is rejected.

## How CSV imports work

Uploading a bank statement opens a review page before anything is added to the budget. For each purchase, the app first checks whether the user has categorized that exact merchant before. If it has no previous choice to use, it tries category names and merchant keywords. The user can accept a guess, change it, or skip the row. An unknown merchant needs a category before it can be imported.

Importing immediately with the suggested categories would save a step. The preview adds a confirmation step so users can correct a bad guess before it affects their category balances and forecasts.

The preview is temporary, belongs to one budget, and stays on the server. When the user confirms, the browser sends back the preview token and the user's category choices. SQLite saves the selected transactions and their duplicate-checking identifiers together. This prevents a second click or a retried request from importing the same preview twice.

`read_statement()` in `statements.py` uses the bank's transaction ID to compute a SHA-256 fingerprint when an ID is available. Otherwise, it hashes the date, normalized merchant name, amount, and occurrence number. The occurrence number lets two identical purchases in one file have distinct fingerprints. On confirmation, `confirm_import()` stores the fingerprint with the budget and expense IDs in `imported_rows`. Partially overlapping files are harder to reconcile when the bank provides no IDs. The review page also flags purchases that resemble an expense the user entered manually.

## How users can check accuracy

Runway shows accuracy in two ways. The first uses predictions the app actually saved. When someone opens Overview, `record_tomorrow()` saves the next day's total spending estimate. Opening Overview again that day can update it. Once the target day is over, `accuracy()` compares the saved estimate with what the user recorded and reports the average miss in dollars. This answers, “How close were the predictions I actually saw?”

A new account may have imported spending history without having any saved forecasts. For that case, the app can replay up to 14 completed days. For each day, it selects and fits a model using only earlier spending, then compares the prediction with that day's actual flexible spending. This answers a different question: “How would the model have done on the history I have now?” Editing an old expense can change the replay because the app rebuilds it from the current ledger.

## Testing

`demo.py` creates a fictional budget with dates relative to the day it runs. In `tests/test_runway.py`, we check the forecast math, repeated weekday patterns, CSV imports, registration and login, and the routes users follow in Flask. We also check that one account cannot access another account's budget. Some of the most useful tests follow an everyday action all the way through, such as importing the same statement twice or posting a bill that was already in the forecast.

## Looking back

If we started over, we would track which dates a bank statement covers from the beginning. Right now, a day without an expense counts as zero spending. That makes sense if the user recorded everything, but a missing week in a bank statement can make the forecast look too optimistic. We would prioritize letting users confirm which dates their statements cover so the app can distinguish a genuine $0 day from a gap in the records. We would also give users a way to link a late bank charge directly to its scheduled bill. That would solve the late-payment problem without forcing someone to change the date on an otherwise accurate expense.

## AI Disclosure

We used ChatGPT/Codex and Claude during development. ChatGPT/Codex generated substantial parts of the forecasting and CSV import code, planning routes, charts, responsive templates, demo, and tests. We also used ChatGPT to draft and revise our documentation and to walk us through the code.

*Forecasting.*

We wanted a weighted moving average and a way to choose the best forecast for each spending category, and wanted help deciding how to compare the models.
We asked ChatGPT to walk us through the steps. It wrote code that compares three models by checking how far their predictions missed actual spending on past days. We kept this approach because spending patterns can vary by category. For example, someone may only buy groceries on Saturday and coffee every few days or so.

*CSV importing.*

We asked ChatGPT for assistance on importing bank statements. It provided us an importer that suggests categories, shows a preview, and checks transaction fingerprints for possible duplicates. We kept the preview because a merchant name alone can be ambiguous. A user can correct a guess before the purchase affects their budget.

*Registration.*

The original registration route used `generate_password_hash(password)`, which let Werkzeug choose the hashing method. We suggested `generate_password_hash(password, method="pbkdf2:sha256")` and asked ChatGPT/Codex to apply it. We kept the change so the route explicitly selects PBKDF2-SHA256 when creating an account. We checked the change by registering a new account and logging in with the same password.
