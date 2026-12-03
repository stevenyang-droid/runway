# Runway

**Team members** — Steven Yang, Edison Chen, Gabriel Paiz-Chicas  
**Project video** — [Add your public or unlisted video URL]

Runway helps students stretch a fixed budget to the end of a semester, trip or pay period. Enter purchases, reserve upcoming bills, and see how much you can spend today. Each category has its own forecast, so you can spot a food shortfall even when the overall budget still has money.

## Run the app

Use Python 3.9 or later, pip, and a web browser. The app was tested with Python 3.12, Flask 3.1 and SQLite. It uses ordinary Flask commands suitable for a CS50 Codespace. Chart.js is included in the project. No API keys, Node installation or bank connection are needed.

1. Unzip the project. Open a terminal in the directory that contains the extracted `runway` folder.
2. Enter the project and install its dependency.

   ```bash
   cd runway
   python3 -m pip install -r requirements.txt
   ```

3. To try a populated budget, run the optional command below. It prints a new demo username and password. Each run creates an independent fictional account, with dates relative to today.

   ```bash
   python3 -m flask --app app demo
   ```

4. Start the app.

   ```bash
   python3 -m flask --app app run
   ```

5. Open the displayed address, usually `http://127.0.0.1:5000`. In a Codespace, use the forwarded link for port 5000. Log in with the demo credentials, or click **Register** and create a budget with start and end dates and at least one category. Category allocations can leave money unassigned.

The first launch creates `runway.db` beside `app.py`. An existing starter database placed there is extended automatically. Optional settings are `RUNWAY_DATABASE` for an alternate file path and `SECRET_KEY` for a stable, private session-signing key. With the default local settings, restarting the server signs users out. Their budgets remain in SQLite.

## A five-minute walkthrough

1. **Overview.** Look at today's safe-to-spend amount, then hover over a point on the cumulative spending chart. The dotted budget line shows the total available. The category cards show which allocation will run out first and when. Each card names the selected forecasting model.
2. **Activity.** Enter a purchase, edit its amount, then return to Overview. Purchases dated in the future appear as upcoming commitments. The starter's out-of-period entries remain visible in the ledger and are labeled.
3. **Import bank CSV.** Download the fictional example directly from the import screen. Preview it with negative amounts as spending. Assign a category to any unknown merchant, change any guess, and confirm. Reupload the same file to see recognized purchases skipped. No purchases are written during preview.
4. **Planning.** Add a weekly or monthly bill. Use the name as it appears in the bank description, such as `Spotify`. The same category, due date, amount and matching name let Runway recognize a payment. Monthly bills anchored on the 31st use the last day of shorter months and return to the 31st when available. **Stop after today** preserves the existing payment history.
5. **What-if simulator.** Try a $25 purchase in Food with the daily pace change set to zero. The simulated total rises by exactly $25. Next try a 20% reduction by entering `-20`. Compare the simulated balance against the baseline. To change allocations for real, use a suggested transfer under **Rebalance suggestions**.
6. **Accuracy.** Historical replay works immediately with the demo's ledger. The saved-prediction chart has a different timeline. Opening Overview on Monday saves Tuesday's all-spending estimate, and Wednesday is the first day that prediction can be compared with Tuesday's completed ledger. The comparison uses the latest Monday estimate and includes any later corrections to Tuesday's actual spending.

## Reading the numbers

- **Safe to spend today and weekly limit.** Runway reserves upcoming bills and future ledger entries. It divides the flexible money available at the start of today across the remaining days, then subtracts today's flexible purchases from today's and this week's allowances. The weekly limit covers at most seven days and shortens automatically near the end. No allowance falls below zero.
- **Forecast and range.** Each category uses its own history from completed days. Once there is enough data, the app selects the model with the smallest recent daily prediction error. Lower and higher scenarios vary the flexible daily rate while preserving known costs. These are spending scenarios. They carry no statistical confidence level. With no everyday spending on a completed day, only entered purchases and scheduled bills contribute.
- **Recurring bills.** A schedule reserves money through the budget end. Record actual payments in Activity or the import preview. Past unmatched due dates are treated as unconfirmed and excluded from actual spending. To account for an overdue unpaid bill, enter it on its new expected payment date.
- **Rebalancing.** A transfer changes category allocations only. It uses unassigned money first, then money a donor category can spare even in its high-spending scenario. If the whole budget is short, the weekly limits show the spending cuts needed. Transfers alone cannot increase the total budget.

## Accepted bank CSVs

The importer reads UTF-8 files with a header row. Use an ISO date or a US month/day/year date. It accepts common header names such as `Transaction Date`, `Posting Date`, `Description`, `Merchant`, `Payee`, `Amount`, `Debit` and `Withdrawal`. A debit column takes precedence. With one signed amount column, choose whether purchases are positive or negative. An explicit debit, purchase, credit or refund in a type column takes precedence over that sign setting. Credits, zero amounts and out-of-period dates are counted and skipped. Split exports larger than 500 purchases or 2 MB. The sample download uses dates within your active budget.

Two identical purchases on the same day can be legitimate. A bank transaction ID is the strongest duplicate identifier. Without IDs, Runway counts matching occurrences within each file. Partially overlapping statements containing indistinguishable purchases may require manual review. A matching manual expense defaults to Skip in the preview. Blank expense notes make automatic matching harder.

## Verification

From the `runway` folder, run the regression suite on a disposable database.

```bash
python3 -m unittest discover -s tests -v
```

See `DESIGN.md` for the forecast formulas, code map, design tradeoffs and AI usage disclosure.
