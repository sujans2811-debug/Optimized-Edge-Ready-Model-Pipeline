"""The simulated bank: each visitor gets one account, one card, payments, and a help conversation.

Everything lives in one SQLite file. Each visitor's rows carry their session id, so people
who open the same link never see each other's account. Amounts are whole paise. No real
money or bank is involved anywhere.
"""
import re
import sqlite3
import threading
import time
from pathlib import Path

from intents import INTENTS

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
ACTIONS_ON_PAYMENT = {"cancel", "settle", "retry", "refund", "claim"}
MAX_AMOUNT = 100_000_00
# Below this the app asks again instead of answering. On the 300 test questions 0.5 holds back
# 8 wrong labels and 5 right ones, and stops it answering things that aren't about banking.
SURE = 0.5
# A less sure reading still counts when the person names a payment that really has that problem
# ("It won't let me send money to Kabir" while Kabir's transfer is blocked): the ledger backs it up.
SURE_WITH_PAYMENT = 0.3
MAX_PAYMENTS, MAX_MESSAGES = 300, 400  # per visitor, so a public link can't fill the disk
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


def ago(ts):
    s = max(0, time.time() - ts)
    if s < 90:
        return "just now"
    if s < 3600:
        return f"{round(s / 60)} minutes ago"
    if s < 7200:
        return "an hour ago"
    if s < 86400:
        return f"{int(s // 3600)} hours ago"
    days = int(s // 86400)
    return "yesterday" if days == 1 else f"{days} days ago"


def fee_for(kind, party, amount):
    if kind == "send":
        return 500
    if kind == "cash":
        return 2100
    if kind == "shop" and "abroad" in party:
        return round(amount * 0.02)
    if kind == "topup" and party == "Debit card":
        return round(amount * 0.01)
    return 0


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
        with self.db:
            old = [r[0] for r in self.db.execute("select session from account where seen < ?",
                                                 (time.time() - FORGET_AFTER,))]
            for sid in old:
                for t in ("account", "payments", "messages"):
                    self.db.execute(f"delete from {t} where session=?", (sid,))

    # ---------- setup

    def _use(self, session):
        """Every public method starts here, inside the lock: picks the visitor, making their account if new."""
        self.sid = session
        if self.db.execute("select 1 from account where session=?", (session,)).fetchone():
            self.db.execute("update account set seen=? where session=?", (time.time(), session))
        else:
            self._seed()

    def _count(self, table):
        return self.db.execute(f"select count(*) from {table} where session=?", (self.sid,)).fetchone()[0]

    def reset(self, session="local"):
        with self.lock, self.db:
            self.sid = session
            self._seed()

    def _seed(self):
        for t in ("account", "payments", "messages"):
            self.db.execute(f"delete from {t} where session=?", (self.sid,))
        self.db.execute("insert into account values(?, 4825000, 'active', 0, 0, '', ?)", (self.sid, time.time()))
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

    def _insert(self, kind, party, amount, fee, status, reason="", tags="", created=None):
        if fee and "fee" not in tags.split():
            tags = f"{tags} fee".strip()
        return self.db.execute(
            "insert into payments(session,kind,party,amount,fee,status,reason,tags,created) values(?,?,?,?,?,?,?,?,?)",
            (self.sid, kind, party, amount, fee, status, reason, tags, created or time.time())).lastrowid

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
        if outcome not in OUTCOMES[kind]:
            raise BankError("Choose what should happen to the payment.")
        if isinstance(amount, bool) or not isinstance(amount, int) or amount < 100:
            raise BankError("Enter an amount of ₹1 or more.")
        if amount > MAX_AMOUNT:
            raise BankError("The most you can move at once is ₹1,00,000.")
        if kind == "cash" and amount % 10000:
            raise BankError("Cash machines pay out in multiples of ₹100.")
        fee = fee_for(kind, party, amount)
        with self.lock, self.db:
            self._use(session)
            if self._count("payments") >= MAX_PAYMENTS:
                raise BankError("This practice account is full. Press Reset to start again.")
            acc = self._account()
            if kind == "topup":
                pid = self._top_up(party, amount, fee, outcome)
            else:
                pid = self._pay_out(acc, kind, party, amount, fee, outcome)
                self._auto_top_up()
            return pid

    def _top_up(self, party, amount, fee, outcome):
        if outcome == "stuck":
            return self._insert("topup", party, amount, fee, "pending")
        if outcome == "fails":
            return self._insert("topup", party, amount, 0, "failed", "the other bank did not respond")
        if outcome == "reversed":
            return self._insert("topup", party, amount, 0, "reversed", "the other bank recalled the money")
        self._move(amount - fee)
        return self._insert("topup", party, amount, fee, "done")

    def _pay_out(self, acc, kind, party, amount, fee, outcome):
        card_used = kind in ("shop", "cash")
        copies = 2 if outcome == "twice" else 1
        if card_used and acc["card"] != "active":
            return self._insert(kind, party, amount, 0, "declined", f"your card is {acc['card']}")
        if (amount + fee) * copies > acc["balance"]:
            return self._insert(kind, party, amount, 0, "declined", "there is not enough money in your balance")
        if outcome == "fails":
            return self._insert(kind, party, amount, 0, "failed", "the other bank did not respond")
        if outcome == "blocked":
            return self._insert(kind, party, amount, 0, "declined", "their account can't accept transfers")
        if outcome == "declined":
            why = "the shop's terminal refused the card" if kind == "shop" else "the machine refused the card"
            return self._insert(kind, party, amount, 0, "declined", why)
        if outcome == "swallowed":
            self._upd("card='swallowed'")
            return self._insert(kind, party, amount, 0, "declined", "the machine kept your card", "swallowed")
        self._move(-(amount + fee) * copies)
        status = "pending" if outcome == "stuck" else "done"
        pid = self._insert(kind, party, amount, fee, status, tags="short" if outcome == "short" else "")
        if outcome == "twice":
            pid = self._insert(kind, party, amount, fee, "done", tags="dup")
        return pid

    def _auto_top_up(self):
        acc = self._account()
        if acc["autotopup"] and acc["balance"] < 50000:
            self._move(200000)
            self._insert("topup", "Bank transfer", 200000, 0, "done", tags="auto")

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
                "retry": p["status"] in ("failed", "declined", "reversed") and "retried" not in tags,
                "refund": p["status"] == "done" and p["kind"] == "shop",
                "claim": "short" in tags,
            }[action]
        return {
            "freeze": acc["card"] == "active",
            "unfreeze": acc["card"] == "frozen",
            "replace": True, "virtual": True, "pin": True, "go_topup": True,
            "contactless": not acc["contactless"],
            "autotopup": True,
        }.get(action, False)

    def act(self, action, pid=None, session="local"):
        with self.lock, self.db:
            self._use(session)
            acc, p = self._account(), self._payment(pid) if pid else None
            if action == "go_topup" or not self.allowed(action, p, acc):
                raise BankError("That is no longer possible. The payment or card has already changed.")
            text = getattr(self, f"_do_{action}")(p, acc)
            self._say("app", text, payment=pid if action in ACTIONS_ON_PAYMENT else None)

    def _do_cancel(self, p, acc):
        self._move(p["amount"] + p["fee"])
        self._set(p["id"], status="cancelled")
        return f"Cancelled. {rupees(p['amount'] + p['fee'])} is back in your balance."

    def _do_settle(self, p, acc):
        if p["kind"] in ("topup", "in"):
            self._move(p["amount"] - p["fee"])
        self._set(p["id"], status="done")
        return f"{rupees(p['amount'])} with {p['party']} has now completed."

    def _do_retry(self, p, acc):
        self._set(p["id"], tags=f"{p['tags']} retried".strip())
        fee = fee_for(p["kind"], p["party"], p["amount"])
        if p["kind"] == "topup":
            new = self._top_up(p["party"], p["amount"], fee, "ok")
        else:
            new = self._pay_out(acc, p["kind"], p["party"], p["amount"], fee, "ok")
        q = self._payment(new)
        if q["status"] == "done":
            return f"Tried again, and it went through. {rupees(p['amount'])}, {p['party']}."
        return f"Tried again, but it was declined: {q['reason']}."

    def _do_refund(self, p, acc):
        self._move(p["amount"] + p["fee"])
        self._set(p["id"], status="refunded", tags=p["tags"].replace("dup", "").strip())
        return f"Refunded. {rupees(p['amount'] + p['fee'])} from {p['party']} is back in your balance."

    def _do_claim(self, p, acc):
        missing = p["amount"] // 2
        self._move(missing)
        self._set(p["id"], tags=p["tags"].replace("short", "claimed"))
        return f"Claim accepted. The missing {rupees(missing)} is in your balance."

    def _do_freeze(self, p, acc):
        self._upd("card='frozen'")
        return "Card frozen. New card payments and withdrawals will be declined."

    def _do_unfreeze(self, p, acc):
        self._upd("card='active'")
        return "Card unfrozen. It is ready to use."

    def _do_replace(self, p, acc):
        self._upd("card='active', contactless=1")
        return "New card ordered. The old card has stopped working. The simulator skips the 5 day wait, so the new one is ready."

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
        """Newest payment matching the first spec that has any. One the person named wins."""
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
            found = [p for p in rows if p["kind"] == kind and p["status"] == status
                     and (not tag or tag in p["tags"].split())]
            hits.append(found)
        best = max((p for h in hits for p in h), key=named, default=None)
        self._named = bool(best and named(best))
        if self._named:
            return best
        return next((h[0] for h in hits if h), None)

    def answer(self, question, intent, sure, seconds, session="local"):
        """Store the question and the app's reply to the label the model picked."""
        _, specs, yes, no, _, _ = INTENTS[intent]
        with self.lock, self.db:
            self._use(session)
            if self._count("messages") >= MAX_MESSAGES:
                raise BankError("This practice conversation is full. Press Reset to start again.")
            p = self._find(specs, question) if sure is not None and sure < SURE else None
            backed = p is not None and self._named and sure >= SURE_WITH_PAYMENT
            if sure is not None and sure < SURE and not backed:
                self._say("you", question)
                self._say("app", "I'm not sure what you need. Say which payment or card it is about, and what went wrong.",
                          intent, sure, seconds)
                return
            acc = self._account()
            p = self._find(specs, question)
            facts = {"card": acc["card"], "contactless": "on" if acc["contactless"] else "off",
                     "autotopup": "on" if acc["autotopup"] else "off",
                     "virtual": f"ends in {acc['virtual']}" if acc["virtual"] else "you don't have one yet"}
            if p:
                facts.update(party=p["party"], amount=rupees(p["amount"]), fee=rupees(p["fee"]), when=ago(p["created"]),
                             reason=p["reason"], status=STATUS_WORDS[p["status"]])
            text = (yes if p else no).format(**facts)
            self._say("you", question)
            self._say("app", text, intent, sure, seconds, p["id"] if p else None)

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
            for p in payments:
                p["tags"] = p["tags"] or ""
                p["when"] = ago(p["created"])
                p["actions"] = [a for a in ("settle", "cancel", "retry", "refund", "claim") if self.allowed(a, p, acc)]
            for m in messages:
                m["unsure"] = m["sure"] is not None and m["sure"] < SURE and m["text"].startswith("I'm not sure")
                m["actions"], m["scenario"] = [], None
                if m["intent"]:
                    topic, _, _, _, acts, scenario = INTENTS[m["intent"]]
                    m["topic"] = topic
                    m["actions"] = [a for a in acts if self.allowed(a, by_id.get(m["payment"]), acc)]
                    if m["unsure"]:
                        m["actions"] = []
                    elif not m["payment"]:
                        m["scenario"] = scenario
            return {"account": acc, "payments": payments, "messages": messages}
