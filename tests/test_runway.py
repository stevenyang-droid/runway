"""Regression checks generated with OpenAI Codex (ChatGPT). Run with unittest."""
import io
import os
import re
import sqlite3
import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest.mock import patch

from forecast import DAY, MODELS, due_dates, estimate, fit, limits, projection, rebalances
from planning import accuracy, record_tomorrow
from statements import read_statement

TODAY = date(2026, 2, 7)
BUDGET = dict(id=1, start_date="2026-02-01", end_date="2026-02-10", total=100)
CATS = [dict(id=1, name="Food", amount=75), dict(id=2, name="Transit", amount=20)]


def expense(day, amount, note="Campus", cat=1):
    return dict(category_id=cat, amount=amount, date=day.isoformat(), note=note)


def bill(first="2026-02-07", freq="weekly", amount=500):
    return dict(category_id=1, first_due=first, stop_date=None, frequency=freq, cents=amount, name="Pass")


class ForecastTests(unittest.TestCase):
    def test_weighting_and_automatic_selection(self):
        self.assertEqual(estimate(MODELS[0], [0, 0, 600]), 300)
        self.assertEqual(fit([0, 0, 600])[0], MODELS[0])
        cycle = [900, 100, 0, 0, 300, 200, 700]
        self.assertEqual(fit(cycle * 5), (MODELS[2], 0))
        self.assertEqual([estimate(MODELS[2], cycle * 3, i) for i in range(8)], cycle + [900])

    def test_anchored_monthly_and_stopped_rules(self):
        rule = bill("2024-01-31", "monthly")
        self.assertEqual([d.day for d in due_dates(rule, date(2024, 1, 1), date(2024, 3, 31))], [31, 29, 31])
        rule["stop_date"] = "2024-02-29"
        self.assertEqual(list(due_dates(rule, date(2024, 2, 1), date(2024, 3, 31))), [date(2024, 2, 29)])

    def test_bill_logged_today_and_future_bills_count_once(self):
        for target in [TODAY, TODAY + DAY]:
            rule = bill(target.isoformat())
            unlogged = projection(BUDGET, CATS, [], [rule], TODAY)
            posted = projection(BUDGET, CATS, [expense(target, 5, "Debit PASS")], [rule], TODAY)
            self.assertEqual(posted["expected"], 500)
            self.assertEqual(posted["daily"], unlogged["daily"])
            self.assertEqual(posted["spent"] + posted["fixed"], 500)
        # Two equal bills need two separate payments.
        plan = projection(BUDGET, CATS, [expense(TODAY, 5, "Pass")], [bill(), bill()], TODAY)
        self.assertEqual((plan["spent"], plan["fixed"]), (500, 500))

    def test_weekly_limits_and_last_day(self):
        self.assertEqual(limits(10000, 1000, 2000, 500, 10), (250, 4750))
        self.assertEqual(limits(10000, 1000, 2000, 500, 1), (7000, 7000))
        self.assertEqual(limits(10000, 9000, 2000, 0, 3), (0, 0))

    def test_closed_and_future_budgets(self):
        purchase = [expense(TODAY, 3)]
        ended = projection(BUDGET, CATS, purchase, [bill()], date(2026, 2, 12))
        self.assertEqual((ended["expected"], ended["high"], ended["daily"], ended["spent"]), (300,300,0,300))
        early = projection(BUDGET, CATS, purchase, [], date(2026, 1, 31))
        self.assertEqual((early["expected"], early["spent"], early["fixed"]), (300,0,300))

    def test_replay_uses_only_earlier_spending(self):
        past = [expense(TODAY-DAY*2, 11)]
        p1 = projection(BUDGET, CATS, past, [], TODAY)["rows"][0]["replay"]
        p2 = projection(BUDGET, CATS, past + [expense(TODAY-DAY, 999)], [], TODAY)["rows"][0]["replay"]
        self.assertEqual(p1[-1][1], p2[-1][1])
        self.assertNotEqual(p1[-1][2], p2[-1][2])

    def test_scenario_and_runout(self):
        entries = [expense(TODAY - DAY*i, 10) for i in range(1,7)]
        plan = projection(BUDGET, CATS, entries, [], TODAY)
        self.assertEqual(plan["rows"][0]["runout"], TODAY+DAY)
        self.assertLess(plan["low"], plan["expected"])
        self.assertLess(plan["expected"], plan["high"])
        simulated = projection(BUDGET, CATS, entries, [], TODAY, (1,-100,750))
        self.assertEqual(simulated["expected"], 6750)
        self.assertEqual(plan["expected"], 10000)
        self.assertEqual(sum(s["amount"] for s in rebalances(plan)), 2499)  # Preserve a cent in Transit.

    def test_out_of_period_legacy_entry_never_enters_forecast(self):
        day = date(2026, 1, 31)
        self.assertEqual(projection(BUDGET, CATS, [expense(day,5)], [], day),
                         projection(BUDGET, CATS, [], [], day))


class StatementTests(unittest.TestCase):
    def parse(self, content, sign="negative", learned=None):
        return read_statement(content.encode(), sign, BUDGET, CATS, learned or {})

    def test_bom_quotes_credit_and_unknown(self):
        rows, counts = self.parse('\ufeffDate,Description,Amount\n2/1/2026,"Trader Joe, Store 2",-5\n'
                                  '2/1/2026,Paycheck,20\n2/1/2026,Unknown,($4.50)\n1/1/2026,Old,-1')
        self.assertEqual([r["guess"] for r in rows], [1,None])
        self.assertEqual(rows[1]["cents"], 450)
        self.assertEqual((counts["credits"], counts["outside"]), (1,1))

    def test_split_debit_credit_and_repeat_purchases(self):
        rows, counts = self.parse('Posting Date,Merchant,Debit,Credit\n02/03/26,MBTA,2.40,\n'
                                  '02/03/26,MBTA,2.40,\n02/03/26,Pay,,20')
        self.assertEqual([r["guess"] for r in rows], [2,2])
        self.assertNotEqual(rows[0]["fingerprint"], rows[1]["fingerprint"])
        self.assertEqual(counts["credits"], 1)

    def test_positive_statement_and_learned_merchant(self):
        rows, _ = self.parse("Date,Payee,Amount\n2/4/26,Merchant,6", "positive", {"merchant":2})
        self.assertEqual((rows[0]["guess"], rows[0]["cents"]), (2,600))

    def test_type_column_disambiguates_unsigned_credit(self):
        rows, counts = self.parse("Date,Memo,Amount,Type\n2/4/26,Cafe,4,Debit\n2/4/26,Refund,4,Credit")
        self.assertEqual([r["cents"] for r in rows], [400])
        self.assertEqual(counts["credits"], 1)

    def test_bad_statement_is_rejected_before_writing(self):
        for value in ("NaN","Inf","1.023","wrong"):
            with self.subTest(value=value), self.assertRaises(ValueError):
                self.parse("Date,Description,Amount\n2/4/26,MBTA,-4\n2/5/26,Food," + value)


class WebTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        # Import-time database initialization must also point to a disposable file.
        cls.temp = tempfile.TemporaryDirectory()
        with patch.dict(os.environ, RUNWAY_DATABASE=str(Path(cls.temp.name)/"init.db")):
            import app
        cls.site = app
        cls.site.app.config["TESTING"] = True

    @classmethod
    def tearDownClass(cls):
        cls.temp.cleanup()

    def setUp(self):
        self.tempdb = tempfile.TemporaryDirectory()
        self.addCleanup(self.tempdb.cleanup)
        dbpath = str(Path(self.tempdb.name)/"test.db")
        mock = patch.object(self.site, "DATABASE", dbpath)
        mock.start()
        self.addCleanup(mock.stop)
        self.site.init_db()
        self.db = sqlite3.connect(dbpath)
        self.db.row_factory = sqlite3.Row
        self.addCleanup(self.db.close)
        self.client = self.site.app.test_client()
        self.client.get("/register")
        self.post("/register", username="student", password="example-pass", confirmation="example-pass")
        start, end = date.today()-DAY*14, date.today()+DAY*10
        self.post("/budget/new", name="Test term", total="100", start_date=start, end_date=end,
                  category_name=["Food","Transit"], category_amount=["35","55"])

    def post(self, path, **data):
        with self.client.session_transaction() as session:
            token = session["form_token"]
        return self.client.post(path, data=dict(csrf=token, **data), follow_redirects=True)

    def count(self):
        return self.db.execute("SELECT COUNT(*) FROM expenses").fetchone()[0]

    def preview(self, text):
        return self.post("/import", statement=(io.BytesIO(text.encode()), "statement.csv"), sign="negative")

    def test_register_login_and_expense_crud(self):
        self.assertTrue(self.db.execute("SELECT hash FROM users").fetchone()[0].startswith("pbkdf2:sha256:"))
        self.client.get("/logout",follow_redirects=True)
        self.assertIn(b"Invalid username",self.post("/login",username="student",password="wrong").data)
        self.assertIn(b"Safe to spend",self.post("/login",username="student",password="example-pass").data)
        self.post("/expenses/add", category_id=1, amount="5.15", date=date.today(), note="Lunch")
        self.assertEqual(self.count(),1)
        self.post("/expenses/1/edit", category_id=2, amount="2.4", date=date.today(), note="Train")
        self.assertEqual(self.db.execute("SELECT amount FROM expenses").fetchone()[0],2.4)
        self.post("/expenses/1/delete")
        self.assertEqual(self.count(),0)

    def test_review_confirm_overlap_and_retry(self):
        csv = f"Date,Description,Amount\n{date.today()},MBTA,-2.40\n{date.today()},Cafe,-3.00"
        preview = self.preview(csv)
        self.assertIn(b"Review purchases", preview.data)
        token = re.search(rb'name="token" value="([^"]+)"',preview.data)[1].decode()
        self.assertEqual(self.count(),0)
        self.assertEqual(self.post("/import/confirm",token=token,category_0="2",category_1="99").status_code,400)
        self.assertEqual(self.count(),0)
        self.post("/import/confirm",token=token,category_0="2",category_1="1")
        self.assertEqual(self.count(),2)
        self.post("/import/confirm",token=token,category_0="2",category_1="1")
        self.assertEqual(self.count(),2)
        self.assertIn(b"0 to review",self.preview(csv).data)

    def test_rebalance_stale_repeat_and_scenario(self):
        self.post("/expenses/add",category_id=1,amount=45,date=date.today(),note="Dinner")
        response=self.client.get("/planning")
        self.assertIn(b'Apply transfer',response.data)
        before = [row[0] for row in self.db.execute("SELECT amount FROM categories ORDER BY id")]
        scenario = self.post("/planning",category_id=1,change=0,purchase=10)
        self.assertIn(b"Food scenario",scenario.data)
        self.assertEqual(before, [r[0] for r in self.db.execute("SELECT amount FROM categories ORDER BY id")])
        self.assertEqual(self.count(),1)
        self.post("/rebalance",source=0,target=1,amount=1000)
        self.assertEqual(self.db.execute("SELECT amount FROM categories WHERE id=1").fetchone()[0],45)
        self.assertIn(b"suggestion has changed",self.post("/rebalance",source=0,target=1,amount=1000).data)

    def test_predictions_survive_later_ledger_change(self):
        today=date.today()
        # Reproduce a real prior-day visit, then enter actual spending retroactively.
        budget=self.db.execute("SELECT * FROM budgets").fetchone()
        data=self.site.budget_data(self.db,budget)
        yesterday=today-DAY
        plan=projection(budget,*data,yesterday-DAY)
        with self.db:
            record_tomorrow(self.db,budget,plan,yesterday-DAY)
        self.post("/expenses/add",category_id=1,amount=15,date=yesterday,note="Lunch")
        data=self.site.budget_data(self.db,budget)
        plan=projection(budget,*data,today)
        saved,_=accuracy(self.db,budget,plan,today,data[1])
        self.assertIn((yesterday.isoformat(),0,1500),saved["rows"])
        self.assertEqual(saved["mae"],1500)

    def test_recurring_stop_and_account_isolation(self):
        self.post("/recurring",name="Pass",amount="5",frequency="weekly",first_due=date.today(),category_id=1)
        self.assertIn(b"Pass",self.client.get("/planning").data)
        self.post("/recurring/1/stop")
        self.assertIn(b"Ends today",self.client.get("/planning").data)
        self.client.get("/logout",follow_redirects=True)
        self.post("/register", username="second",password="new-student",confirmation="new-student")
        self.assertIn("/budget/new",self.client.get("/activity").location)
        self.post("/budget/new",name="Other",total="50",start_date=date.today(),end_date=date.today(),
                  category_name=["Other"],category_amount=["50"])
        self.assertIn(b"Choose one of your categories",self.post("/expenses/add",category_id=1,
                                                            amount=1,date=date.today(),note="Lunch").data)
        self.assertEqual(self.count(),0)
