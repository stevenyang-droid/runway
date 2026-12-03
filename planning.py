"""Connect the budget ledger to the forecast, generated with OpenAI Codex (ChatGPT)."""
from collections import defaultdict
from itertools import accumulate

from forecast import DAY, cents, projection


def budget_data(db, budget):
    """Scope all three queries to the selected budget before running any model."""
    key = (budget["id"],)
    categories = db.execute("SELECT * FROM categories WHERE budget_id = ? ORDER BY id", key).fetchall()
    expenses = db.execute("""
        SELECT e.*, c.name AS category FROM expenses e JOIN categories c ON c.id = e.category_id
        WHERE c.budget_id = ? ORDER BY e.date DESC, e.id DESC
    """, key).fetchall()
    rules = db.execute("""
        SELECT r.*, c.name AS category FROM recurring r JOIN categories c ON c.id = r.category_id
        WHERE c.budget_id = ? ORDER BY r.id
    """, key).fetchall()
    return categories, expenses, rules


def spending_chart(plan, today):
    """Keep daily precision in the math and downsample only the plotted points."""
    days, rows = plan["days"], plan["rows"]
    daily = [sum(c["daily_expected"][i] for c in rows) for i in range(len(days))]
    running = list(accumulate(daily))
    actual = list(accumulate(sum(c["daily_actual"][i] or 0 for c in rows) for i in range(len(days))))
    stride = max(1, (len(days) + 179) // 180)
    idx = set(range(0, len(days), stride)) | {len(days) - 1}
    idx.add(max(0, min(len(days) - 1, (today - days[0]).days)))
    # Today may have both logged spending and an unpaid bill. Draw both values.
    ordered = sorted(idx)
    return dict(labels=[days[i].isoformat() for i in ordered],
                actual=[actual[i] / 100 if days[i] <= today else None for i in ordered],
                expected=[running[i] / 100 if days[i] >= today else None for i in ordered],
                budget=plan["total"] / 100)


def record_tomorrow(db, budget, plan, today):
    """The most recent dashboard visit today supplies tomorrow's saved estimate."""
    tomorrow = today + DAY
    if plan["days"][0] <= tomorrow <= plan["days"][-1]:
        i = (tomorrow - plan["days"][0]).days
        value = sum(row["daily_expected"][i] for row in plan["rows"])
        db.execute("""
            INSERT INTO predictions (budget_id, target, cents) VALUES (?, ?, ?)
            ON CONFLICT (budget_id, target) DO UPDATE SET cents = excluded.cents
        """, (budget["id"], tomorrow.isoformat(), value))


def accuracy(db, budget, plan, today, expenses):
    """A saved all-spending prediction and a historical replay answer different questions."""
    actual = defaultdict(int)
    for entry in expenses:
        actual[entry["date"]] += cents(entry["amount"])
    snapshots = db.execute("""
        SELECT target, cents FROM predictions WHERE budget_id = ? AND target < ?
        ORDER BY target DESC LIMIT 14
    """, (budget["id"], today.isoformat())).fetchall()
    saved = [(p["target"], p["cents"], actual[p["target"]]) for p in reversed(snapshots)]
    replay = defaultdict(lambda: [0, 0])
    for cat in plan["rows"]:
        for day, estimate, observed in cat["replay"]:
            replay[day][0] += estimate
            replay[day][1] += observed

    def report(rows):
        if not rows:
            return None
        errors = [abs(a - b) for _, a, b in rows]
        return dict(rows=rows, mae=round(sum(errors) / len(errors)), count=len(rows),
                    chart=dict(labels=[r[0] for r in rows], predicted=[r[1] / 100 for r in rows],
                               actual=[r[2] / 100 for r in rows]))
    return report(saved), report([(day, *values) for day, values in sorted(replay.items())])
