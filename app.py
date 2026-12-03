"""Runway: a predictive student budget tracker (Flask + SQLite)."""

import csv
import json
import os
import secrets
from collections import Counter
from decimal import Decimal, InvalidOperation
import sqlite3
from datetime import date, datetime
from functools import wraps

from flask import (Flask, Response, flash, g, redirect, render_template, request,
                   session, url_for)
from werkzeug.security import check_password_hash, generate_password_hash

from forecast import DAY, cents, due_dates, projection, rebalances
from planning import accuracy, budget_data, record_tomorrow, spending_chart
from demo import create_demo
from statements import read_statement, words

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DATABASE = os.environ.get("RUNWAY_DATABASE") or os.path.join(BASE_DIR, "runway.db")

# Longest budget the app accepts (two years, allowing for a leap day).
MAX_BUDGET_DAYS = 731

def load_secret_key():
    """Return the key Flask uses to sign session cookies.

    Use the SECRET_KEY environment variable if one is set. Otherwise create a
    random key the first time the app runs and save it in a local file, so the
    same key is reused after every restart and users stay logged in.
    """
    key = os.environ.get("SECRET_KEY")
    if key:
        return key
    path = os.path.join(BASE_DIR, ".secret_key")
    if not os.path.exists(path):
        with open(path, "w") as f:
            f.write(secrets.token_hex(32))
    with open(path) as f:
        return f.read().strip()


app = Flask(__name__)
app.secret_key = load_secret_key()
app.config["MAX_CONTENT_LENGTH"] = 2 * 1024 * 1024


# ---------------------------------------------------------------- database

def get_db():
    """Open one database connection per request."""
    if "db" not in g:
        g.db = sqlite3.connect(DATABASE)
        g.db.row_factory = sqlite3.Row
        g.db.execute("PRAGMA foreign_keys = ON")
    return g.db


@app.teardown_appcontext
def close_db(exception=None):
    db = g.pop("db", None)
    if db is not None:
        db.close()


def init_db():
    """Create the tables if they don't exist yet."""
    db = sqlite3.connect(DATABASE)
    with open(os.path.join(BASE_DIR, "schema.sql")) as f:
        db.executescript(f.read())
    db.close()


# ----------------------------------------------------------------- helpers

def login_required(f):
    @wraps(f)
    def wrapper(*args, **kwargs):
        if session.get("user_id") is None:
            return redirect(url_for("login"))
        return f(*args, **kwargs)
    return wrapper


# Request validation and cent-based formatting based on help with ChatGPT.
def parse_money(text):
    """Read nonnegative dollar input exactly. The database stores starter amounts in dollars."""
    try:
        value = Decimal(str(text))
        if not value.is_finite() or not 0 <= value <= 999999999 or value != value.quantize(Decimal(".01")):
            return None
        return cents(value)
    except (TypeError, ValueError, InvalidOperation):
        return None


def parse_amount(text):
    value = parse_money(text)
    return value / 100 if value else None


@app.template_filter("money")
def money(value):
    return usd(value / 100)


@app.before_request
def protect_forms():
    if "form_token" not in session:
        session["form_token"] = secrets.token_hex(24)
    if request.method == "POST" and request.form.get("csrf") != session["form_token"]:
        return "This form expired. Reload the page and submit it again.", 400


@app.errorhandler(413)
def upload_too_large(_error):
    flash("The file is too large. Upload a CSV under 2 MB.")
    return redirect(url_for("import_statement"))


def parse_date(text):
    """Return a date from YYYY-MM-DD text, or None if invalid."""
    try:
        return datetime.strptime(text, "%Y-%m-%d").date()
    except (TypeError, ValueError):
        return None


def current_budget():
    """The logged-in user's most recent budget, or None."""
    return get_db().execute(
        "SELECT * FROM budgets WHERE user_id = ? ORDER BY id DESC LIMIT 1",
        (session["user_id"],),
    ).fetchone()


def owned_category(category_id, budget_id):
    """A category row only if it belongs to the given budget."""
    return get_db().execute(
        "SELECT * FROM categories WHERE id = ? AND budget_id = ?",
        (category_id, budget_id),
    ).fetchone()


def owned_expense(expense_id):
    """An expense row only if it belongs to the logged-in user."""
    return get_db().execute(
        """SELECT expenses.*, categories.budget_id
           FROM expenses
           JOIN categories ON expenses.category_id = categories.id
           JOIN budgets ON categories.budget_id = budgets.id
           WHERE expenses.id = ? AND budgets.user_id = ?""",
        (expense_id, session["user_id"]),
    ).fetchone()


@app.template_filter("usd")
def usd(value):
    """Format a number as dollars, e.g. -$1,234.50."""
    sign = "-" if value < 0 else ""
    return f"{sign}${abs(value):,.2f}"


@app.template_filter("nicedate")
def nicedate(value):
    """Format a date or YYYY-MM-DD string as 'Nov 28'."""
    if isinstance(value, str):
        value = parse_date(value)
    return f"{value.strftime('%b')} {value.day}" if value else ""


# ---------------------------------------------------------------- accounts

@app.route("/register", methods=["GET", "POST"])
def register():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        confirmation = request.form.get("confirmation", "")

        if not username or not password:
            flash("Username and password are required.")
        elif len(password) < 8:
            flash("Password must be at least 8 characters.")
        elif password != confirmation:
            flash("Passwords don't match.")
        else:
            db = get_db()
            try:
                cursor = db.execute(
                    "INSERT INTO users (username, hash) VALUES (?, ?)",
                    (username, generate_password_hash(password, method="pbkdf2:sha256")),
                )
                db.commit()
            except sqlite3.IntegrityError:
                flash("That username is already taken.")
            else:
                session.clear()
                session["user_id"] = cursor.lastrowid
                session["username"] = username
                return redirect(url_for("new_budget"))
    return render_template("register.html")


@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        user = get_db().execute(
            "SELECT * FROM users WHERE username = ?", (username,)
        ).fetchone()

        if user is None or not check_password_hash(user["hash"], password):
            flash("Invalid username or password.")
        else:
            session.clear()
            session["user_id"] = user["id"]
            session["username"] = user["username"]
            return redirect(url_for("dashboard"))
    return render_template("login.html")


@app.route("/logout")
def logout():
    session.clear()
    return redirect(url_for("login"))


# ----------------------------------------------------------------- budgets

@app.route("/budget/new", methods=["GET", "POST"])
@login_required
def new_budget():
    if request.method == "POST":
        name = request.form.get("name", "").strip()
        total = parse_amount(request.form.get("total"))
        start = parse_date(request.form.get("start_date"))
        end = parse_date(request.form.get("end_date"))

        # Category rows arrive as two parallel lists; skip blank rows.
        names = request.form.getlist("category_name")
        amounts = request.form.getlist("category_amount")
        categories = []
        bad_row = False
        for cat_name, cat_amount in zip(names, amounts):
            cat_name = cat_name.strip()
            if not cat_name and not cat_amount.strip():
                continue
            amount = parse_amount(cat_amount)
            if not cat_name or amount is None:
                bad_row = True
                break
            categories.append((cat_name, amount))

        allocated = round(sum(amount for _, amount in categories), 2)

        if not name or total is None or start is None or end is None:
            flash("Fill in a name, a total above zero, and both dates.")
        elif end < start:
            flash("The end date must be on or after the start date.")
        elif (end - start).days > MAX_BUDGET_DAYS:
            flash("A budget can cover at most two years.")
        elif bad_row:
            flash("Each category needs a name and an amount above zero.")
        elif not categories:
            flash("Add at least one category.")
        elif allocated > total:
            flash(f"Categories add up to {usd(allocated)}, which is more "
                  f"than the {usd(total)} total.")
        else:
            db = get_db()
            cursor = db.execute(
                """INSERT INTO budgets (user_id, name, total, start_date, end_date)
                   VALUES (?, ?, ?, ?, ?)""",
                (session["user_id"], name, total,
                 start.isoformat(), end.isoformat()),
            )
            db.executemany(
                "INSERT INTO categories (budget_id, name, amount) VALUES (?, ?, ?)",
                [(cursor.lastrowid, n, a) for n, a in categories],
            )
            db.commit()
            return redirect(url_for("dashboard"))

    return render_template("budget_new.html", form=request.form)


# --------------------------------------------------------------- dashboard

@app.route("/")
@login_required
def dashboard():
    budget = current_budget()
    if budget is None:
        return redirect(url_for("new_budget"))
    today = date.today()
    db = get_db()
    # Keep the saved next-day estimate consistent with this exact ledger snapshot.
    with db:
        db.execute("BEGIN IMMEDIATE")
        data = budget_data(db, budget)
        plan = projection(budget, *data, today)
        record_tomorrow(db, budget, plan, today)
    return render_template("dashboard.html", budget=budget, plan=plan, today=today,
                           chart=spending_chart(plan, today))


@app.route("/activity")
@login_required
def activity():
    budget = current_budget()
    if budget is None:
        return redirect(url_for("new_budget"))
    categories, expenses, _ = budget_data(get_db(), budget)
    return render_template("activity.html", budget=budget, categories=categories,
                           expenses=expenses, today=date.today().isoformat())


@app.route("/planning", methods=["GET", "POST"])
@login_required
def planning():
    budget = current_budget()
    if budget is None:
        return redirect(url_for("new_budget"))
    db, today = get_db(), date.today()
    data = budget_data(db, budget)
    plan = projection(budget, *data, today)
    simulation = None
    if request.method == "POST":
        cat_id = request.form.get("category_id", type=int)
        change = request.form.get("change", type=int)
        purchase = parse_money(request.form.get("purchase", "0"))
        if not any(c["id"] == cat_id for c in data[0]):
            flash("Choose a category in this budget.")
        elif change is None or not -100 <= change <= 100 or purchase is None:
            flash("Enter a whole percentage from −100 to 100 and a nonnegative purchase.")
        elif plan["remaining"] == 0:
            flash("This budget has ended.")
        else:
            simulated = projection(budget, *data, today, (cat_id, change, purchase))
            cat = next(c for c in simulated["rows"] if c["id"] == cat_id)
            simulation = dict(cat=cat, result=simulated["expected"],
                              difference=simulated["expected"] - plan["expected"])
    rules = [dict(rule, next_due=next(due_dates(rule, max(plan["days"][0], today),
                                                plan["days"][-1]), None))
             for rule in data[2] if not rule["stop_date"] or rule["stop_date"] >= today.isoformat()]
    suggestions = rebalances(plan)
    shortfall = sum(max(0, c["expected"] - c["allocation"]) for c in plan["rows"])
    uncovered = shortfall - sum(s["amount"] for s in suggestions)
    return render_template("planning.html", budget=budget, plan=plan, simulation=simulation,
                           rules=rules, suggestions=suggestions, uncovered=uncovered, today=today)


@app.route("/accuracy")
@login_required
def accuracy_page():
    budget = current_budget()
    if budget is None:
        return redirect(url_for("new_budget"))
    db, today = get_db(), date.today()
    data = budget_data(db, budget)
    plan = projection(budget, *data, today)
    saved, replay = accuracy(db, budget, plan, today, data[1])
    return render_template("accuracy.html", budget=budget, saved=saved, replay=replay)


@app.post("/recurring")
@login_required
def add_recurring():
    budget = current_budget()
    if budget is None:
        return redirect(url_for("new_budget"))
    form = request.form
    cat = owned_category(form.get("category_id"), budget["id"])
    first = parse_date(form.get("first_due"))
    amount = parse_money(form.get("amount"))
    name = form.get("name", "").strip()[:120]
    freq = form.get("frequency")
    if not cat or not name or not amount or not first or freq not in ("weekly", "monthly"):
        flash("Supply a bill name, category, positive amount, frequency and first due date.")
    elif not budget["start_date"] <= first.isoformat() <= budget["end_date"]:
        flash("Choose a first due date within this budget.")
    else:
        db = get_db()
        with db:
            db.execute("""INSERT INTO recurring (category_id, name, cents, first_due, frequency)
                          VALUES (?, ?, ?, ?, ?)""", (cat["id"], name, amount, first.isoformat(), freq))
        flash("Recurring bill added to the forecast.")
    return redirect(url_for("planning", _anchor="recurring"))


@app.post("/recurring/<int:rule_id>/stop")
@login_required
def stop_recurring(rule_id):
    budget = current_budget()
    if budget is None:
        return redirect(url_for("new_budget"))
    db = get_db()
    with db:
        changed = db.execute("""UPDATE recurring SET stop_date = ? WHERE id = ? AND stop_date IS NULL
                             AND category_id IN (SELECT id FROM categories WHERE budget_id = ?)""",
                             (date.today().isoformat(), rule_id, budget["id"])).rowcount
    flash("Schedule stopped after today." if changed else "Schedule was already stopped or unavailable.")
    return redirect(url_for("planning", _anchor="recurring"))


@app.post("/rebalance")
@login_required
def rebalance():
    budget = current_budget()
    if budget is None:
        return redirect(url_for("new_budget"))
    db = get_db()
    with db:
        db.execute("BEGIN IMMEDIATE")
        data = budget_data(db, budget)
        plan = projection(budget, *data, date.today())
        proposed = tuple(request.form.get(k, type=int) for k in ("source", "target", "amount"))
        choices = [(s["source"], s["target"], s["amount"]) for s in rebalances(plan)]
        if plan["remaining"] and proposed in choices:
            source, target, value = proposed
            if source:
                db.execute("UPDATE categories SET amount = ROUND(amount - ?, 2) WHERE id = ?", (value/100, source))
            db.execute("UPDATE categories SET amount = ROUND(amount + ?, 2) WHERE id = ?", (value/100, target))
            flash("Category allocations updated.")
        else:
            flash("That suggestion has changed. Review the current amounts.")
    return redirect(url_for("planning", _anchor="rebalance"))


@app.route("/import", methods=["GET", "POST"])
@login_required
def import_statement():
    budget = current_budget()
    if budget is None:
        return redirect(url_for("new_budget"))
    if request.method == "GET":
        return render_template("import.html", budget=budget)
    db = get_db()
    categories, expenses, _ = budget_data(db, budget)
    # The latest reviewed category for an exact merchant beats the keyword rules.
    learned = {words(e["note"]): e["category_id"] for e in reversed(expenses) if e["note"]}
    file = request.files.get("statement")
    if not file:
        flash("Choose a CSV file.")
        return redirect(url_for("import_statement"))
    try:
        rows, counts = read_statement(file.read(), request.form.get("sign"), budget, categories, learned)
        if len(rows) > 500:
            raise ValueError("Split this statement into files of 500 purchases or fewer.")
    except (ValueError, csv.Error) as exc:
        flash(str(exc))
        return redirect(url_for("import_statement"))
    known = {r[0] for r in db.execute("SELECT fingerprint FROM imported_rows WHERE budget_id = ?", (budget["id"],))}
    imported_ids = {r[0] for r in db.execute("SELECT expense_id FROM imported_rows WHERE budget_id = ?", (budget["id"],))}
    manual = Counter((e["date"], cents(e["amount"]), words(e["note"])) for e in expenses if e["id"] not in imported_ids)
    pending = []
    for row in rows:
        if row["fingerprint"] in known:
            counts["duplicates"] += 1
        else:
            known.add(row["fingerprint"])
            candidate = (row["date"], row["cents"], words(row["note"]))
            row["possible_match"] = manual[candidate] > 0
            if row["possible_match"]:
                manual[candidate] -= 1
            pending.append(row)
    token = secrets.token_urlsafe(24)
    with db:
        db.execute("DELETE FROM import_previews WHERE created_at < datetime('now', '-1 day')")
        if pending:
            db.execute("INSERT INTO import_previews (token, budget_id, rows_json) VALUES (?, ?, ?)",
                       (token, budget["id"], json.dumps(pending)))
    return render_template("import.html", budget=budget, rows=pending, counts=counts,
                           categories=categories, token=token)


@app.get("/import/sample.csv")
@login_required
def sample_statement():
    """Provide a fictional example inside the active budget's dates."""
    budget = current_budget()
    if budget is None:
        return redirect(url_for("new_budget"))
    when = min(max(date.today().isoformat(), budget["start_date"]), budget["end_date"])
    content = (f"Date,Description,Amount\r\n{when},Campus Coffee,-4.50\r\n"
               f"{when},MBTA,-2.40\r\n{when},Deposit,25.00\r\n")
    return Response(content, mimetype="text/csv", headers={
        "Content-Disposition": "attachment; filename=runway-example.csv"})


@app.post("/import/confirm")
@login_required
def confirm_import():
    budget = current_budget()
    if budget is None:
        return redirect(url_for("new_budget"))
    db, token = get_db(), request.form.get("token", "")
    with db:
        db.execute("BEGIN IMMEDIATE")
        preview = db.execute("""SELECT rows_json FROM import_previews WHERE token = ? AND budget_id = ?
                              AND created_at >= datetime('now', '-1 day')""", (token, budget["id"])).fetchone()
        if not preview:
            flash("This preview has expired or was already imported.")
            return redirect(url_for("import_statement"))
        rows = json.loads(preview[0])
        categories = db.execute("SELECT id,name FROM categories WHERE budget_id = ?", (budget["id"],)).fetchall()
        valid = {str(c["id"]) for c in categories}
        choices = [request.form.get(f"category_{i}", "") for i in range(len(rows))]
        if any(choice != "skip" and choice not in valid for choice in choices):
            flash("Choose a category or Skip for every purchase.")
            return render_template("import.html", budget=budget, rows=rows, categories=categories,
                                   counts={}, token=token, choices=choices), 400
        added = 0
        for row, cat in zip(rows, choices):
            if cat == "skip":
                continue
            if db.execute("SELECT 1 FROM imported_rows WHERE budget_id = ? AND fingerprint = ?",
                          (budget["id"], row["fingerprint"])).fetchone():
                continue
            cursor = db.execute("INSERT INTO expenses (category_id, amount, date, note) VALUES (?, ?, ?, ?)",
                                (cat, row["cents"]/100, row["date"], row["note"]))
            db.execute("INSERT INTO imported_rows VALUES (?, ?, ?)",
                       (budget["id"], row["fingerprint"], cursor.lastrowid))
            added += 1
        db.execute("DELETE FROM import_previews WHERE token = ?", (token,))
    flash(f"Imported {added} purchase{'s' if added != 1 else ''}.")
    return redirect(url_for("activity"))


# ---------------------------------------------------------------- expenses

def read_expense_form(budget):
    """Validate the expense form. Returns (values, error_message)."""
    amount = parse_amount(request.form.get("amount"))
    when = parse_date(request.form.get("date"))
    note = request.form.get("note", "").strip()[:200]
    category = owned_category(request.form.get("category_id"), budget["id"])

    if amount is None:
        return None, "Enter an amount above zero."
    if when is None:
        return None, "Enter a valid date."
    if not budget["start_date"] <= when.isoformat() <= budget["end_date"]:
        return None, "Choose a date within this budget period."
    if category is None:
        return None, "Choose one of your categories."
    return (category["id"], amount, when.isoformat(), note), None


@app.route("/expenses/add", methods=["POST"])
@login_required
def add_expense():
    budget = current_budget()
    if budget is None:
        return redirect(url_for("new_budget"))

    values, error = read_expense_form(budget)
    if error:
        flash(error)
    else:
        db = get_db()
        db.execute(
            "INSERT INTO expenses (category_id, amount, date, note) VALUES (?, ?, ?, ?)",
            values,
        )
        db.commit()
    return redirect(url_for("activity"))


@app.route("/expenses/<int:expense_id>/edit", methods=["GET", "POST"])
@login_required
def edit_expense(expense_id):
    expense = owned_expense(expense_id)
    budget = current_budget()
    if expense is None or budget is None or expense["budget_id"] != budget["id"]:
        flash("Expense not found.")
        return redirect(url_for("activity"))

    db = get_db()
    if request.method == "POST":
        values, error = read_expense_form(budget)
        if error:
            flash(error)
        else:
            db.execute(
                """UPDATE expenses
                   SET category_id = ?, amount = ?, date = ?, note = ?
                   WHERE id = ?""",
                values + (expense_id,),
            )
            db.commit()
            return redirect(url_for("activity"))

    categories = db.execute(
        "SELECT id, name FROM categories WHERE budget_id = ? ORDER BY id",
        (budget["id"],),
    ).fetchall()
    return render_template("expense_edit.html", expense=expense, categories=categories, budget=budget)


@app.route("/expenses/<int:expense_id>/delete", methods=["POST"])
@login_required
def delete_expense(expense_id):
    if owned_expense(expense_id) is None:
        flash("Expense not found.")
    else:
        db = get_db()
        db.execute("DELETE FROM expenses WHERE id = ?", (expense_id,))
        db.commit()
    return redirect(url_for("activity"))


@app.cli.command("demo")
def demo_command():
    """Create a separate sample account with three weeks of fictional expenses."""
    username, password = create_demo(get_db())
    print(f"Demo username: {username}\nDemo password: {password}")


init_db()

if __name__ == "__main__":
    app.run()
