"""What Playrupee does for each of the 77 intents the model can return.

The model only picks the label. Everything below (which payment to look for, what
to say, which buttons to offer) is ordinary app logic.

Each entry: label: (look for, reply if found, reply if not found, buttons, scenario)
  look for   list of "kind:status" or "kind:status#tag"; first match in the ledger wins
  buttons    action names handled by bank.py
  scenario   (kind, outcome) the simulator can set up so the reply has something to find
Replies can use {party} {amount} {fee} {when} {reason} {advice} and more: see _facts in bank.py.
{when} reads "at 1:55 pm", "yesterday at 9:10 am" or "on 28 December".

AFTERWARDS, at the end, holds replies for problems that have already been dealt with.
"""

T, P, C, U = "send", "shop", "cash", "topup"

FEES = ("Transfers cost ₹5. Cash machines cost ₹21. Topping up by debit card costs 1%, "
        "by bank transfer it is free. Card payments abroad cost 2%. Card payments in India are free.")

TOPICS = {
    "Transfers": {
        "pending transfer": ([f"{T}:pending"], "Your {amount} transfer to {party}, sent {when}, is still on its way. You can cancel it while it is pending.",
                             "None of your transfers are pending right now.", ["cancel"], (T, "stuck")),
        "transfer not received by recipient": ([f"{T}:pending"], "Your {amount} transfer to {party}, sent {when}, has not arrived yet. It is still pending, so you can wait or cancel it.",
                                               "I can't find a transfer that is still on its way.", ["cancel"], (T, "stuck")),
        "transfer timing": ([f"{T}:pending"], "Most transfers land in seconds. Your {amount} to {party} is taking longer and is still pending.",
                            "Most transfers land in seconds. A stuck one can take up to 2 working days.", ["cancel"], None),
        "cancel transfer": ([f"{T}:pending"], "Your {amount} transfer to {party} is still pending, so you can cancel it. The money and the fee come back to your balance.",
                            "Only pending transfers can be cancelled, and you have none.", ["cancel"], (T, "stuck")),
        "failed transfer": ([f"{T}:failed", f"{T}:declined"], "Your {amount} transfer to {party} {went}: {reason}. Nothing left your balance. {advice}",
                            "None of your transfers have failed.", ["retry", "unfreeze", "replace", "go_topup"], (T, "fails")),
        "declined transfer": ([f"{T}:declined", f"{T}:failed"], "Your {amount} transfer to {party} {went}: {reason}. Nothing left your balance. {advice}",
                              "None of your transfers were declined.", ["retry", "unfreeze", "replace", "go_topup"], (T, "blocked")),
        "beneficiary not allowed": ([f"{T}:declined#blocked", f"{T}:declined", f"{T}:failed"], "Your {amount} transfer to {party} {went}: {reason}. Nothing left your balance. {advice}",
                                    "None of your payees are blocked.", ["retry", "unfreeze", "replace", "go_topup"], (T, "blocked")),
        "transfer fee charged": ([f"{T}:done#fee", f"{T}:pending#fee"], "Your {amount} transfer to {party} cost {fee}. Every transfer costs ₹5.",
                                 "Every transfer costs ₹5. You have not paid that fee yet.", [], None),
        "transfer into account": (["in:done"], "Share your Playrupee account number and the money arrives here. The last one was {amount} from {party}, received {when}.",
                                  "Share your Playrupee account number and the money arrives here.", [], None),
        "receiving money": (["in:done"], "Money sent to you is added straight away. The last one was {amount} from {party}, received {when}.",
                            "Money sent to you is added straight away.", [], None),
        "balance not updated after bank transfer": ([f"{U}:pending", "in:pending"], "{amount} from {party} is still pending, so it is not in your balance yet.",
                                                    "Your balance is up to date. No incoming money is pending.", ["settle"], (U, "stuck")),
    },
    "Card payments": {
        "pending card payment": ([f"{P}:pending"], "{amount} at {party} is held while the shop confirms it. It either completes or returns to your balance.",
                                 "None of your card payments are pending.", ["cancel"], (P, "stuck")),
        "declined card payment": ([f"{P}:declined"], "{amount} at {party} {went}: {reason}. Nothing left your balance. {advice}",
                                  "None of your card payments were declined.", ["retry", "unfreeze", "replace", "go_topup"], (P, "declined")),
        "transaction charged twice": ([f"{P}:done#dup"], "{party} charged {amount} twice, {when}. You can take the second charge back.",
                                      "I can't find two matching charges in your activity.", ["refund"], (P, "twice")),
        "card payment not recognised": ([f"{P}:done", f"{P}:pending"], "Your latest card payment is {amount} at {party}, {when}. If that wasn't you, freeze the card and dispute the payment.",
                                        "There are no card payments in your activity.", ["freeze", "refund", "dispute"], None),
        "direct debit payment not recognised": ([f"{P}:done"], "You have no direct debits set up. The closest payment is {amount} at {party}, {when}. Dispute it if it wasn't you.",
                                                "You have no direct debits set up.", ["refund", "dispute"], None),
        "card payment fee charged": ([f"{P}:done#fee"], "{amount} at {party} included {fee}, because the shop is abroad.",
                                     "Card payments in India are free. Shops abroad cost 2%.", [], None),
        "card payment wrong exchange rate": ([f"{P}:done#fee"], "{amount} at {party} used the rate at the moment you paid, plus a 2% fee of {fee}.",
                                             "You have no card payments abroad. They use the live rate plus 2%.", [], None),
        "extra charge on statement": ([f"{P}:done#fee", f"{C}:done#fee", f"{T}:done#fee"], "The extra {fee} belongs to your {amount} payment to {party}, {when}.", FEES, [], None),
        "request refund": ([f"{P}:done#dup", f"{P}:done"], "You paid {party} {amount} {when}. You can ask for {refund} back.",
                           "You have no completed card payments to refund.", ["refund", "dispute"], None),
        "Refund not showing up": ([f"{P}:done#disputed"], "{party} has been asked to return {refund}. It joins your balance as soon as they agree.",
                                  "No refunds have been requested yet.", [], None),
        "reverted card payment?": ([f"{P}:refunded", f"{P}:cancelled", f"{P}:declined"], "{amount} at {party}, {when}, was {status}. That money is in your balance.",
                                   "None of your card payments were reversed.", [], (P, "declined")),
        "card acceptance": ([], "", "Your card works at any shop that takes cards, in India and abroad.", [], None),
        "contactless not working": ([], "", "{contactless_note}", ["contactless", "unfreeze"], None),
        "apple pay or google pay": ([], "", "Add your card to your phone's wallet with its number and expiry date. The simulator has no wallet to link to.", [], None),
    },
    "Cash": {
        "cash withdrawal charge": ([f"{C}:done#fee"], "Taking {amount} from {party} cost {fee}. Every cash machine costs ₹21.",
                                   "Every cash withdrawal costs ₹21.", [], None),
        "declined cash withdrawal": ([f"{C}:declined"], "{amount} from {party} {went}: {reason}. Nothing left your balance. {advice}",
                                     "None of your withdrawals were declined.", ["retry", "unfreeze", "replace", "go_topup"], (C, "declined")),
        "pending cash withdrawal": ([f"{C}:pending"], "Your {amount} withdrawal at {party} is still pending.",
                                    "None of your withdrawals are pending.", ["cancel"], None),
        "wrong amount of cash received": ([f"{C}:done#short"], "{party} recorded {amount} but paid out {paid_out}. You can claim the missing {missing}.",
                                          "All your withdrawals match what the machines recorded.", ["claim"], (C, "short")),
        "cash withdrawal not recognised": ([f"{C}:done"], "Your last withdrawal is {amount} at {party}, {when}. If that wasn't you, freeze the card now.",
                                           "There are no cash withdrawals in your activity.", ["freeze"], None),
        "card swallowed": ([f"{C}:declined#swallowed"], "{party} kept your card {when}. Order a new one and the old card stops working.",
                           "No machine has kept your card.", ["replace"], (C, "swallowed")),
        "atm support": ([], "", "Your card works at any cash machine. Each withdrawal costs ₹21.", [], None),
        "wrong exchange rate for cash withdrawal": ([f"{C}:done"], "Your {amount} withdrawal at {party} was in rupees, so no exchange rate was used.",
                                                    "Withdrawals abroad use the live rate. You have not made any.", [], None),
    },
    "Top ups": {
        "pending top up": ([f"{U}:pending"], "Your {amount} top up from {party} is still pending. It joins your balance once it clears.",
                           "None of your top ups are pending.", ["settle"], (U, "stuck")),
        "top up failed": ([f"{U}:failed"], "Your {amount} top up from {party} failed: {reason}. You were not charged.",
                          "None of your top ups have failed.", ["retry"], (U, "fails")),
        "top up reverted": ([f"{U}:reversed"], "Your {amount} top up was taken back: {reason}. Try again from another source.",
                            "None of your top ups were taken back.", ["retry"], (U, "reversed")),
        "top up by card charge": ([f"{U}:done#fee"], "Topping up {amount} by debit card cost {fee}, which is 1%.",
                                  "Topping up by debit card costs 1%. By bank transfer it is free.", [], None),
        "top up by bank transfer charge": ([], "", "Topping up by bank transfer is free.", [], None),
        "top up by cash or cheque": ([], "", "Playrupee doesn't take cash or cheques. Top up by bank transfer or debit card.", ["go_topup"], None),
        "topping up by card": ([], "", "Choose Top up, then Debit card. It costs 1% and lands straight away.", ["go_topup"], None),
        "top up limits": ([], "", "You can add up to ₹1,00,000 at a time.", ["go_topup"], None),
        "automatic top up": ([], "", "Automatic top up is {autotopup}. When it is on, ₹2,000 is added whenever your balance drops below ₹500.", ["autotopup"], None),
        "verify top up": ([f"{U}:pending", f"{U}:done"], "Your latest top up is {amount} from {party}, {when}. Its status is: {status}.",
                          "There are no top ups to check.", ["settle"], None),
        "balance not updated after cheque or cash deposit": ([], "", "Playrupee doesn't take cash or cheques, so no deposit is waiting. Top up by bank transfer or debit card.", ["go_topup"], None),
    },
    "Cards": {
        "lost or stolen card": ([], "", "{safe_note}", ["freeze", "replace"], None),
        "compromised card": ([], "", "{safe_note}", ["freeze", "replace"], None),
        "card not working": ([], "", "{broken_note}", ["unfreeze", "replace"], None),
        "activate my card": ([], "", "{card_note}", ["unfreeze", "replace"], None),
        "card arrival": ([], "", "New cards take about 5 working days. {card_note}", ["unfreeze"], None),
        "card delivery estimate": ([], "", "New cards take about 5 working days, anywhere in India. {card_note}", [], None),
        "card about to expire": ([], "", "Your card runs until 12/29. Order a new one whenever you need it.", ["replace"], None),
        "card linking": ([], "", "Your card is already linked to this account. {card_note}", ["unfreeze"], None),
        "order physical card": ([], "", "{order_note}", ["replace"], None),
        "get physical card": ([], "", "{order_note}", ["replace"], None),
        "getting spare card": ([], "", "Each account has one physical card. You can add a virtual card as a spare.", ["virtual"], None),
        "getting virtual card": ([], "", "A virtual card is ready straight away and works online.", ["virtual"], None),
        "get disposable virtual card": ([], "", "You can make a virtual card now and replace it with a fresh number at any time.", ["virtual"], None),
        "disposable card limits": ([], "", "You can hold one virtual card at a time. Making another replaces the last.", ["virtual"], None),
        "virtual card not working": ([], "", "{virtual_note}", ["virtual"], None),
        "visa or mastercard": ([], "", "Playrupee cards are made up, so they have no card network.", [], None),
        "supported cards and currencies": ([], "", "You can top up with any debit card. The account holds rupees only.", ["go_topup"], None),
    },
    "PIN and phone": {
        "change pin": ([], "", "{pin_note}", ["pin", "unfreeze"], None),
        "pin blocked": ([], "", "{pin_note}", ["pin", "unfreeze"], None),
        "passcode forgotten": ([], "", "Playrupee has no passcode, because no real money is here. {pin_note}", ["pin"], None),
        "lost or stolen phone": ([], "", "If your card was on that phone, it needs stopping too. {safe_note}", ["freeze"], None),
    },
    "Exchange": {
        "exchange rate": ([], "", "Payments abroad use the rate at the moment you pay, plus 2%.", [], None),
        "exchange charge": ([], "", "Paying in another currency costs 2%.", [], None),
        "exchange via app": ([], "", "The account holds rupees only, so there is nothing to exchange. Paying abroad converts for you.", [], None),
        "fiat currency support": ([], "", "The account holds rupees only. Card payments abroad convert for you.", [], None),
        "country support": ([], "", "Accounts are for people in India. The card also works abroad.", [], None),
    },
    "Account and identity": {
        "verify my identity": ([], "", "Playrupee has no identity check, because no real money is here. A real bank would ask for an ID and a photo.", [], None),
        "unable to verify identity": ([], "", "Playrupee has no identity check to fail. At a real bank, check that your ID photo is clear and in date.", [], None),
        "why verify identity": ([], "", "Real banks must confirm who their customers are by law. Playrupee skips it, because no real money is here.", [], None),
        "verify source of funds": (["in:done"], "Your last money in was {amount} from {party}. A real bank may ask for proof such as a payslip.",
                                   "A real bank may ask where money came from, with proof such as a payslip.", [], None),
        "edit personal details": ([], "", "The simulator has one fixed customer, so there are no details to change.", [], None),
        "age limit": ([], "", "Playrupee has no age limit, because it is a simulator. Real banks in India set their own.", [], None),
        "terminate account": ([], "", "To start over, use Reset at the top of the page. It clears every payment and message.", [], None),
    },
}

AGAIN = "{amount}, {party}: it didn't work {when}, but it went through when you tried again."
AFTERWARDS = {
    "pending transfer": [(f"{T}:done", "Your {amount} transfer to {party}, sent {when}, has completed. Nothing is pending."),
                         (f"{T}:cancelled", "Your {amount} transfer to {party} was cancelled, and the money is back in your balance.")],
    "transfer not received by recipient": [
        (f"{T}:done", "Your {amount} transfer to {party}, sent {when}, has arrived. Ask them to check their account again."),
        (f"{T}:failed", "Your {amount} transfer to {party} never left: {reason}. {advice}"),
        (f"{T}:declined", "Your {amount} transfer to {party} never left: {reason}. {advice}"),
        (f"{T}:cancelled", "Your {amount} transfer to {party} was cancelled, so it won't arrive. The money is in your balance.")],
    "cancel transfer": [(f"{T}:cancelled", "Your {amount} transfer to {party} is already cancelled. The money is in your balance."),
                        (f"{T}:done", "Your {amount} transfer to {party} has already arrived, so it can't be cancelled. Ask them to send it back.")],
    "failed transfer": [(f"{T}:failed#resolved", AGAIN), (f"{T}:declined#resolved", AGAIN)],
    "declined transfer": [(f"{T}:declined#resolved", AGAIN), (f"{T}:failed#resolved", AGAIN)],
    "beneficiary not allowed": [(f"{T}:declined#resolved", AGAIN)],
    "pending card payment": [(f"{P}:done", "Your {amount} payment at {party}, {when}, has completed. Nothing is pending.")],
    "declined card payment": [(f"{P}:declined#resolved", AGAIN)],
    "transaction charged twice": [(f"{P}:refunded", "{party} gave {refund} back. It is already in your balance.")],
    "Refund not showing up": [(f"{P}:refunded", "Your refund of {refund} from {party} is already back in your balance.")],
    "declined cash withdrawal": [(f"{C}:declined#resolved", "{party} did not pay out {when}: {reason}. That has been dealt with.")],
    "wrong amount of cash received": [(f"{C}:done#claimed", "You already claimed the missing {missing} from {party}. It is in your balance.")],
    "card swallowed": [(f"{C}:declined#resolved", "{party} kept your old card, and you have ordered a new one. {card_note}")],
    "pending top up": [(f"{U}:done", "Your {amount} top up from {party}, {when}, is already in your balance.")],
    "balance not updated after bank transfer": [(f"{U}:done", "Your last top up, {amount} from {party}, is already in your balance. Nothing is pending.")],
    "top up failed": [(f"{U}:failed#resolved", AGAIN)],
    "top up reverted": [(f"{U}:reversed#resolved", AGAIN)],
}

INTENTS = {label: (topic, *entry) for topic, entries in TOPICS.items() for label, entry in entries.items()}
