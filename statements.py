"""Bank statement preview and categorization, generated with OpenAI Codex (ChatGPT)."""
import csv
import hashlib
import io
import json
import re
from collections import Counter
from datetime import datetime
from decimal import Decimal, InvalidOperation

ALIASES = {
    "date": ("transaction date", "trans date", "date", "posting date", "posted date", "post date"),
    "note": ("description", "transaction description", "merchant", "payee", "memo", "name", "details"),
    "amount": ("amount", "transaction amount"),
    "debit": ("debit", "debits", "withdrawal", "withdrawals", "money out"),
    "type": ("type", "transaction type", "debit credit", "credit debit"),
    "id": ("transaction id", "transaction number", "reference id", "fitid"),
}

# Match merchant words only to categories that the student actually created.
GROUPS = (
    (("grocery", "groceries", "food"), ("market", "trader joe", "whole foods", "aldi", "kroger", "grocery")),
    (("dining", "restaurants", "food", "meals"), ("cafe", "coffee", "pizza", "restaurant", "starbucks", "chipotle")),
    (("transport", "transportation", "transit", "travel"), ("uber", "lyft", "mbta", "subway fare", "train", "bus fare")),
    (("entertainment", "subscriptions", "leisure"), ("netflix", "spotify", "hulu", "cinema", "movies")),
    (("books", "education", "school", "supplies"), ("bookstore", "textbook", "stationery")),
    (("housing", "rent", "utilities"), ("rent", "electric", "water bill", "internet")),
)


def words(value):
    return " ".join(re.findall(r"[^\W_]+", value.casefold()))


def guess(note, categories, learned):
    name = words(note)
    if name in learned:
        return learned[name]
    phrase = f" {name} "
    for cat in categories:
        if f" {words(cat['name'])} " in phrase:
            return cat["id"]
    for labels, merchants in GROUPS:
        if any(f" {merchant} " in phrase for merchant in merchants):
            for label in labels:
                for cat in categories:
                    if f" {label} " in f" {words(cat['name'])} ":
                        return cat["id"]
    return None


def read_statement(blob, sign, budget, categories, learned):
    """Reject malformed expense rows together, and report skipped credits and dates."""
    if sign not in ("negative", "positive"):
        raise ValueError("Choose how your statement represents purchases.")
    try:
        data = blob.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise ValueError("Save the statement as a UTF-8 CSV and try again.") from None
    reader = csv.DictReader(io.StringIO(data, newline=""), strict=True)
    headers = {words(field): field for field in (reader.fieldnames or [])}
    fields = {key: next((headers[a] for a in aliases if a in headers), None)
              for key, aliases in ALIASES.items()}
    if not (fields["date"] and fields["note"] and (fields["debit"] or fields["amount"])):
        raise ValueError("Include a date, description or merchant, and an amount or debit column.")
    rows, counts, occurrences = [], Counter(), Counter()
    for row in reader:
        line = reader.line_num
        if None in row:
            raise ValueError(f"Line {line} has extra columns. Quote amounts or descriptions containing commas.")
        amount_field = fields["debit"] or fields["amount"]
        raw = (row[amount_field] or "").strip().replace("$", "").replace(",", "")
        if not raw and fields["debit"]:
            counts["credits"] += 1
            continue
        if raw.startswith("(") and raw.endswith(")"):
            raw = "-" + raw[1:-1]
        try:
            value = Decimal(raw)
            if not value.is_finite() or abs(value) > 999999999 or value != value.quantize(Decimal(".01")):
                raise InvalidOperation
        except InvalidOperation:
            raise ValueError(f"Line {line} needs a dollar amount with at most two decimal places.") from None
        debit = abs(value) if fields["debit"] else (value if sign == "positive" else -value)
        # Some banks export positive magnitudes for both debits and credits.
        kind = words(row.get(fields["type"]) or "")
        if not fields["debit"]:
            if kind in ("debit", "withdrawal", "purchase", "sale"):
                debit = abs(value)
            elif kind in ("credit", "deposit", "refund", "return", "payment received"):
                debit = 0
        if debit <= 0:
            counts["credits"] += 1
            continue
        for fmt in ("%Y-%m-%d", "%m/%d/%Y", "%m/%d/%y"):
            try:
                when = datetime.strptime((row[fields["date"]] or "").strip(), fmt).date().isoformat()
                break
            except ValueError:
                continue
        else:
            raise ValueError(f"Line {line} needs a date in YYYY-MM-DD or M/D/YYYY format.")
        if not budget["start_date"] <= when <= budget["end_date"]:
            counts["outside"] += 1
            continue
        note = (row[fields["note"]] or "").strip()
        if not note:
            raise ValueError(f"Line {line} needs a description.")
        amount = int(debit * 100)
        tx_id = (row.get(fields["id"]) or "").strip()
        if tx_id:
            identity = ["id", tx_id]
        else:
            base = (when, words(note), amount)
            occurrences[base] += 1
            identity = [*base, occurrences[base]]
        key = hashlib.sha256(json.dumps(identity).encode()).hexdigest()
        rows.append(dict(date=when, note=note[:200], cents=amount, fingerprint=key,
                         guess=guess(note, categories, learned)))
    return rows, counts
