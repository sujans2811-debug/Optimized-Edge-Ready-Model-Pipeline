# Playrupee: context for AI assistants

Read this file before changing anything. Then read START_HERE.md for how to run the project.

## What this is

Playrupee is a payment simulator built for a college capstone, Project 15: Optimized Edge-Ready Model Pipeline. The team fine-tuned Qwen3-1.7B to classify banking customer messages into 77 intents (the banking77 dataset), then quantized it to 4 bits (Q4_K_M GGUF, 1.1 GB) so it runs on a CPU with no GPU. Playrupee shows that model working inside a real-feeling product:

1. The visitor makes pretend payments and picks how each one turns out (goes through, gets stuck, fails, charged twice, ATM keeps the card, and so on).
2. They describe a problem in their own words in the help desk.
3. The model returns one of the 77 labels. That label is the model's only output.
4. The app finds the matching payment, writes the reply from a template, and offers buttons such as Refund or Cancel. Nothing changes until a button is pressed.

No real money, bank, card network or personal data is involved.

## How it is deployed

```
visitor's browser
   │  loads the page (HTML, CSS, JS, fonts)
   ▼
Vercel ── serves playrupee/static/ only, no server code
   │
   │  page calls the API with fetch(): /api/setup, /api/state, /api/pay, /api/ask, /api/action, /api/reset
   ▼
ngrok tunnel ──► owner's PC: playrupee/server.py (port 8000) ──► llama-server (port 8081, never exposed) ──► the model
```

- `static/config.js` decides where the API is. On a `*.vercel.app` address it uses the ngrok address; everywhere else (laptop, Android app, LAN) it uses the page's own address. Don't hard-code an API address anywhere else.
- `server.py` answers browsers from other sites only if their address is allowed (`--allow-origin` or the `PLAYRUPEE_ORIGINS` environment variable).
- Every request carries an `X-Playrupee-Session` header (a random id kept in the visitor's localStorage). Each session has its own account, payments and conversation. Requests without one share the account called "local".
- Every request also sends `ngrok-skip-browser-warning: 1`, which stops ngrok's free plan from answering with its warning page.
- The same files also run in two other places, and changes must keep working there:
  - `python playrupee/server.py` on a laptop, which serves the page itself at http://127.0.0.1:8000
  - the Android app in `android/`, which bundles `playrupee/` and shows the page in a WebView at 127.0.0.1

## Files

| File | Role | Safe to change? |
|---|---|---|
| `playrupee/static/index.html` | Page structure | Yes |
| `playrupee/static/app.css` | All styling, including the phone layout (≤1020 px shows bottom tabs) | Yes |
| `playrupee/static/app.js` | All page behaviour: drawing from state, the rosette patterns, Indian number formatting, suggested questions | Yes, but keep the API contract below |
| `playrupee/static/config.js` | Where the API is | Only the ngrok address |
| `playrupee/intents.py` | For each of the 77 labels: which payment to look for, reply templates, buttons, and a scenario the user can set up | Yes, wording and buttons. Never rename or drop a label |
| `playrupee/bank.py` | The pretend bank in SQLite: sessions, payments, fees, buttons, replies | Yes, for features. Add a test in test_bank.py |
| `playrupee/server.py` | HTTP server, CORS, sessions, rate limit, model calls | Carefully |
| `playrupee/test_bank.py` | Tests. Run `python playrupee/test_bank.py`; it needs no model | Add to it |
| `app.py`, `config.py`, `data/eval.jsonl` | The team's prompt, scoring and label list | No |
| `models/`, `llama-bin/` | The model and llama.cpp for Windows | No |
| `android/`, `.github/workflows/android.yml` | Android app and its build on GitHub Actions | Only for app-shell changes |

## API contract (the page depends on this)

All responses are JSON. Every POST returns the full new state (`account`, `payments`, `messages`), plus `paid` (the new payment's id) after `/api/pay`. Errors come back as HTTP 400 with `{"error": "..."}`, a sentence written to show to the user as it stands.

| Call | Body | Notes |
|---|---|---|
| `GET /api/setup` | | `payees`, `outcomes` per kind, `topics` (the 77 labels grouped), `model` (file name), `fees` (per kind and payee: flat paise, share), `limits` |
| `GET /api/state` | | `account`: balance (paise), card (active, frozen, swallowed, arriving), contactless, autotopup, virtual |
| `POST /api/pay` | `kind`, `party`, `amount` (paise, integer), `outcome` | kinds: send, shop, cash, topup. Outcome `auto` lets the server decide, problems included; naming one forces it |
| `POST /api/ask` | `text` (at most 400 characters) | Takes 0.3 to 1 s on the model. At most 12 per minute per visitor |
| `POST /api/action` | `action`, `payment` (id or null), `chat` (false if pressed outside the help desk) | Also returns `said`, the result in words. Actions: cancel, settle, retry, refund, dispute, claim, freeze, unfreeze, replace, virtual, pin, contactless, autotopup |
| `POST /api/reset` | `{}` | Resets this visitor only |

Each payment has `kind`, `party`, `amount`, `fee`, `status` (done, pending, failed, declined, cancelled, refunded, reversed), `reason`, `tags` (space-separated: fee, dup, short, swallowed, retried, resolved, claimed, disputed, blocked, nomoney, nocard, auto), `created` and `due` (Unix seconds; the page shows Indian time) and `actions` (buttons valid now). Each message has `role` (you or app), `text`, and for app replies `intent`, `sure` (0 to 1), `seconds`, `unsure`, `topic`, `actions`, `scenario` and `payment`.

State also has `next`: seconds until something finishes on its own (a stuck payment, a dispute, a card in the post), or null. The page asks for the state again then and shows a notification. Times are at the top of bank.py.

## Rules

- A reply must match the payment's real cause and what has already happened. Causes are explained in `_advice` in bank.py, card and account wording in `_facts`, and problems already dealt with in `AFTERWARDS` in intents.py. A button is only offered when pressing it can work.

- The model is a classifier. Never ask it to write text, and never add a chat model. Replies come from `intents.py`.
- Don't change the prompt in `config.py` or the request settings in `server.py` (temperature 0, the grammar that forces one of the 77 labels, `cache_prompt: False`). The measured accuracy depends on them: about 88% on the test set.
- Readings below 50% confidence (`SURE` in bank.py) get "I'm not sure" with no buttons, unless the person names a payment that really has that problem and the reading is at least 30% (`SURE_WITH_PAYMENT`). Keep that behaviour; it stops off-topic messages from getting banking answers.
- Money is whole paise everywhere. Show it with Indian grouping (₹1,23,456), as `rupees()` in app.js and bank.py do.
- Escape everything the visitor types. app.js builds the page with `textContent` and DOM nodes, never `innerHTML`, for anything that isn't a fixed number. The only `innerHTML` uses are the rosette and wave SVGs, built from numbers.
- The page must work with no internet on the laptop and in the Android app: no CDNs, no external fonts, no analytics. Put new assets in `playrupee/static/` and reference them from the site root (`/name.ext`). If you add a file, also add it to `STATIC` in server.py, or the laptop and Android versions won't serve it.
- Keep it one plain HTML, CSS and JS page with no build step and no framework. Vercel serves the folder as it is, and the Android app packs the same files.
- Test at 1440 px wide and at 390 px (a phone), with the keyboard (visible focus), and with reduced motion.

## Current design

- Look: the paper and engraving of a banknote. Each kind of payment has a tone: send yellow `#ffc22e`, shop pink `#f391b5`, cash green `#63c3a2`, top up blue `#82b6f5`, money in lilac `#c6b8ec`. Ink `#14284b` on paper `#dfe8e3`. The accent for the model's label is `#c9155f`.
- Type: Anek Latin (variable weight and width), bundled. Headlines use a wider width.
- The composer is a banknote with a guilloché rosette generated from the payment (kind, party, amount), so the same payment always has the same pattern. Failed payments show a "misprinted" rosette, and pending ones slowly rotate. A stamp shows the outcome.
- The help desk is a dark ink panel. Each reply shows a strip of 77 ticks with the chosen label lit, then the label, confidence and time.
- The "77 possible answers" section lists every label by topic and highlights the last one picked.

## Handing work back

Change files in this folder and send back only the files you changed, keeping their paths. Before sending, run `python playrupee/test_bank.py`, then run `playrupee.bat` and try a payment, a help question and a button.
