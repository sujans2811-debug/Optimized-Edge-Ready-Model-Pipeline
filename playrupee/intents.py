"""What Playrupee does for each of the 77 intents the model can return.

The model only picks the label. Everything below (which payment to look for, what
to say, which buttons to offer) is ordinary app logic.

Each entry: label: (look for, reply if found, reply if not found, buttons, scenario)
  look for   list of "kind:status" or "kind:status#tag"; first match in the ledger wins
  buttons    action names handled by bank.py
  scenario   (kind, outcome) the simulator can set up so the reply has something to find
Replies can use {party} {amount} {fee} {when} {reason} from the payment found.
"""

T, P, C, U = "send", "shop", "cash", "topup"

FEES = ("Transfers cost ₹5. Cash machines cost ₹21. Topping up by debit card costs 1%, "
        "by bank transfer it is free. Card payments abroad cost 2%. Card payments in India are free.")

TOPICS = {
    "Transfers": {
        "pending transfer": ([f"{T}:pending"], "Your {amount} transfer to {party} from {when} is still on its way. You can cancel it while it is pending.",
                             "None of your transfers are pending right now.", ["cancel"], (T, "stuck")),
        "transfer not received by recipient": ([f"{T}:pending", f"{T}:done"], "{party} may not have your {amount} yet. It was sent {when}, and its status is: {status}.",
                                               "I can't find a recent transfer you sent.", ["cancel"], (T, "stuck")),
        "transfer timing": ([f"{T}:pending"], "Most transfers land in seconds. Your {amount} to {party} is taking longer and is still pending.",
                            "Most transfers land in seconds. A stuck one can take up to 2 working days.", ["cancel"], None),
        "cancel transfer": ([f"{T}:pending"], "Your {amount} transfer to {party} is still pending, so you can cancel it. The money and the fee come back to your balance.",
                            "Only pending transfers can be cancelled, and you have none.", ["cancel"], (T, "stuck")),
        "failed transfer": ([f"{T}:failed", f"{T}:declined"], "Your {amount} transfer to {party} did not go through: {reason}. Nothing left your balance.",
                            "None of your transfers have failed.", ["retry"], (T, "fails")),
        "declined transfer": ([f"{T}:declined", f"{T}:failed"], "Your {amount} transfer to {party} was declined: {reason}. Nothing left your balance.",
                              "None of your transfers were declined.", ["retry"], (T, "blocked")),
        "beneficiary not allowed": ([f"{T}:declined"], "{party} can't receive this transfer: {reason}. Ask them to check their account, then try again.",
                                    "None of your payees are blocked.", ["retry"], (T, "blocked")),
        "transfer fee charged": ([f"{T}:done#fee", f"{T}:pending#fee"], "Your {amount} transfer to {party} cost {fee}. Every transfer costs ₹5.",
                                 "Every transfer costs ₹5. You have not paid that fee yet.", [], None),
        "transfer into account": (["in:done"], "Share your Playrupee account number and the money arrives here. The last one was {amount} from {party}, {when}.",
                                  "Share your Playrupee account number and the money arrives here.", [], None),
        "receiving money": (["in:done"], "Money sent to you is added straight away. The last one was {amount} from {party}, {when}.",
                            "Money sent to you is added straight away.", [], None),
        "balance not updated after bank transfer": ([f"{U}:pending", "in:pending"], "{amount} from {party} is still pending, so it is not in your balance yet.",
                                                    "Your balance is up to date. No incoming money is pending.", ["settle"], (U, "stuck")),
    },
    "Card payments": {
        "pending card payment": ([f"{P}:pending"], "{amount} at {party} is held while the shop confirms it. It either completes or returns to your balance.",
                                 "None of your card payments are pending.", ["cancel"], (P, "stuck")),
        "declined card payment": ([f"{P}:declined"], "{amount} at {party} was declined: {reason}. Nothing left your balance.",
                                  "None of your card payments were declined.", ["retry"], (P, "declined")),
        "transaction charged twice": ([f"{P}:done#dup"], "{party} charged {amount} twice, {when}. You can take the second charge back.",
                                      "I can't find two matching charges in your activity.", ["refund"], (P, "twice")),
        "card payment not recognised": ([f"{P}:done", f"{P}:pending"], "Your latest card payment is {amount} at {party}, {when}. If that wasn't you, freeze the card and dispute it.",
                                        "There are no card payments in your activity.", ["freeze", "refund"], None),
        "direct debit payment not recognised": ([f"{P}:done"], "You have no direct debits set up. The closest payment is {amount} at {party}, {when}. Dispute it if it wasn't you.",
                                                "You have no direct debits set up.", ["refund"], None),
        "card payment fee charged": ([f"{P}:done#fee"], "{amount} at {party} included {fee}, because the shop is abroad.",
                                     "Card payments in India are free. Shops abroad cost 2%.", [], None),
        "card payment wrong exchange rate": ([f"{P}:done#fee"], "{amount} at {party} used the rate at the moment you paid, plus a 2% fee of {fee}.",
                                             "You have no card payments abroad. They use the live rate plus 2%.", [], None),
        "extra charge on statement": ([f"{P}:done#fee", f"{C}:done#fee", f"{T}:done#fee"], "The extra {fee} belongs to your {amount} payment to {party}, {when}.", FEES, [], None),
        "request refund": ([f"{P}:done#dup", f"{P}:done"], "I can start a refund for {amount} at {party}, {when}.",
                           "You have no completed card payments to refund.", ["refund"], None),
        "Refund not showing up": ([f"{P}:refunded"], "Your refund of {amount} from {party} is already back in your balance.",
                                  "No refunds have been requested yet.", [], None),
        "reverted card payment?": ([f"{P}:cancelled", f"{P}:refunded", f"{P}:declined"], "{amount} at {party} was reversed. The money is in your balance.",
                                   "None of your card payments were reversed.", [], (P, "declined")),
        "card acceptance": ([], "", "Your card works at any shop that takes cards, in India and abroad.", [], None),
        "contactless not working": ([], "", "Contactless is {contactless}. Switch it on here, then tap again.", ["contactless"], None),
        "apple pay or google pay": ([], "", "Add your card to your phone's wallet with its number and expiry date. The simulator has no wallet to link to.", [], None),
    },
    "Cash": {
        "cash withdrawal charge": ([f"{C}:done#fee"], "Taking {amount} from {party} cost {fee}. Every cash machine costs ₹21.",
                                   "Every cash withdrawal costs ₹21.", [], None),
        "declined cash withdrawal": ([f"{C}:declined"], "{amount} from {party} was declined: {reason}. Nothing left your balance.",
                                     "None of your withdrawals were declined.", ["retry"], (C, "declined")),
        "pending cash withdrawal": ([f"{C}:pending"], "Your {amount} withdrawal at {party} is still pending.",
                                    "None of your withdrawals are pending.", ["cancel"], None),
        "wrong amount of cash received": ([f"{C}:done#short"], "{party} recorded {amount} but paid out less. You can claim the missing cash.",
                                          "All your withdrawals match what the machines recorded.", ["claim"], (C, "short")),
        "cash withdrawal not recognised": ([f"{C}:done"], "Your last withdrawal is {amount} at {party}, {when}. If that wasn't you, freeze the card now.",
                                           "There are no cash withdrawals in your activity.", ["freeze"], None),
        "card swallowed": ([f"{C}:declined#swallowed"], "{party} kept your card, {when}. Order a new one and the old card stops working.",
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
        "lost or stolen card": ([], "", "Freeze the card first so nobody can use it. Then order a new one.", ["freeze", "replace"], None),
        "compromised card": ([], "", "Freeze the card now. Nobody can pay with it while it is frozen, and you can order a new one.", ["freeze", "replace"], None),
        "card not working": ([], "", "Your card is {card}. If it is frozen, unfreeze it. If it is damaged, order a new one.", ["unfreeze", "replace"], None),
        "activate my card": ([], "", "Your card is {card}. Unfreezing it makes it ready to use.", ["unfreeze"], None),
        "card arrival": ([], "", "New cards take 5 working days. Your current card is {card}.", ["replace"], None),
        "card delivery estimate": ([], "", "New cards take 5 working days, anywhere in India.", ["replace"], None),
        "card about to expire": ([], "", "Your card runs until 12/29. Order a new one whenever you need it.", ["replace"], None),
        "card linking": ([], "", "Your card is already linked to this account and is {card}.", ["unfreeze"], None),
        "order physical card": ([], "", "A new card is free and takes 5 working days. The old one stops working.", ["replace"], None),
        "get physical card": ([], "", "A new card is free and takes 5 working days. The old one stops working.", ["replace"], None),
        "getting spare card": ([], "", "Each account has one physical card. You can add a virtual card as a spare.", ["virtual"], None),
        "getting virtual card": ([], "", "A virtual card is ready straight away and works online.", ["virtual"], None),
        "get disposable virtual card": ([], "", "You can make a virtual card now and replace it with a fresh number at any time.", ["virtual"], None),
        "disposable card limits": ([], "", "You can hold one virtual card at a time. Making another replaces the last.", ["virtual"], None),
        "virtual card not working": ([], "", "Your virtual card: {virtual}. A fresh number fixes most problems.", ["virtual"], None),
        "visa or mastercard": ([], "", "Playrupee cards are made up, so they have no card network.", [], None),
        "supported cards and currencies": ([], "", "You can top up with any debit card. The account holds rupees only.", ["go_topup"], None),
    },
    "PIN and phone": {
        "change pin": ([], "", "You can set a new PIN here. The old one stops working at once.", ["pin"], None),
        "pin blocked": ([], "", "A new PIN unblocks the card straight away.", ["pin"], None),
        "passcode forgotten": ([], "", "Playrupee has no passcode, because no real money is here. You can still reset the card PIN.", ["pin"], None),
        "lost or stolen phone": ([], "", "Freeze your card so nobody can pay from the lost phone.", ["freeze"], None),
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

INTENTS = {label: (topic, *entry) for topic, entries in TOPICS.items() for label, entry in entries.items()}
