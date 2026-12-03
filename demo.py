"""Optional relative-date demo data, generated with OpenAI Codex (ChatGPT)."""
import secrets
from datetime import date, timedelta

from werkzeug.security import generate_password_hash


def create_demo(db):
    """Create a separate fictional student account. Each run has fresh credentials."""
    today = date.today()
    start, end = today - timedelta(days=20), today + timedelta(days=14)
    username = "demo-" + secrets.token_hex(4)
    password = secrets.token_urlsafe(10)
    with db:
        user = db.execute("INSERT INTO users (username, hash) VALUES (?, ?)",
                          (username, generate_password_hash(password, method="pbkdf2:sha256")))
        budget = db.execute("""INSERT INTO budgets (user_id,name,total,start_date,end_date)
                               VALUES (?, 'Campus budget', 600, ?, ?)""",
                            (user.lastrowid, start.isoformat(), end.isoformat()))
        categories = {}
        for name, amount in [("Food", 300), ("Transit", 160), ("Subscriptions", 80)]:
            cat = db.execute("INSERT INTO categories (budget_id,name,amount) VALUES (?,?,?)",
                             (budget.lastrowid, name, amount))
            categories[name] = cat.lastrowid
        entries = []
        for i in range(21):
            day = start + timedelta(days=i)
            if day.weekday() < 5:
                entries.append((categories["Transit"], 2.40, day.isoformat(), "MBTA"))
            if i % 5 != 0:
                entries.append((categories["Food"], 9 + i % 7 + (3 if i > 12 else 0),
                                day.isoformat(), "Campus café"))
            if i % 7 == 0:
                entries.append((categories["Subscriptions"], 5, day.isoformat(), "Music pass"))
        db.executemany("INSERT INTO expenses (category_id, amount, date, note) VALUES (?,?,?,?)", entries)
        db.execute("""INSERT INTO recurring (category_id,name,cents,first_due,frequency)
                      VALUES (?, 'Music pass', 500, ?, 'weekly')""",
                   (categories["Subscriptions"], start.isoformat()))
    return username, password
