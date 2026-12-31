"""Checks the simulated bank. No model needed:  python playrupee/test_bank.py"""
import sys
import unittest
from pathlib import Path

sys.path[:0] = [str(Path(__file__).resolve().parent), str(Path(__file__).resolve().parent.parent)]
import app  # noqa: E402
import time  # noqa: E402
from bank import Bank, BankError, OUTCOMES, PAYEES, rupees  # noqa: E402
from intents import INTENTS  # noqa: E402


class BankTests(unittest.TestCase):
    def setUp(self):
        self.b = Bank(":memory:")
        self.addCleanup(self.b.db.close)

    def bal(self):
        return self.b.state()["account"]["balance"]

    def last(self):
        return self.b.state()["messages"][-1]

    def test_every_model_label_has_a_reply(self):
        self.assertEqual(set(INTENTS), set(app.load_labels().values()))
        for label in INTENTS:
            self.b.answer("what happened", label, .9, .1)
            self.assertNotIn("{", self.last()["text"])

    def test_every_outcome_can_be_paid(self):
        for kind, outcomes in OUTCOMES.items():
            for o in outcomes:
                self.b.reset()
                self.b.pay(kind, PAYEES[kind][0], 50000, o)

    def test_undoing_a_payment_restores_the_balance_once(self):
        for kind, outcome, action in [("send", "stuck", "cancel"), ("shop", "stuck", "cancel")]:
            before = self.bal()
            pid = self.b.pay(kind, PAYEES[kind][0], 100000, outcome)
            self.assertLess(self.bal(), before)
            self.b.act(action, pid)
            self.assertEqual(self.bal(), before)
            with self.assertRaises(BankError):
                self.b.act(action, pid)
            self.assertEqual(self.bal(), before)

    def test_pending_top_up_arrives_when_settled(self):
        before = self.bal()
        pid = self.b.pay("topup", "Debit card", 100000, "stuck")
        self.assertEqual(self.bal(), before)
        self.b.act("settle", pid)
        self.assertEqual(self.bal(), before + 99000)

    def test_frozen_card_and_low_balance_are_declined(self):
        self.b.act("freeze")
        before = self.bal()
        self.b.pay("shop", "Metro Mart", 10000)
        self.b.pay("send", "Asha Rao", 90_000_00)
        s = self.b.state()
        self.assertEqual([p["status"] for p in s["payments"][:2]], ["declined", "declined"])
        self.assertEqual(self.bal(), before)

    def test_bad_input_is_refused(self):
        for args in [("send", "Nobody", 1000), ("send", "Asha Rao", 0), ("send", "Asha Rao", -500), ("send", "Asha Rao", 1e4),
                     ("send", "Asha Rao", 100_000_01), ("cash", "Airport ATM", 12300), ("x", "y", 1000), ("shop", "Metro Mart", 1000, "nope")]:
            with self.assertRaises(BankError):
                self.b.pay(*args)

    def test_reply_uses_the_payment_the_person_named(self):
        self.b.pay("send", "Kabir Shetty", 70000, "stuck")
        self.b.answer("asha has not got my money", "pending transfer", .9, .1)
        self.assertIn("Asha Rao", self.last()["text"])
        self.assertEqual(self.last()["actions"], ["cancel"])

    def test_unsure_reading_offers_no_buttons(self):
        self.b.answer("hello", "compromised card", .2, .1)
        self.assertEqual((self.last()["unsure"], self.last()["actions"]), (True, []))

    def test_visitors_have_separate_accounts(self):
        a, b = "a" * 32, "b" * 32
        pid = self.b.pay("send", "Asha Rao", 100000, "stuck", a)
        self.assertNotEqual(self.b.state(a)["account"]["balance"], self.b.state(b)["account"]["balance"])
        with self.assertRaises(BankError):  # b can't cancel a's payment
            self.b.act("cancel", pid, b)
        self.b.answer("hello", "pending transfer", .9, .1, a)
        self.assertEqual(self.b.state(b)["messages"], [])
        self.b.reset(b)
        self.assertEqual(len(self.b.state(a)["messages"]), 2)

    def test_less_sure_reading_counts_when_the_named_payment_backs_it(self):
        self.b.pay("send", "Kabir Shetty", 50000, "blocked")
        self.b.answer("It won't let me send money to Kabir", "beneficiary not allowed", .48, .1)
        self.assertIn("Kabir Shetty", self.last()["text"])
        self.assertFalse(self.last()["unsure"])
        self.b.answer("It won't let me send money", "beneficiary not allowed", .48, .1)  # nobody named
        self.assertTrue(self.last()["unsure"])
        self.b.answer("It won't let me send money to Kabir", "beneficiary not allowed", .2, .1)  # too unsure
        self.assertTrue(self.last()["unsure"])

    # ---------- found in the logic review of 31 December 2026

    def status(self, pid):
        return next(p for p in self.b.state()["payments"] if p["id"] == pid)

    def ask(self, intent, text="what happened"):
        self.b.answer(text, intent, .9, .1)
        return self.last()

    def pass_time(self, seconds):
        self.b.db.execute("update payments set due = due - ?, created = created - ?", (seconds, seconds))
        self.b.db.execute("update account set card_due = card_due - ?", (seconds,))

    def test_no_money_is_not_blamed_on_the_payee(self):
        self.b.pay("send", "Kabir Shetty", 90_000_00)
        m = self.ask("beneficiary not allowed", "It won't let me send money to Kabir")
        self.assertIn("not enough money", m["text"])
        self.assertNotIn("Ask Kabir", m["text"])
        self.assertEqual(m["actions"], ["go_topup"])

    def test_blocked_payee_stays_blocked_until_sorted_out(self):
        pid = self.b.pay("send", "Kabir Shetty", 100000, "blocked")
        self.b.act("retry", pid)
        self.assertIn("declined", self.last()["text"])
        self.assertNotIn("resolved", self.status(pid)["tags"])
        self.assertEqual(self.status(self.b.pay("send", "Kabir Shetty", 100000, "auto"))["status"], "declined")
        self.pass_time(200)
        newest = self.b.state()["payments"][0]
        self.b.act("retry", newest["id"])
        self.assertIn("went through", self.last()["text"])

    def test_retry_waits_for_a_working_card(self):
        self.b.act("freeze")
        pid = self.b.pay("shop", "Metro Mart", 10000)
        self.assertNotIn("retry", self.status(pid)["actions"])
        self.assertEqual(self.ask("declined card payment")["actions"], ["unfreeze"])
        self.b.act("unfreeze")
        self.b.act("retry", pid)
        self.assertIn("resolved", self.status(pid)["tags"])

    def test_charged_twice_needs_money_for_both(self):
        with self.assertRaises(BankError):
            self.b.pay("shop", "Metro Mart", 3000000, "twice")
        for _ in range(60):  # by chance, it is simply never picked
            self.b.reset()
            for _ in range(4):
                pid = self.b.pay("shop", "Metro Mart", 1500000, "auto")
                self.assertGreaterEqual(self.bal(), 0)

    def test_missing_cash_is_whole_notes(self):
        for amount, missing in [(10000, 10000), (30000, 10000), (200000, 100000)]:
            before = self.bal()
            pid = self.b.pay("cash", "Airport ATM", amount, "short")
            self.b.act("claim", pid)
            self.assertEqual(before - self.bal(), amount + 2100 - missing)

    def test_swallowed_card_is_replaced_and_takes_time(self):
        self.b.pay("cash", "Airport ATM", 10000, "swallowed")
        self.assertEqual(self.ask("card swallowed")["actions"], ["replace"])
        self.b.act("replace")
        self.assertEqual(self.b.state()["account"]["card"], "arriving")
        self.assertIn("on its way", self.ask("card swallowed")["text"])
        self.assertEqual(self.last()["actions"], [])
        self.pass_time(60)
        self.assertEqual(self.b.state()["account"]["card"], "active")

    def test_stuck_payments_finish_once(self):
        before = self.bal()
        out, into = self.b.pay("send", "Meera Iyer", 100000, "stuck"), self.b.pay("topup", "Bank transfer", 300000, "stuck")
        self.assertGreater(self.b.state()["next"], 200)
        self.pass_time(300)
        for _ in range(3):
            self.assertEqual((self.status(out)["status"], self.status(into)["status"]), ("done", "done"))
        self.assertEqual(self.bal(), before - 100500 + 300000)

    def test_cancelled_payment_does_not_finish_later(self):
        before = self.bal()
        self.b.act("cancel", self.b.pay("send", "Meera Iyer", 100000, "stuck"))
        self.pass_time(300)
        self.assertEqual(self.bal(), before)

    def test_dispute_waits_for_the_shop(self):
        before = self.bal()
        pid = self.b.pay("shop", "Kyoto Paper Store (abroad)", 100000)
        self.b.act("dispute", pid)
        self.assertLess(self.bal(), before)
        self.assertIn("as soon as they agree", self.ask("Refund not showing up")["text"])
        with self.assertRaises(BankError):
            self.b.act("dispute", pid)
        self.pass_time(70)
        self.assertEqual((self.bal(), self.status(pid)["status"]), (before, "refunded"))

    def test_replies_know_what_already_happened(self):
        self.b.pay("send", "Kabir Shetty", 100000)
        self.assertIn("has arrived", self.ask("transfer not received by recipient", "kabir has not got it")["text"])
        self.assertIn("can't be cancelled", self.ask("cancel transfer", "cancel the one to kabir")["text"])
        dup = next(p for p in self.b.state()["payments"] if "dup" in p["tags"])
        self.b.act("refund", dup["id"])
        self.assertIn("already", self.ask("transaction charged twice")["text"])
        self.b.act("contactless")
        self.assertNotIn("Turn it on", self.ask("contactless not working")["text"])
        self.b.act("freeze")
        self.assertIn("already frozen", self.ask("compromised card")["text"])

    def test_auto_top_up_works_when_switched_on(self):
        self.b.pay("send", "Asha Rao", 4800000)
        self.b.act("autotopup")
        self.assertGreaterEqual(self.bal(), 200000)

    def test_buttons_on_old_replies_go_away(self):
        self.ask("pin blocked")
        first = self.last()["id"]
        self.ask("change pin")
        shown = {m["id"]: m["actions"] for m in self.b.state()["messages"]}
        self.assertEqual((shown[first], shown[self.last()["id"]]), ([], ["pin"]))

    def test_buttons_outside_the_chat_stay_out_of_it(self):
        self.assertIn("frozen", self.b.act("freeze", in_chat=False))
        self.assertEqual(self.b.state()["messages"], [])

    def test_an_older_database_still_opens(self):
        import sqlite3
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "old.db"
            db = sqlite3.connect(path)
            db.executescript("""create table account(session text primary key, balance int, card text, contactless int,
                autotopup int, virtual text, seen real);
                create table payments(id integer primary key autoincrement, session text, kind text, party text, amount int,
                fee int, status text, reason text, tags text, created real);
                create table messages(id integer primary key autoincrement, session text, role text, text text, intent text,
                sure real, seconds real, payment int, created real);""")
            db.execute("insert into account values('local', 700, 'active', 0, 0, '', ?)", (time.time(),))
            db.commit()
            db.close()
            b = Bank(path)
            self.assertEqual(b.state()["account"]["balance"], 700)
            b.pay("topup", "Bank transfer", 100000, "auto")
            b.db.close()

    def test_random_use_never_breaks_the_books(self):
        """Thousands of random steps: the balance must always equal what the ledger says, and never go negative."""
        import random
        rnd = random.Random(7)
        for _ in range(40):
            self.b.reset()
            start = self.bal() - self.worth()
            for _ in range(60):
                s = self.b.state()
                choices = [(a, p["id"]) for p in s["payments"] for a in p["actions"]] + \
                          [("dispute", p["id"]) for p in s["payments"] if p["kind"] == "shop" and p["status"] == "done"] + \
                          [(a, None) for a in ("freeze", "unfreeze", "replace", "contactless", "autotopup", "pin", "virtual")]
                step = rnd.random()
                try:
                    if step < .5:
                        kind = rnd.choice(list(PAYEES))
                        self.b.pay(kind, rnd.choice(PAYEES[kind]), rnd.choice([100, 200, 50, 5000]) * 10000 // rnd.choice([1, 1, 4]),
                                   rnd.choice(["auto"] * 3 + OUTCOMES[kind]))
                    elif step < .9:
                        self.b.act(*rnd.choice(choices))
                    else:
                        self.pass_time(rnd.choice([30, 70, 300]))
                except BankError:
                    pass
                self.assertGreaterEqual(self.bal(), 0)
                self.assertEqual(self.bal() - self.worth(), start)
                for label in rnd.sample(list(INTENTS), 2):
                    self.assertNotIn("{", self.ask(label, rnd.choice(["asha", "metro mart", "hello"]))["text"])

    def worth(self):
        """What the ledger says has gone in and out."""
        from bank import missing_cash
        total = 0
        for p in self.b.db.execute("select * from payments where session='local'"):
            if p["kind"] in ("topup", "in"):
                total += p["amount"] - p["fee"] if p["status"] == "done" else 0
            elif p["status"] in ("done", "pending"):
                total -= p["amount"] + p["fee"]
                if "claimed" in p["tags"].split():
                    total += missing_cash(p["amount"])
        return total

    def test_rupees(self):
        self.assertEqual([rupees(x) for x in (12345600, 10000000, 50)], ["₹1,23,456", "₹1,00,000", "₹0.50"])


if __name__ == "__main__":
    unittest.main()
