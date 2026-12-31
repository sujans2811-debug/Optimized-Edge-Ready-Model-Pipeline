"""Checks the simulated bank. No model needed:  python playrupee/test_bank.py"""
import sys
import unittest
from pathlib import Path

sys.path[:0] = [str(Path(__file__).resolve().parent), str(Path(__file__).resolve().parent.parent)]
import app  # noqa: E402
from bank import Bank, BankError, OUTCOMES, PAYEES, rupees  # noqa: E402
from intents import INTENTS  # noqa: E402


class BankTests(unittest.TestCase):
    def setUp(self):
        self.b = Bank(":memory:")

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
        for kind, outcome, action in [("send", "stuck", "cancel"), ("shop", "ok", "refund")]:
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

    def test_rupees(self):
        self.assertEqual([rupees(x) for x in (12345600, 10000000, 50)], ["₹1,23,456", "₹1,00,000", "₹0.50"])


if __name__ == "__main__":
    unittest.main()
