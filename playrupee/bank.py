"""The simulated bank: each visitor gets one account, one card, payments, and a help conversation.

Everything lives in one SQLite file. Each visitor's rows carry their session id, so people
who open the same link never see each other's account. Amounts are whole paise. No real
money or bank is involved anywhere.
"""
import random
import re
import sqlite3
import threading
import time
from datetime import datetime, timedelta, timezone

from intents import AFTERWARDS, INTENTS

PAYEES = {
    "send": ["Asha Rao", "Kabir Shetty", "Meera Iyer"],
    "shop": ["Filter Coffee House", "Metro Mart", "Page Turner Books", "Kyoto Paper Store (abroad)"],
    "cash": ["Jayanagar ATM", "Airport ATM"],
    "topup": ["Bank transfer", "Debit card"],
}
OUTCOMES = {
    "send": ["ok", "stuck", "fails", "blocked"],
    "shop": ["ok", "stuck", "declined", "twice"],
    "cash": ["ok", "declined", "short", "swallowed"],
    "topup": ["ok", "stuck", "fails", "reversed"],
}
STATUS_WORDS = {"done": "completed", "pending": "pending", "failed": "failed", "declined": "declined",
                "cancelled": "cancelled", "refunded": "refunded", "reversed": "taken back"}
ACTIONS_ON_PAYMENT = {"cancel", "settle", "retry", "refund", "dispute", "claim"}
MAX_AMOUNT = 100_000_00
MAX_CASH = 20_000_00
# Fees by kind and payee: a flat amount in paise plus a share of the payment. The page shows them before paying.
FEES = {"send": {p: (500, 0) for p in PAYEES["send"]},
        "shop": {p: (0, .02 if "abroad" in p else 0) for p in PAYEES["shop"]},
        "cash": {p: (2100, 0) for p in PAYEES["cash"]},
        "topup": {"Bank transfer": (0, 0), "Debit card": (0, .01)}}
# Things that take days at a real bank take a minute or so here. All in seconds.
STUCK_FOR, DISPUTE_FOR, CARD_FOR, BLOCKED_FOR = 240, 60, 45, 120
CARD_WORDS = {"frozen": "your card is frozen", "swallowed": "a cash machine has your card",
              "arriving": "your new card has not arrived yet"}
NO_MONEY = "there is not enough money in your balance"
INDIA = timezone(timedelta(hours=5, minutes=30))
# Below this the app asks again instead of answering. On the 300 test questions 0.5 holds back
# 8 wrong labels and 5 right ones, and stops it answering things that aren't about banking.
SURE = 0.5
# A less sure reading still counts when the person names a payment that really has that problem
# ("It won't let me send money to Kabir" while Kabir's transfer is blocked): the ledger backs it up.
SURE_WITH_PAYMENT = 0.3
MAX_PAYMENTS, MAX_MESSAGES = 300, 400  # per visitor, so a public link can't fill the disk
MAX_VISITORS = 3000  # after this, the visitor who has been away longest makes room
FORGET_AFTER = 14 * 86400  # visitors not seen for two weeks are removed


class BankError(Exception):
    """A problem to show to the person using the app."""


def rupees(paise):
    """12345600 -> '₹1,23,456' (Indian digit grouping)."""
    whole, part = divmod(abs(int(paise)), 100)
    s = str(whole)
    if len(s) > 3:
        head, tail = s[:-3], s[-3:]
        head = re.sub(r"(?<=\d)(?=(\d\d)+$)", ",", head)
        s = f"{head},{tail}"
    return f"₹{s}" + (f".{part:02d}" if part else "")


def when(ts):
    """'at 1:55 pm', 'yesterday at 9:10 am' or 'on 28 December'. The account is in India, so Indian time."""
    t, today = datetime.fromtimestamp(ts, INDIA), datetime.now(INDIA).date()
    clock = f"at {t.hour % 12 or 12}:{t.minute:02d} {'am' if t.hour < 12 else 'pm'}"
    days = (today - t.date()).days
    return clock if days <= 0 else f"yesterday {clock}" if days == 1 else f"on {t.day} {t:%B}"


def fee_for(kind, party, amount):
    flat, share = FEES[kind][party] if kind in FEES else (0, 0)
    return flat + round(amount * share)


def missing_cash(amount):
    """How much a faulty machine keeps back: about half, in ₹100 notes."""
    return max(10000, amount // 20000 * 10000)


class Bank:
    def __init__(self, path):
        self.lock = threading.RLock()
        self.db = sqlite3.connect(str(path), check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        self.sid = "local"
        cols = [r[1] for r in self.db.execute("pragma table_info(account)")]
        if cols and "session" not in cols:  # a database from before visitors had their own accounts
            self.db.executescript("drop table account; drop table payments; drop table messages;")
        self.db.executescript("""
            create table if not exists account(session text primary key, balance int, card text,
                contactless int, autotopup int, virtual text, seen real);
            create table if not exists payments(id integer primary key autoincrement, session text, kind text,
                party text, amount int, fee int, status text, reason text, tags text, created real);
            create table if not exists messages(id integer primary key autoincrement, session text, role text,
                text text, intent text, sure real, seconds real, payment int, created real);
            create index if not exists payments_session on payments(session);
            create index if not exists messages_session on messages(session);
        """)
        for table, col in [("payments", "due real"), ("account", "card_due real"), ("account", "good int default 0"),
                           ("account", "last_bad text default ''")]:  # added later, so older databases lack them
            if col.split()[0] not in [r[1] for r in self.db.execute(f"pragma table_info({table})")]:
                self.db.execute(f"alter table {table} add column {col}")
        self.random = random.Random()
        with self.db:
            old = [r[0] for r in self.db.execute("select session from account where seen < ?",
                                                 (time.time() - FORGET_AFTER,))]
            for sid in old:
                self._forget(sid)

    # ---------- setup

    def _forget(self, session):
        for t in ("account", "payments", "messages"):
            self.db.execute(f"delete from {t} where session=?", (session,))

    def _use(self, session):
        """Every public method starts here, inside the lock: picks the visitor, making their account if new."""
        self.sid = session
        if self.db.execute("select 1 from account where session=?", (session,)).fetchone():
            self.db.execute("update account set seen=? where session=?", (time.time(), session))
            self._catch_up()
        else:
            if self.db.execute("select count(*) from account").fetchone()[0] >= MAX_VISITORS:
                self._forget(self.db.execute("select session from account order by seen limit 1").fetchone()[0])
            self._seed()

    def _catch_up(self):
        """Finishes whatever was due by now: stuck payments, disputes, a card in the post."""
        now = time.time()
        for row in self.db.execute("select * from payments where session=? and due <= ?", (self.sid, now)).fetchall():
            p = dict(row)
            if p["status"] == "pending":
                self._complete(p)
            elif "disputed" in p["tags"].split():
                self._give_back(p)
            self._set(p["id"], due=None)
        acc = self._account()
        if acc["card"] == "arriving" and (acc["card_due"] or 0) <= now:
            self._upd("card='active', contactless=1, card_due=null")

    def _count(self, table):
        return self.db.execute(f"select count(*) from {table} where session=?", (self.sid,)).fetchone()[0]

    def reset(self, session="local"):
        with self.lock, self.db:
            self.sid = session
            self._seed()

    def _seed(self):
        self._forget(self.sid)
        self.db.execute("insert into account(session,balance,card,contactless,autotopup,virtual,seen,good,last_bad) "
                        "values(?, 4825000, 'active', 0, 0, '', ?, 0, '')", (self.sid, time.time()))
        now, hour = time.time(), 3600
        for kind, party, amount, status, tags, back in [
            ("in", "Nimbus Labs stipend", 1800000, "done", "", 74 * hour),
            ("cash", "Jayanagar ATM", 200000, "done", "", 51 * hour),
            ("shop", "Page Turner Books", 89900, "done", "", 28 * hour),
            ("shop", "Metro Mart", 64000, "done", "", 5.4 * hour),
            ("shop", "Metro Mart", 64000, "done", "dup", 5.4 * hour - 20),
            ("send", "Asha Rao", 250000, "pending", "", 2.2 * hour),
        ]:
            self._insert(kind, party, amount, fee_for(kind, party, amount), status, "", tags, now - back)

    def _insert(self, kind, party, amount, fee, status, reason="", tags="", created=None, due=None):
        if fee and "fee" not in tags.split():
            tags = f"{tags} fee".strip()
        return self.db.execute(
            "insert into payments(session,kind,party,amount,fee,status,reason,tags,created,due) "
            "values(?,?,?,?,?,?,?,?,?,?)",
            (self.sid, kind, party, amount, fee, status, reason, tags, created or time.time(), due)).lastrowid

    def _tag(self, p, *add, drop=()):
        """Changes a payment's tags, always starting from what is stored now."""
        tags = [t for t in self._payment(p["id"])["tags"].split() if t not in drop and t not in add]
        self._set(p["id"], tags=" ".join(tags + list(add)))

    def _move(self, paise):
        self._upd("balance = balance + ?", paise)

    def _upd(self, sql, *args):
        self.db.execute(f"update account set {sql} where session=?", (*args, self.sid))

    def _set(self, pid, **cols):
        self.db.execute(f"update payments set {', '.join(k + '=?' for k in cols)} where id=? and session=?",
                        (*cols.values(), pid, self.sid))

    def _account(self):
        return dict(self.db.execute("select * from account where session=?", (self.sid,)).fetchone())

    def _payment(self, pid):
        row = self.db.execute("select * from payments where id=? and session=?", (pid, self.sid)).fetchone()
        return dict(row) if row else None

    # ---------- payments

    def pay(self, kind, party, amount, outcome="ok", session="local"):
        if kind not in PAYEES or party not in PAYEES[kind]:
            raise BankError("Choose who or what this payment is for.")
        if outcome != "auto" and outcome not in OUTCOMES[kind]:
            raise BankError("Choose what should happen to the payment.")
        if isinstance(amount, bool) or not isinstance(amount, int) or amount < 100:
            raise BankError("Enter an amount of ₹1 or more.")
        if amount > MAX_AMOUNT:
            raise BankError("The most you can move at once is ₹1,00,000.")
        if kind == "cash" and amount % 10000:
            raise BankError("Cash machines pay out in multiples of ₹100.")
        if kind == "cash" and amount > MAX_CASH:
            raise BankError("Cash machines pay out at most ₹20,000 at a time.")
        with self.lock, self.db:
            self._use(session)
            if self._count("payments") >= MAX_PAYMENTS:
                raise BankError("This practice account is full. Press Reset to start again.")
            total = amount + fee_for(kind, party, amount)
            balance = self._account()["balance"]
            if outcome == "twice" and total <= balance < total * 2:
                raise BankError(f"To be charged twice you need {rupees(total * 2)} in your balance. Pay less, or top up first.")
            pid = self._attempt(kind, party, amount, outcome)
            self._auto_top_up()
            return pid

    def _attempt(self, kind, party, amount, outcome):
        """Makes the payment. What the account can't do (no card, no money, a blocked payee) comes before luck."""
        fee, acc, chance = fee_for(kind, party, amount), self._account(), outcome == "auto"
        why, tag = None, ""
        if kind in ("shop", "cash") and acc["card"] != "active":
            why, tag = CARD_WORDS[acc["card"]], "nocard"
        elif kind != "topup" and amount + fee > acc["balance"]:
            why, tag = NO_MONEY, "nomoney"
        elif kind == "send" and outcome in ("auto", "retry") and self._blocked(party):
            why, tag = "their account can't accept transfers", "blocked"
        if why:
            return self._insert(kind, party, amount, 0, "declined", why, tag)
        if chance:
            outcome = self._luck(kind, amount + fee, acc)
            self._upd("good=?, last_bad=?", *((acc["good"] + 1, acc["last_bad"]) if outcome == "ok" else (0, outcome)))
        return self._top_up(party, amount, fee, outcome) if kind == "topup" else \
            self._pay_out(kind, party, amount, fee, outcome)

    def _luck(self, kind, total, acc):
        """Problems turn up at random: one or two good payments, then a problem, never the same one twice running."""
        if acc["good"] < 1 or (acc["good"] < 2 and self.random.random() < .4):
            return "ok"
        bad = [o for o in OUTCOMES[kind] if o not in ("ok", acc["last_bad"]) and not (o == "twice" and total * 2 > acc["balance"])]
        return self.random.choice(bad)

    def _blocked(self, party):
        """A payee whose account refused a transfer keeps refusing for a while, until they have sorted it out."""
        return self.db.execute("select 1 from payments where session=? and party=? and created > ? "
                               "and (' ' || tags || ' ') like '% block-start %'",
                               (self.sid, party, time.time() - BLOCKED_FOR)).fetchone() is not None

    def _top_up(self, party, amount, fee, outcome):
        if outcome == "stuck":
            return self._insert("topup", party, amount, fee, "pending", due=time.time() + STUCK_FOR)
        if outcome == "fails":
            return self._insert("topup", party, amount, 0, "failed", "the other bank did not respond")
        if outcome == "reversed":
            return self._insert("topup", party, amount, 0, "reversed", "the other bank recalled the money")
        self._move(amount - fee)
        return self._insert("topup", party, amount, fee, "done")

    def _pay_out(self, kind, party, amount, fee, outcome):
        if outcome == "fails":
            return self._insert(kind, party, amount, 0, "failed", "the other bank did not respond")
        if outcome == "blocked":
            return self._insert(kind, party, amount, 0, "declined", "their account can't accept transfers", "blocked block-start")
        if outcome == "declined":
            why = "the shop's terminal refused the card" if kind == "shop" else "the machine refused the card"
            return self._insert(kind, party, amount, 0, "declined", why)
        if outcome == "swallowed":
            self._upd("card='swallowed'")
            return self._insert(kind, party, amount, 0, "declined", "the machine kept your card", "swallowed")
        self._move(-(amount + fee) * (2 if outcome == "twice" else 1))
        stuck = outcome == "stuck"
        pid = self._insert(kind, party, amount, fee, "pending" if stuck else "done", tags="short" if outcome == "short" else "",
                           due=time.time() + STUCK_FOR if stuck else None)
        if outcome == "twice":
            pid = self._insert(kind, party, amount, fee, "done", tags="dup")
        return pid

    def _auto_top_up(self):
        acc = self._account()
        if acc["autotopup"] and acc["balance"] < 50000:
            self._move(200000)
            self._insert("topup", "Bank transfer", 200000, 0, "done", tags="auto")

    def _complete(self, p):
        if p["kind"] in ("topup", "in"):
            self._move(p["amount"] - p["fee"])
        self._set(p["id"], status="done", due=None)

    def _give_back(self, p):
        self._move(p["amount"] + p["fee"])
        self._set(p["id"], status="refunded", due=None)
        self._tag(p, drop=("dup", "disputed"))

    # ---------- buttons

    def allowed(self, action, p, acc):
        """Is this button useful right now?"""
        if action in ACTIONS_ON_PAYMENT:
            if not p:
                return False
            tags = p["tags"].split()
            return {
                "cancel": p["status"] == "pending" and p["kind"] in ("send", "shop", "cash"),
                "settle": p["status"] == "pending",
                "retry": p["status"] in ("failed", "declined", "reversed") and not {"retried", "resolved"} & set(tags)
                         and (p["kind"] not in ("shop", "cash") or acc["card"] == "active")
                         and (p["kind"] == "topup" or p["amount"] + fee_for(p["kind"], p["party"], p["amount"]) <= acc["balance"]),
                "refund": p["status"] == "done" and "dup" in tags,
                "dispute": p["status"] == "done" and p["kind"] == "shop" and not {"dup", "disputed"} & set(tags),
                "claim": "short" in tags,
            }[action]
        return {
            "freeze": acc["card"] == "active",
            "unfreeze": acc["card"] == "frozen",
            "replace": acc["card"] != "arriving",
            "virtual": True, "pin": acc["card"] == "active", "go_topup": True,
            "contactless": acc["card"] == "active" and not acc["contactless"],
            "autotopup": True,
        }.get(action, False)

    def act(self, action, pid=None, session="local", in_chat=True):
        """Presses a button. Returns what happened; it joins the conversation only if pressed there."""
        with self.lock, self.db:
            self._use(session)
            acc, p = self._account(), self._payment(pid) if pid else None
            if action == "go_topup" or not self.allowed(action, p, acc):
                raise BankError("That is no longer possible. The payment or card has already changed.")
            text = getattr(self, f"_do_{action}")(p, acc)
            self._auto_top_up()
            if in_chat:
                self._say("app", text, payment=pid if action in ACTIONS_ON_PAYMENT else None)
            return text

    def _do_cancel(self, p, acc):
        self._move(p["amount"] + p["fee"])
        self._set(p["id"], status="cancelled", due=None)
        return f"Cancelled. {rupees(p['amount'] + p['fee'])} is back in your balance."

    def _do_settle(self, p, acc):
        self._complete(p)
        if p["kind"] in ("topup", "in"):
            return f"Checked with the other bank. {rupees(p['amount'] - p['fee'])} is now in your balance."
        return f"Checked with the other bank. {rupees(p['amount'])} has now reached {p['party']}."

    def _do_retry(self, p, acc):
        self._tag(p, "retried")
        q = self._payment(self._attempt(p["kind"], p["party"], p["amount"], "retry"))
        if q["status"] == "done":
            for row in self.db.execute("select * from payments where session=? and kind=? and party=? and amount=?",
                                       (self.sid, p["kind"], p["party"], p["amount"])).fetchall():
                if "retried" in row["tags"].split():  # this one and any earlier tries
                    self._tag(row, "resolved")
            return f"Tried again, and it went through. {rupees(p['amount'])}, {p['party']}."
        return f"Tried again, but it was declined: {q['reason']}. {self._advice(q)}"

    def _do_refund(self, p, acc):
        self._give_back(p)
        return f"Refunded. {rupees(p['amount'] + p['fee'])} from {p['party']} is back in your balance."

    def _do_dispute(self, p, acc):
        self._set(p["id"], due=time.time() + DISPUTE_FOR)
        self._tag(p, "disputed")
        return (f"{p['party']} has been asked to return {rupees(p['amount'] + p['fee'])}. Shops usually take a few days. "
                "In this simulator it takes about a minute.")

    def _do_claim(self, p, acc):
        missing = missing_cash(p["amount"])
        self._move(missing)
        self._tag(p, "claimed", drop=("short",))
        return f"Claim accepted. The missing {rupees(missing)} is in your balance."

    def _do_freeze(self, p, acc):
        self._upd("card='frozen'")
        return "Card frozen. New card payments and withdrawals will be declined."

    def _do_unfreeze(self, p, acc):
        self._upd("card='active'")
        return "Card unfrozen. It is ready to use."

    def _do_replace(self, p, acc):
        self._upd("card='arriving', card_due=?", time.time() + CARD_FOR)
        for row in self.db.execute("select * from payments where session=?", (self.sid,)).fetchall():
            if "swallowed" in row["tags"].split():
                self._tag(row, "resolved")
        return ("New card ordered. The old one has stopped working. A real card takes about 5 working days. "
                "In this simulator it arrives in under a minute.")

    def _do_virtual(self, p, acc):
        n = f"{time.time_ns() // 1000 % 10000:04d}"
        self._upd("virtual=?", n)
        return f"Virtual card ready. Its number ends in {n}."

    def _do_pin(self, p, acc):
        return "PIN reset. The card is unblocked and the old PIN no longer works."

    def _do_contactless(self, p, acc):
        self._upd("contactless=1")
        return "Contactless is on."

    def _do_autotopup(self, p, acc):
        self._upd("autotopup = 1 - autotopup")
        return ("Automatic top up is off." if acc["autotopup"] else
                "Automatic top up is on. ₹2,000 is added whenever a payment takes you below ₹500.")

    # ---------- help conversation

    def _say(self, role, text, intent=None, sure=None, seconds=None, payment=None):
        self.db.execute("insert into messages(session,role,text,intent,sure,seconds,payment,created) "
                        "values(?,?,?,?,?,?,?,?)", (self.sid, role, text, intent, sure, seconds, payment, time.time()))

    def _find(self, specs, question):
        """Newest payment matching the first spec that has any. One the person named wins.

        Returns (payment or None, whether the person named it). Problems already put right are
        skipped unless a spec asks for them with #resolved.
        """
        rows = [dict(r) for r in self.db.execute("select * from payments where session=? order by id desc",
                                                 (self.sid,))]
        words = set(re.findall(r"[a-z]+", question.lower()))
        numbers = {n.replace(",", "") for n in re.findall(r"\d[\d,]*", question)}

        def named(p):
            party = set(re.findall(r"[a-z]{4,}", p["party"].lower())) - {"bank", "transfer", "debit", "card", "abroad"}
            return bool(party & words) * 2 + (str(p["amount"] // 100) in numbers)

        hits = []
        for spec in specs:
            head, _, tag = spec.partition("#")
            kind, status = head.split(":")
            for p in rows:
                tags = p["tags"].split()
                if p["kind"] == kind and p["status"] == status and (tag in tags if tag else True) \
                        and (tag == "resolved" or "resolved" not in tags):
                    hits.append(p)
        best = max(hits, key=named, default=None)  # max keeps the first of equals
        return best, bool(best and named(best))

    @staticmethod
    def _advice(p):
        """What to do about a payment that did not go through, by its actual cause."""
        tags = p["tags"].split()
        if "nomoney" in tags or p["reason"] == NO_MONEY:
            return "Top up first, or choose a smaller amount."
        if "blocked" in tags:
            return f"Ask {p['party']} to check their account, then try again in a couple of minutes."
        if "swallowed" in tags or "cash machine has" in p["reason"]:
            return "Order a new card."
        if "frozen" in p["reason"]:
            return "Unfreeze the card, then try again."
        if "not arrived" in p["reason"]:
            return "Try again once it arrives."
        if p["kind"] == "cash":
            return "Try again, or use another machine."
        return "This usually clears quickly, so try again."

    def _facts(self, acc, p):
        """Everything a reply in intents.py can mention."""
        card, virtual = acc["card"], acc["virtual"]
        f = {
            "card_note": {"active": "Your card is active and ready to use.",
                          "frozen": "Your card is frozen. Unfreeze it to use it again.",
                          "swallowed": "A cash machine has your card. Order a new one.",
                          "arriving": "Your new card is on its way. It works as soon as it arrives."}[card],
            "broken_note": {"active": "Your card is active and ready to use. If it is damaged, order a new one.",
                            "frozen": "Your card is frozen, so it won't work until you unfreeze it.",
                            "swallowed": "A cash machine has your card. Order a new one.",
                            "arriving": "Your old card has stopped working. The new one is on its way."}[card],
            "safe_note": {"active": "Freeze the card first so nobody can use it. Then order a new one.",
                          "frozen": "Your card is already frozen, so nobody can use it. Order a new one when you are ready.",
                          "swallowed": "A cash machine has your card and it no longer works. Order a new one.",
                          "arriving": "Your old card has stopped working, so nobody can use it. The new one is on its way."}[card],
            "order_note": ("A new card is already on its way." if card == "arriving" else
                           "A new card is free and takes about 5 working days. The old one stops working when you order."),
            "contactless_note": ("Contactless is on. Hold the card flat on the reader for a second or two." if acc["contactless"]
                                 else "Contactless is off. Turn it on, then tap again.") if card == "active" else
                                "Contactless needs a working card. " + {"frozen": "Yours is frozen.",
                                "swallowed": "A cash machine has yours.", "arriving": "Yours is on its way."}[card],
            "pin_note": ("A new PIN unblocks the card straight away, and the old one stops working." if card == "active" else
                         "You can set a PIN once you have a working card. " + CARD_WORDS[card][0].upper() + CARD_WORDS[card][1:] + "."),
            "virtual_note": (f"Your virtual card ends in {virtual}. A fresh number fixes most problems." if virtual
                             else "You don't have a virtual card yet. You can make one now."),
            "autotopup": "on" if acc["autotopup"] else "off",
        }
        if p:
            source = {"Bank transfer": "your bank", "Debit card": "your debit card"}
            f.update(party=source.get(p["party"], p["party"]) if p["kind"] == "topup" else p["party"],
                     amount=rupees(p["amount"]), fee=rupees(p["fee"]), when=when(p["created"]), reason=p["reason"],
                     status=STATUS_WORDS[p["status"]], advice=self._advice(p) if p["reason"] else "",
                     went="did not go through" if p["status"] == "failed" else "was declined",
                     paid_out=rupees(p["amount"] - missing_cash(p["amount"])), missing=rupees(missing_cash(p["amount"])),
                     refund=rupees(p["amount"] + p["fee"]))
        return f

    def answer(self, question, intent, sure, seconds, session="local"):
        """Store the question and the app's reply to the label the model picked."""
        _, specs, yes, no, _, _ = INTENTS[intent]
        with self.lock, self.db:
            self._use(session)
            if self._count("messages") >= MAX_MESSAGES:
                raise BankError("This practice conversation is full. Press Reset to start again.")
            p, named = self._find(specs, question)
            if sure is not None and sure < SURE and not (named and sure >= SURE_WITH_PAYMENT):
                self._say("you", question)
                self._say("app", "I'm not sure what you need. Say which payment or card it is about, and what went wrong.",
                          intent, sure, seconds)
                return
            text = yes if p else no
            # The problem may have been dealt with already, or the payment they name may have another status.
            later = [(*self._find([spec], question), reply) for spec, reply in AFTERWARDS.get(intent, [])]
            q, q_named, reply = max((x for x in later if x[0]), key=lambda x: (x[1], x[0]["id"]), default=(None, False, None))
            if q and (not p or (q_named and not named)):
                p, text = q, reply
            self._say("you", question)
            self._say("app", text.format(**self._facts(self._account(), p)).strip(), intent, sure, seconds, p["id"] if p else None)

    # ---------- what the page shows

    def state(self, session="local"):
        with self.lock, self.db:
            self._use(session)
            acc = self._account()
            payments = [dict(r) for r in self.db.execute(
                "select * from payments where session=? order by id desc limit 60", (self.sid,))]
            messages = [dict(r) for r in self.db.execute(
                "select * from messages where session=? order by id desc limit 60", (self.sid,))][::-1]
            by_id = {p["id"]: p for p in payments}
            now = time.time()
            for p in payments:
                p["tags"] = p["tags"] or ""
                p["actions"] = [a for a in ("settle", "cancel", "retry", "refund", "claim") if self.allowed(a, p, acc)]
                if "short" in p["tags"].split() or "claimed" in p["tags"].split():
                    p["missing"] = missing_cash(p["amount"])
            latest = max((m["id"] for m in messages if m["intent"]), default=None)
            for m in messages:
                m["unsure"] = m["sure"] is not None and m["sure"] < SURE and m["text"].startswith("I'm not sure")
                m["actions"], m["scenario"] = [], None
                if m["intent"]:
                    topic, _, _, _, acts, scenario = INTENTS[m["intent"]]
                    m["topic"], p = topic, by_id.get(m["payment"])
                    if m["unsure"]:
                        continue
                    m["actions"] = [a for a in acts if self._offer(a, m["id"] == latest, p, acc)]
                    if not m["payment"] and m["id"] == latest:
                        m["scenario"] = scenario
            dues = [p["due"] for p in payments if p["due"]] + ([acc["card_due"]] if acc["card_due"] else [])
            for k in ("session", "seen", "good", "last_bad", "card_due"):
                acc.pop(k)
            return {"account": acc, "payments": payments, "messages": messages,
                    "next": max(1, round(min(dues) - now, 1)) if dues else None}

    def _offer(self, action, latest, p, acc):
        """Buttons under a reply. Ones about the card or account only show under the newest reply."""
        if not self.allowed(action, p, acc) or (action not in ACTIONS_ON_PAYMENT and not latest):
            return False
        if p and p["status"] == "declined":  # only the button that fixes this payment's own problem
            if action == "go_topup":
                return p["reason"] == NO_MONEY and p["amount"] > acc["balance"]
            if action == "replace":
                return acc["card"] == "swallowed"
        return True
