"""Daily forecasting and budget math. Extension generated with OpenAI Codex (ChatGPT).
All money here is in integer cents. A day with no entries contributes zero.
"""
from calendar import monthrange
from collections import Counter, defaultdict
from datetime import date, timedelta
from decimal import Decimal
from statistics import mean

DAY = timedelta(days=1)
MODELS = ("Weighted 7-day", "14-day mean", "Same weekday")


def cents(dollars):
    return int(round(Decimal(str(dollars)) * 100))


def dates_between(start, end):
    for number in range((end - start).days + 1):
        yield start + DAY * number


def due_dates(rule, start, end):
    """Keep the original day-of-month anchor, even after a short February."""
    first = date.fromisoformat(rule["first_due"])
    if rule["stop_date"]:
        end = min(end, date.fromisoformat(rule["stop_date"]))
    if first > end:
        return
    if rule["frequency"] == "weekly":
        offset = max(0, ((start - first).days + 6) // 7)
        for i in range(offset, (end - first).days // 7 + 1):
            yield first + DAY * (7 * i)
    else:
        for serial in range(max(first.year * 12 + first.month - 1,
                                start.year * 12 + start.month - 1), end.year * 12 + end.month):
            year, month0 = divmod(serial, 12)
            month = month0 + 1
            due = date(year, month, min(first.day, monthrange(year, month)[1]))
            if start <= due <= end:
                yield due


def estimate(model, history, offset=0):
    """Predict a day 'offset' days beyond the end of the training history."""
    if not history:
        return 0
    if model == MODELS[2]:
        # The latest matching weekday is between 1 and 7 days behind the cutoff.
        lag = 7 - offset % 7
        sample = history[-lag::-7][:4]
        if sample:
            return round(mean(sample))
    if model == MODELS[1]:
        return round(mean(history[-14:]))
    week = history[-7:]
    weights = range(1, len(week) + 1)
    return round(sum(value * weight for value, weight in zip(week, weights)) / sum(weights))


def fit(history):
    """Select by rolling one-day-ahead absolute error on the same test dates."""
    scores = {}
    for model in MODELS:
        # Only the last 28 entries can affect a prediction.
        errors = [abs(history[i] - estimate(model, history[max(0, i - 28):i]))
                  for i in range(max(7, len(history) - 14), len(history))]
        scores[model] = mean(errors) if errors else None
    winner = min(MODELS, key=scores.get) if len(history) >= 10 else MODELS[0]
    error = scores[winner]
    if error is None:
        error = mean(abs(x - estimate(winner, history)) for x in history) if history else 0
    return winner, round(error)


def normalize(text):
    return " ".join(text.casefold().split())


def daily_ledger(entries, rules, days):
    """Reconcile bills to the ledger one-to-one by date, name, and exact amount."""
    actual = defaultdict(int)
    fixed_paid = defaultdict(int)
    unpaid = defaultdict(int)
    by_date = defaultdict(Counter)
    for entry in entries:
        day = date.fromisoformat(entry["date"])
        if not days[0] <= day <= days[-1]:
            continue
        value = cents(entry["amount"])
        actual[day] += value
        by_date[day][(normalize(entry["note"]), value)] += 1
    for rule in rules:
        label = normalize(rule["name"])
        for day in due_dates(rule, days[0], days[-1]):
            value = rule["cents"]
            candidates = by_date[day]
            match = next((key for key, count in candidates.items()
                          if count and key[1] == value and label in key[0]), None)
            if match is None:
                unpaid[day] += value
            else:
                candidates[match] -= 1
                fixed_paid[day] += value
    return actual, fixed_paid, unpaid


def limits(amount, spent, fixed, flex_today, remaining):
    """Reserve committed costs first. Today's purchases reduce today's allowance."""
    if not remaining:
        return 0, 0
    opening_flex_pool = max(0, amount - spent - fixed + flex_today)
    daily = max(0, opening_flex_pool // remaining - flex_today)
    weekly = max(0, opening_flex_pool * min(7, remaining) // remaining - flex_today)
    return daily, weekly


def category_projection(cat, entries, rules, days, today, change=0, purchase=0):
    actual, paid, unpaid = daily_ledger(entries, rules, days)
    history = [actual[d] - paid[d] for d in days if d < today]
    model, error = fit(history)
    # Replay only the most recent completed dates. Each fit sees earlier days only.
    replay = []
    for i in range(max(1, len(history) - 14), len(history)):
        prior = history[max(0, i - 42):i]
        prior_model, _ = fit(prior)
        replay.append((days[i].isoformat(), estimate(prior_model, prior), history[i]))
    has_history = any(history)
    history = history[-28:]
    spent = fixed = 0
    expected, low, high = [], [], []
    runout = None
    cumulative = 0
    first_open = max(days[0], today)
    for d in days:
        logged = actual[d]
        if d <= today:
            spent += logged
        if d < today:
            base = logged
            flex = downside = upside = 0
        else:
            # Future ledger entries are commitments. A matched recurring bill
            # contributes its ledger entry; an unmatched bill contributes its rule.
            fixed += unpaid[d] + (logged if d > today else 0)
            base = logged + unpaid[d] + (purchase if d == first_open else 0)
            offset = (d - first_open).days
            rate = estimate(model, history, offset)
            # Give a short or perfectly regular history a modest scenario spread.
            spread = max(error, round(rate * 0.20))
            already = logged - paid[d] if d == today else 0
            factor = (100 + change) / 100
            flex = max(0, round(rate * factor) - already)
            downside = max(0, round((rate - spread) * factor) - already)
            upside = max(0, round((rate + spread) * factor) - already)
        expected.append(base + flex)
        low.append(base + downside)
        high.append(base + upside)
        cumulative += expected[-1]
        if runout is None and cumulative >= cat["allocation"]:
            runout = d

    remaining = sum(d >= today for d in days)
    flex_today = actual.get(today, 0) - paid.get(today, 0)
    daily, weekly = limits(cat["allocation"], spent, fixed, flex_today, remaining)
    return dict(cat, spent=spent, fixed=fixed, model=model, expected=sum(expected),
                low=sum(low), high=sum(high), runout=runout, daily=daily, weekly=weekly,
                has_history=has_history, flex_today=flex_today, replay=replay, daily_expected=expected,
                daily_actual=[actual.get(d, 0) if d <= today else None for d in days])


def projection(budget, categories, expenses, rules, today, scenario=None):
    days = list(dates_between(date.fromisoformat(budget["start_date"]),
                              date.fromisoformat(budget["end_date"])))
    by_category, scheduled = defaultdict(list), defaultdict(list)
    for item in expenses:
        by_category[item["category_id"]].append(item)
    for rule in rules:
        scheduled[rule["category_id"]].append(rule)
    rows = []
    for cat in categories:
        key = cat["id"]
        change, purchase = scenario[1:] if scenario and scenario[0] == key else (0, 0)
        rows.append(category_projection(
            dict(id=key, name=cat["name"], allocation=cents(cat["amount"])),
            by_category[key], scheduled[key], days, today, change, purchase))
    totals = {key: sum(row[key] for row in rows)
              for key in ("spent", "fixed", "expected", "low", "high", "flex_today")}
    remaining = sum(d >= today for d in days)
    total = cents(budget["total"])
    daily, weekly = limits(total, totals["spent"], totals["fixed"], totals["flex_today"], remaining)
    return dict(rows=rows, days=days, total=total, daily=daily, weekly=weekly,
                remaining=remaining, window=min(7, remaining), **totals)


def rebalances(plan):
    """Allocate each available cent at most once, with unassigned funds first."""
    donors = [[0, "Unallocated", plan["total"] - sum(c["allocation"] for c in plan["rows"])]]
    donors.extend([c["id"], c["name"], c["allocation"] - max(1, c["high"])]
                  for c in sorted(plan["rows"], key=lambda c: c["allocation"] - c["high"], reverse=True))
    suggestions = []
    for cat in sorted(plan["rows"], key=lambda c: c["expected"] - c["allocation"], reverse=True):
        gap = cat["expected"] - cat["allocation"]
        for donor in donors:
            transfer = min(gap, donor[2])
            if transfer > 0:
                suggestions.append(dict(source=donor[0], source_name=donor[1], target=cat["id"],
                                        target_name=cat["name"], amount=transfer))
                donor[2] -= transfer
                gap -= transfer
    return suggestions
