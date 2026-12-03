-- Runway database schema.
-- users -> budgets -> categories -> expenses

CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    username TEXT NOT NULL UNIQUE,
    hash TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS budgets (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL,
    name TEXT NOT NULL,
    total REAL NOT NULL,
    start_date TEXT NOT NULL,   -- stored as YYYY-MM-DD
    end_date TEXT NOT NULL,
    FOREIGN KEY (user_id) REFERENCES users (id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS categories (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    budget_id INTEGER NOT NULL,
    name TEXT NOT NULL,
    amount REAL NOT NULL,
    FOREIGN KEY (budget_id) REFERENCES budgets (id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS expenses (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    category_id INTEGER NOT NULL,
    amount REAL NOT NULL,
    date TEXT NOT NULL,         -- stored as YYYY-MM-DD
    note TEXT NOT NULL DEFAULT '',
    FOREIGN KEY (category_id) REFERENCES categories (id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_budgets_user ON budgets (user_id);
CREATE INDEX IF NOT EXISTS idx_categories_budget ON categories (budget_id);
CREATE INDEX IF NOT EXISTS idx_expenses_category ON expenses (category_id);

-- Planning and statement-import tables generated with OpenAI Codex (ChatGPT).
-- Extending the schema preserves existing budgets and expense IDs.
CREATE TABLE IF NOT EXISTS recurring (
    id INTEGER PRIMARY KEY,
    category_id INTEGER NOT NULL REFERENCES categories(id) ON DELETE CASCADE,
    name TEXT NOT NULL,
    cents INTEGER NOT NULL CHECK (cents > 0),
    first_due TEXT NOT NULL,
    frequency TEXT NOT NULL CHECK (frequency IN ('weekly', 'monthly')),
    stop_date TEXT
);
CREATE INDEX IF NOT EXISTS recurring_category ON recurring(category_id);

CREATE TABLE IF NOT EXISTS predictions (
    budget_id INTEGER NOT NULL REFERENCES budgets(id) ON DELETE CASCADE,
    target TEXT NOT NULL,
    cents INTEGER NOT NULL,
    PRIMARY KEY (budget_id, target)
);

CREATE TABLE IF NOT EXISTS import_previews (
    token TEXT PRIMARY KEY,
    budget_id INTEGER NOT NULL REFERENCES budgets(id) ON DELETE CASCADE,
    rows_json TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS imported_rows (
    budget_id INTEGER NOT NULL REFERENCES budgets(id) ON DELETE CASCADE,
    fingerprint TEXT NOT NULL,
    expense_id INTEGER NOT NULL REFERENCES expenses(id) ON DELETE CASCADE,
    PRIMARY KEY (budget_id, fingerprint)
);
