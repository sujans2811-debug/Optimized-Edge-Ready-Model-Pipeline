# Playrupee: start here

Playrupee is a payment simulator from Project 15 (Optimized Edge-Ready Model Pipeline). You make pretend payments, then describe a problem in your own words. A fine-tuned Qwen3-1.7B model, quantized to 4 bits (Q4_K_M, 1.1 GB), reads the message and picks one of 77 banking labels. The app finds the payment, replies, and offers a button such as Refund or Cancel. Everything runs offline on the CPU. No real money or bank is involved.

## Run it on Windows

1. Install Python 3.10 or newer from python.org (tick "Add python.exe to PATH").
2. Double-click `playrupee.bat`. The first time, it installs the `requests` package.
3. The browser opens http://127.0.0.1:8000 after about 20 seconds. Close the black window to stop.

The model (`models/`) and the Windows llama.cpp build (`llama-bin/`) are included, so nothing else is needed.

On macOS or Linux, get llama.cpp from https://github.com/ggml-org/llama.cpp/releases, then run:
```
pip install requests
python playrupee/server.py --llama-server /path/to/llama-server
```

## What's in here

| Path | What it is | Change it? |
|---|---|---|
| `playrupee/static/index.html`, `app.css`, `app.js` | The whole screen: layout, colours, fonts, animations, phone layout | Yes, this is the UI |
| `playrupee/static/anek*.woff2` | The Anek Latin font (SIL Open Font License, see `anek-LICENSE.txt`) | Swap if you like |
| `playrupee/intents.py` | What the app says and which buttons it offers for each of the 77 labels | Yes, for replies and features |
| `playrupee/bank.py` | The pretend bank: balance, card, payments, buttons, SQLite storage | Yes, for new features |
| `playrupee/server.py` | Web server, and the link to the model | Only to add new pages or API routes |
| `playrupee/test_bank.py` | Checks for the bank. Run `python playrupee/test_bank.py` after changing bank.py or intents.py | Add tests for new features |
| `app.py`, `config.py`, `data/eval.jsonl` | The team's prompt, scoring and label list. The model was trained on this exact prompt | No |
| `models/edge_pipeline-Q4_K_M.gguf` | The fine-tuned model | No |
| `llama-bin/` | llama.cpp for Windows (CPU), which runs the model | No |
| `android/` | The Android app (see below) | Yes, for the app shell |
| `.github/workflows/android.yml` | Builds the APK on GitHub | Only if the build changes |

## How the pieces talk

The page (`app.js`) calls the Python server with JSON:

| Call | Does |
|---|---|
| `GET /api/setup` | Payees, outcomes, the 77 labels by topic, model name |
| `GET /api/state` | Balance, card, payments, conversation |
| `POST /api/pay` `{kind, party, amount, outcome}` | Makes a payment. `amount` is in paise |
| `POST /api/ask` `{text}` | The model reads the message, the app replies |
| `POST /api/action` `{action, payment}` | Presses a button such as refund, cancel or freeze |
| `POST /api/reset` | Starts over |

Every POST returns the full new state, so the page redraws from it.

## Rules that keep it working

- The model only returns a label. It is a classifier, not a chatbot, so never ask it to write replies. Replies live in `intents.py`.
- Don't change the prompt in `config.py`. The model was trained on it, and any change lowers accuracy.
- If the model is less than 50% sure (`SURE` in bank.py), the app asks the person to rephrase instead of guessing. On the 300 test questions this holds back 8 wrong answers and 5 right ones.
- Keep `cache_prompt: False` in server.py. With caching on, answers depend on the previous question.
- Amounts are whole paise everywhere (₹1 = 100).
- Delete `playrupee/playrupee.db` to start with fresh data.

## Put it online (Vercel page, model on your PC)

Vercel hosts only the page (`playrupee/static`). The model keeps running on your PC, and ngrok gives the PC a fixed public address that the page calls.

1. Sign up at ngrok.com, install ngrok, and run `ngrok config add-authtoken <your token>`. Copy your free dev domain from the ngrok dashboard (something like `your-name.ngrok-free.app`).
2. In `playrupee/static/config.js`, replace `CHANGE-ME.ngrok-free.app` with that domain.
3. On vercel.com, import the GitHub repo. Set **Root Directory** to `playrupee/static` and **Framework Preset** to Other, with no build command. Deploy, and note the address (`something.vercel.app`).
4. In `playrupee-online.bat`, replace the two `CHANGE-ME` addresses with your Vercel address and ngrok domain.
5. Double-click `playrupee-online.bat`. Anyone with the Vercel link can then use Playrupee while the PC is on and both windows are open.

Each visitor gets their own practice account, kept in their browser. One visitor can ask at most 12 questions a minute. Only the Playrupee server is reachable from outside: the model server stays on 127.0.0.1.

## The Android app

`android/` makes Playrupee an APK that runs on the phone by itself. It carries llama-server built for arm64, Python (Chaquopy) and the same `playrupee/` folder, then shows the same page full screen. Changes to `playrupee/static` appear in the app at the next build. The model is not in the APK: on first start the app asks for `edge_pipeline-Q4_K_M.gguf` and copies it in once.

To build it, push the project to a GitHub repo with `.github/workflows/android.yml`. Then open the Actions tab, pick the newest "Android APK" run, and download "Playrupee-apk". The phone needs Android 9 or newer with an arm64 processor. 4 threads was fastest on the test phone.

## Measured results

| Device | Accuracy (300 test questions) | Time per question |
|---|---|---|
| Laptop (Ryzen 7, 8 threads) | 88.00% | 0.32 s |
| Android phone (MediaTek MT6897, 4 threads) | 88.67% | 0.94 s |
