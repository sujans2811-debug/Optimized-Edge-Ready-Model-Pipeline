"use strict";
const $ = id => document.getElementById(id);
const KIND = {
  send: { name: "Send", word: "To", verb: "Send" },
  shop: { name: "Pay shop", word: "At", verb: "Pay" },
  cash: { name: "Withdraw", word: "From", verb: "Withdraw" },
  topup: { name: "Top up", word: "By", verb: "Add" },
};
const OUTCOME = { ok: "Goes through", stuck: "Gets stuck", fails: "Fails", blocked: "Payee is blocked", declined: "Gets declined",
  twice: "Charged twice", short: "Too little cash", swallowed: "Machine keeps card", reversed: "Taken back" };
const STATUS = { done: "Completed", pending: "Pending", failed: "Failed", declined: "Declined", cancelled: "Cancelled", refunded: "Refunded", reversed: "Taken back" };
const VOID = new Set(["failed", "declined", "cancelled", "refunded", "reversed"]);
// Something a customer might type after each kind of trouble. The model still has to read it.
const TRY = {
  "send:pending": p => `${p.party.split(" ")[0]} still hasn't got the money I sent`,
  "send:failed": p => `My transfer to ${p.party.split(" ")[0]} failed`,
  "send:declined": p => `It won't let me send money to ${p.party.split(" ")[0]}`,
  "shop:dup": p => `${p.party} took my money two times`,
  "shop:pending": p => `My card payment at ${p.party.replace(" (abroad)", "")} still says pending`,
  "shop:declined": p => `My card payment at ${p.party.replace(" (abroad)", "")} was declined`,
  "cash:short": () => "The ATM gave me less cash than I asked for",
  "cash:swallowed": () => "The machine ate my card",
  "cash:declined": () => "The ATM wouldn't give me any money",
  "topup:pending": () => "I topped up but the money isn't there yet",
  "topup:failed": () => "My top up didn't work",
  "topup:reversed": () => "My top up was there and now it's gone",
};
const ALWAYS = ["Someone has copied my card details", "Why was there a fee on my cash withdrawal?", "I forgot my PIN and now it's blocked"];

// Where the Python server is. Empty means the same address as this page (laptop, phone app).
// On Vercel, config.js sets it to the tunnel address of the computer running the model.
const API = String(window.PLAYRUPEE_API || "").replace(/\/+$/, "");
// Each visitor gets their own practice account, remembered in this browser.
const SESSION = (() => {
  const fresh = () => Array.from(crypto.getRandomValues(new Uint8Array(16)), b => b.toString(16).padStart(2, "0")).join("");
  try {
    let id = localStorage.getItem("playrupee-session");
    if (!/^[a-f0-9]{32}$/.test(id || "")) { id = fresh(); localStorage.setItem("playrupee-session", id); }
    return id;
  } catch { return fresh(); }
})();

let setup, state, kind = "send", outcome = "ok", busy = false;
const partyFor = {};

// Each kind of payment keeps its own amount, so switching to Withdraw never leaves one a machine can't pay out.
const amounts = { send: 1250, shop: 340, cash: 2000, topup: 5000 };

// ---------- choosing the outcome yourself. Otherwise the server decides ("auto"), problems included.
function setManual(on) { $("manual").checked = on; $("choices").hidden = !on; }
$("manual").addEventListener("change", e => setManual(e.target.checked));

// ---------- small helpers
function el(tag, props = {}, ...kids) {
  const n = document.createElement(tag);
  for (const [k, v] of Object.entries(props)) {
    if (k === "on") n.addEventListener("click", v);
    else if (k in n && k !== "list") n[k] = v;
    else n.setAttribute(k, v);
  }
  n.append(...kids.filter(k => k != null));
  return n;
}
const rupees = paise => {
  const s = (paise / 100).toLocaleString("en-IN", { minimumFractionDigits: paise % 100 ? 2 : 0, maximumFractionDigits: 2 });
  return `₹${s}`;
};
async function api(path, body) {
  let r, data;
  const headers = { "X-Playrupee-Session": SESSION, "ngrok-skip-browser-warning": "1" };
  if (body) headers["Content-Type"] = "application/json";
  try {
    r = await fetch(API + path, body ? { method: "POST", headers, body: JSON.stringify(body) } : { headers });
    data = await r.json();
  } catch {
    throw new Error(API ? "The model isn't online right now. It runs on the owner's computer, so try again later."
      : "Playrupee has stopped. Start it again in the terminal, then reload this page.");
  }
  if (!r.ok) throw new Error(data.error);
  return data;
}
const clock = new Intl.DateTimeFormat("en-IN", { hour: "numeric", minute: "2-digit", hour12: true, timeZone: "Asia/Kolkata" });
const day = new Intl.DateTimeFormat("en-IN", { day: "numeric", month: "long", timeZone: "Asia/Kolkata" });
function when(p) {
  const at = new Date(p.created * 1000), d = day.format(at), now = Date.now();
  const name = d === day.format(now) ? "Today" : d === day.format(now - 864e5) ? "Yesterday" : d;
  return `${name}, ${clock.format(at).toLowerCase()}`;
}
function inWords(n) {
  const ones = "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen nineteen".split(" ");
  const tens = "x x twenty thirty forty fifty sixty seventy eighty ninety".split(" ");
  const two = v => v < 20 ? ones[v] : tens[v / 10 | 0] + (v % 10 ? "-" + ones[v % 10] : "");
  const parts = [];
  for (const [size, name] of [[1e7, "crore"], [1e5, "lakh"], [1e3, "thousand"], [100, "hundred"]]) {
    if (n >= size) { parts.push(two(n / size | 0), name); n %= size; }
  }
  if (n) { if (parts.length) parts.push("and"); parts.push(two(n)); }
  const s = parts.join(" ");
  return s[0].toUpperCase() + s.slice(1) + " rupees only";
}

// ---------- the engraved rosette: same payment, same pattern, everywhere
function seeded(text) {
  let h = 2166136261;
  for (const c of text) h = Math.imul(h ^ c.charCodeAt(0), 16777619);
  return () => { h = Math.imul(h ^ h >>> 15, 2246822507); h = Math.imul(h ^ h >>> 13, 3266489909); return ((h ^= h >>> 16) >>> 0) / 4294967296; };
}
let clip = 0;
function rosette(p, big, status = "done") {
  const rnd = seeded(`${p.kind}|${p.party}|${p.amount}`), pick = (a, b) => a + Math.floor(rnd() * (b - a + 1));
  const rings = [
    { r: 77, a: 17 + rnd() * 5, n: pick(9, 18), k: big ? 8 : 3 },
    { r: 47, a: 15 + rnd() * 8, n: pick(5, 11), k: big ? 7 : 3 },
    { r: 19, a: 10 + rnd() * 7, n: pick(3, 7), k: big ? 5 : 2 },
  ];
  const points = big ? 420 : 130;
  let paths = "";
  for (const { r, a, n, k } of rings) {
    const m = n * pick(2, 3), b = a * (.15 + rnd() * .3), turn = rnd() * 6.283;
    for (let j = 0; j < k; j++) {
      const f = j / k * 6.283;
      let d = "";
      for (let i = 0; i <= points; i++) {
        const t = i / points * 6.283185, R = r + a * Math.cos(n * t + f) + b * Math.sin(m * t - f);
        d += `${i ? "L" : "M"}${(R * Math.cos(t + turn)).toFixed(1)} ${(R * Math.sin(t + turn)).toFixed(1)}`;
      }
      paths += `<path pathLength="1" d="${d}"/>`;
    }
  }
  const art = `<g class="turn">${paths}</g>`;
  let body = art;
  if (VOID.has(status)) {  // a misprint: the sheet slipped
    const id = `c${clip++}`;
    body = `<clipPath id="${id}a"><path d="M-120-120H120V-14L-120 22Z"/></clipPath><clipPath id="${id}b"><path d="M-120 22L120-14V120H-120Z"/></clipPath>
      <g transform="translate(-9 -4)"><g clip-path="url(#${id}a)">${art}</g></g><g transform="translate(13 7)"><g clip-path="url(#${id}b)">${art}</g></g>`;
  }
  const t = document.createElement("template");  // built from numbers only, never from typed text
  t.innerHTML = `<svg class="rose ${status}" viewBox="-104 -104 208 208" aria-hidden="true">${body}</svg>`;
  return t.content.firstChild;
}
function drawWaves() {
  let d = "";
  for (let j = 0; j < 26; j++) {
    let s = "";
    for (let x = 0; x <= 1000; x += 10) {
      const y = j * 17 - 14 + 13 * Math.sin(x / 74 + j * .42) + 6 * Math.sin(x / 27 - j * .9);
      s += `${x ? "L" : "M"}${x} ${y.toFixed(1)}`;
    }
    d += `<path d="${s}"/>`;
  }
  $("waves").innerHTML = d;
}

// ---------- making a payment
const amount = () => Number($("amount").value.replace(/\D/g, "")) || 0;
function radios(box, name, items, current, change) {
  box.replaceChildren(...items.map(([value, text]) => {
    const input = el("input", { type: "radio", name, value, checked: value === current, className: "sr" });
    input.addEventListener("change", () => change(value));
    return el("label", name === "kind" ? { "data-kind": value } : {}, input, el("span", { textContent: text }));
  }));
}
function showComposer() {
  document.querySelector(".pay").dataset.kind = kind;
  for (const i of document.querySelectorAll("[name=kind]")) i.checked = i.value === kind;
  $("whoword").textContent = KIND[kind].word;
  $("party").replaceChildren(...setup.payees[kind].map(p => el("option", { textContent: p })));
  if (partyFor[kind]) $("party").value = partyFor[kind];
  $("amount").value = amounts[kind] ? amounts[kind].toLocaleString("en-IN") : "";
  radios($("outcomes"), "outcome", setup.outcomes[kind].map(o => [o, OUTCOME[o]]), outcome, v => { outcome = v; });
  drawNote();
}
const payLabel = () => amount() ? `${KIND[kind].verb} ₹${amount().toLocaleString("en-IN")}` : KIND[kind].verb;
function drawCost() {
  const n = amount() * 100, box = $("cost"), rule = setup.fees?.[kind]?.[$("party").value];
  box.className = "cost";
  box.textContent = "";
  if (!n || !rule || !state) return;
  const fee = rule[0] + Math.round(n * rule[1]), over = text => { box.className = "cost over"; box.textContent = text; };
  if (n > setup.limits.any) return over("The most you can move at once is ₹1,00,000");
  if (kind === "cash" && n > setup.limits.cash) return over("Machines pay out at most ₹20,000 at a time");
  if (kind === "cash" && n % 10000) return over("Machines pay out in ₹100 notes");
  if (kind === "topup") box.textContent = fee ? `Fee ${rupees(fee)}, you get ${rupees(n - fee)}` : "No fee";
  else if (n + fee > state.account.balance) over(`${rupees(n + fee)} is more than your balance`);
  else box.textContent = fee ? `Fee ${rupees(fee)}, total ${rupees(n + fee)}` : "No fee";
}
function drawNote() {
  const n = amount();
  amounts[kind] = n;
  drawCost();
  $("words").textContent = n ? inWords(n) : "Type an amount";
  $("paybtn").textContent = busy ? "Processing…" : payLabel();
  $("seal").replaceChildren(rosette({ kind, party: $("party").value, amount: n * 100 }, true));
  $("note").classList.remove("printing");
  $("stamp").classList.remove("on");
  $("payerr").textContent = "";
}
function choose(k, o = "ok") { kind = k; outcome = o; if (o !== "ok") setManual(true); showComposer(); }

$("amount").addEventListener("input", e => {
  const box = e.target, right = box.value.length - box.selectionEnd;
  const digits = box.value.replace(/\D/g, "").replace(/^0+/, "").slice(0, 6);
  box.value = digits ? Number(digits).toLocaleString("en-IN") : "";
  const at = Math.max(0, box.value.length - right);
  box.setSelectionRange(at, at);
  drawNote();
});
$("party").addEventListener("change", e => { partyFor[kind] = e.target.value; drawNote(); });
$("payform").addEventListener("submit", async e => {
  e.preventDefault();
  if (busy) return;
  busy = $("paybtn").disabled = true;
  $("payerr").textContent = "";
  const result = $("manual").checked ? outcome : "auto";
  $("paybtn").textContent = "Processing…";
  $("kinds").inert = $("note").inert = true;  // what is being paid can't change halfway
  $("stamp").classList.remove("on");
  try {
    // A short wait, as a real payment would have.
    const [s] = await Promise.all([api("/api/pay", { kind, party: $("party").value, amount: amount() * 100, outcome: result }),
      new Promise(done => setTimeout(done, 900))]);
    const p = s.payments.find(x => x.id === s.paid);
    show(s, p.id);
    $("seal").replaceChildren(rosette(p, true, p.status));
    $("note").classList.remove("printing"); void $("note").offsetWidth; $("note").classList.add("printing");
    const word = p.tags.includes("dup") ? "Charged twice" : p.tags.includes("short") ? "Short of cash" : STATUS[p.status];
    $("stamp").textContent = word;
    $("stamp").classList.add("on");
    $("live").textContent = `${word}. ${rupees(p.amount)}, ${p.party}. ${p.reason}`;
    if (p.reason) $("payerr").textContent = `${STATUS[p.status]}: ${p.reason}.`;
    if (p.status !== "done" || /\b(dup|short)\b/.test(p.tags)) {
      $("payerr").append(" ", el("button", { type: "button", className: "plain", textContent: "Ask for help", on: askForHelp }));
    }
  } catch (err) { $("payerr").textContent = err.message; }
  $("paybtn").textContent = payLabel();
  $("kinds").inert = $("note").inert = false;
  busy = $("paybtn").disabled = false;
});

// ---------- buttons the app offers
function actionName(a, p) {
  return {
    cancel: p?.kind === "send" ? "Cancel transfer" : "Cancel payment", settle: "Check status", retry: "Try again",
    refund: p ? `Refund ${rupees(p.amount + p.fee)}` : "Refund", dispute: "Dispute payment", claim: p?.missing ? `Claim ${rupees(p.missing)}` : "Claim missing cash", freeze: "Freeze card",
    unfreeze: "Unfreeze card", replace: "Order new card", virtual: "Create virtual card", pin: "Reset PIN",
    contactless: "Turn on contactless", autotopup: state.account.autotopup ? "Turn off automatic top up" : "Turn on automatic top up",
    go_topup: "Open top up",
  }[a];
}
const actionButton = (a, p) => el("button", { type: "button", textContent: actionName(a, p), on: ev => act(a, p, ev.target) });
async function act(action, p, button) {
  if (action === "go_topup") { choose("topup"); go("pay"); $("amount").focus(); return; }
  button.disabled = true;
  try {
    const chat = !!button.closest(".desk"), s = await api("/api/action", { action, payment: p?.id ?? null, chat });
    show(s, p?.id);
    if (chat) $("live").textContent = s.said; else toast(s.said);
  } catch (err) { button.disabled = false; $(button.closest(".desk") ? "askerr" : "payerr").textContent = err.message; }
}

// ---------- drawing the page from the server's state
const CARD = { active: "Card active", frozen: "Card frozen", swallowed: "Card kept by a machine", arriving: "New card on its way" };
let timer;
function show(s, fresh) {
  if (state) tell(state, s, fresh);
  state = s;
  const a = s.account;
  $("balance").textContent = rupees(a.balance);
  drawCost();
  clearTimeout(timer);  // look again when the next pending thing is due
  if (s.next) timer = setTimeout(refresh, s.next * 1000 + 400);
  $("card").replaceChildren(
    el("span", { className: ["active", "arriving"].includes(a.card) ? "" : "off", textContent: CARD[a.card] || a.card }),
    ...(a.card === "arriving" ? [] : [actionButton(a.card === "active" ? "freeze" : a.card === "frozen" ? "unfreeze" : "replace")]));
  $("ledger").replaceChildren(...s.payments.map(p => row(p, p.id === fresh)));
  showTalk();
  showTries();
  showWall();
  showScore();
}
async function refresh() {
  if (busy) { timer = setTimeout(refresh, 1500); return; }
  try { const s = await api("/api/state"); if (!busy) show(s); } catch { timer = setTimeout(refresh, 15000); }
}
// Says what finished on its own since the last look, the way a bank app notifies you.
function tell(old, s, fresh) {
  const was = new Map(old.payments.map(p => [p.id, p])), news = [];
  for (const p of s.payments) {
    const q = was.get(p.id);
    if (!q || q.status === p.status || p.id === fresh) continue;
    if (p.status === "refunded") news.push(`${p.party} returned ${rupees(p.amount + p.fee)}.`);
    else if (p.status === "done") news.push(p.kind === "send" ? `${rupees(p.amount)} has reached ${p.party}.`
      : p.kind === "shop" ? `${p.party} confirmed your ${rupees(p.amount)} payment.` : `${rupees(p.amount - p.fee)} has joined your balance.`);
  }
  if (old.account.card === "arriving" && s.account.card === "active") news.push("Your new card has arrived.");
  if (news.length) toast(news.length > 2 ? `${news.length} pending payments have finished.` : [...new Set(news)].join(" "));
}
let toastTimer;
function toast(text) {
  $("toast").textContent = text;
  $("toast").classList.add("on");
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => $("toast").classList.remove("on"), 7000);
}
const modelLine = () => {
  const name = setup.model.replace(/\.gguf$/, "");
  return API ? `Read by ${name} on the owner's computer.` : `Read on this device by ${name}. Works offline.`;
};
function showScore() {
  if (!setup) return;
  const read = state.messages.filter(m => m.intent);
  let text = modelLine();
  if (read.length) {
    const average = read.reduce((sum, m) => sum + m.seconds, 0) / read.length;
    text += ` ${read.length} ${read.length === 1 ? "message" : "messages"} read, ${average.toFixed(1)}\u00a0s on average, ${read.filter(m => !m.unsure).length} with enough confidence to answer.`;
  }
  $("modelline").textContent = text;
}
function row(p, fresh) {
  const plus = p.kind === "topup" || p.kind === "in";
  const has = t => p.tags.split(" ").includes(t), parts = [when(p) + (p.fee ? `, ${rupees(p.fee)} fee` : "")];
  if (has("dup")) parts.push("second charge");
  if (has("short")) parts.push(`machine paid out ${rupees(p.amount - p.missing)}`);
  if (has("claimed")) parts.push(`${rupees(p.missing)} claimed back`);
  if (has("disputed")) parts.push("refund asked for");
  if (has("auto")) parts.push("automatic");
  if (p.reason) parts.push(p.reason);
  if (["refunded", "cancelled"].includes(p.status) || has("resolved") || has("claimed")) parts.push("✓ Resolved");
  const li = el("li", { className: "row" + (fresh ? " fresh" : ""), "data-kind": p.kind },
    el("div", { className: "chip" }, rosette(p, false, p.status)),
    el("div", {}, el("strong", { textContent: p.party }),
      el("span", { className: "sub" }, el("span", { className: `st ${p.status}`, textContent: STATUS[p.status] }), `, ${parts.join(", ")}`)),
    el("div", { className: "sum" + (VOID.has(p.status) ? " void" : ""), textContent: (plus ? "+" : "") + rupees(p.amount) }));
  const acts = p.actions.filter(x => x !== "refund" || p.tags.includes("dup"));
  if (acts.length) li.append(el("div", { className: "acts" }, ...acts.map(x => actionButton(x, p))));
  return li;
}
const labels = () => Object.values(setup.topics).flat();
function ticks(hit, waiting) {
  return el("div", { className: "ticks" + (waiting ? " wait" : ""), "aria-hidden": "true" },
    ...labels().map((l, i) => { const t = el("i", { className: l === hit ? "hit" : "" }); t.style.setProperty("--i", i); return t; }));
}
const percent = m => m.sure == null ? "" : `, ${Math.min(99, Math.floor(m.sure * 100))}% sure`;
function showTalk() {
  $("talk").replaceChildren(...state.messages.map(m => {
    if (m.role === "you") return el("p", { className: "you", textContent: m.text });
    const p = state.payments.find(x => x.id === m.payment);
    const box = el("div", { className: "reply" });
    if (m.intent) box.append(ticks(m.intent), el("p", { className: "read" }, el("span", { textContent: m.unsure ? "Closest label: " : "Read as " }),
      el("b", { textContent: m.intent }), el("span", { textContent: `${percent(m)}, ${m.seconds.toFixed(1)}\u00a0s` })));
    box.append(el("p", { textContent: m.text }));
    if (p && m.intent) box.append(el("div", { className: "slip", "data-kind": p.kind }, el("div", { className: "chip" }, rosette(p, false, p.status)),
      el("div", {}, el("b", { textContent: p.party }), el("br"), `${STATUS[p.status]}, ${when(p)}`), el("span", { className: "big", textContent: rupees(p.amount) })));
    const buttons = m.actions.map(x => actionButton(x, p));
    if (m.scenario) buttons.push(el("button", { type: "button", textContent: "Set one up", on: () => { choose(...m.scenario); go("pay"); $("paybtn").focus(); } }));
    if (buttons.length) box.append(el("div", { className: "acts" }, ...buttons));
    return box;
  }));
  $("talk").scrollTop = $("talk").scrollHeight;
}
function showTries() {
  const asked = new Map(state.messages.filter(m => m.role === "you").map(m => [m.text, m.created])), out = [];
  for (const p of state.payments) {
    if (/\b(retried|resolved)\b/.test(p.tags)) continue;
    const tag = ["dup", "short", "swallowed"].find(t => p.tags.split(" ").includes(t));
    const f = TRY[`${p.kind}:${tag || p.status}`];
    if (f && !out.includes(f(p)) && !(asked.get(f(p)) > p.created)) out.push(f(p));  // asked before this payment doesn't count
  }
  const most = state.messages.length ? 2 : 4;
  $("tries").replaceChildren(...[...out, ...ALWAYS.filter(t => !asked.has(t))].slice(0, most)
    .map(t => el("button", { type: "button", textContent: t, on: () => ask(t) })));
}
function showWall() {
  const read = state.messages.filter(m => m.intent), last = read.at(-1), used = new Set(read.map(m => m.intent));
  const say = $("wallsay");
  if (last) {
    const q = state.messages[state.messages.indexOf(last) - 1];
    say.replaceChildren(`It read “${q ? q.text : "your message"}” and picked `, el("mark", { textContent: last.intent }),
      ` in ${last.seconds.toFixed(1)} seconds${percent(last)}. That label is all the model returns. The app then finds the payment, writes the reply and offers the buttons.`);
  } else say.textContent = "Ask the help desk something, and the label it picks lights up here. That label is all the model returns. The app then finds the payment, writes the reply and offers the buttons.";
  $("topics").replaceChildren(...Object.entries(setup.topics).map(([t, list]) => el("div", {}, el("h3", { textContent: t }),
    el("ul", {}, ...list.map(l => el("li", { textContent: l, className: last?.intent === l ? "hit" : used.has(l) ? "used" : "" }))))));
}

// ---------- asking for help
let glow;
function askForHelp() {
  go("desk");
  const desk = document.querySelector(".desk");
  desk.scrollIntoView({ block: "nearest" });
  $("question").focus({ preventScroll: true });
  // A steady ring round the whole panel for 2 seconds. It doesn't move, so it suits reduced motion too.
  Object.assign(desk.style, { outline: "6px solid var(--mark)", outlineOffset: "-6px", boxShadow: "0 0 28px 8px var(--mark)" });
  clearTimeout(glow);
  glow = setTimeout(() => { desk.style.outline = desk.style.outlineOffset = desk.style.boxShadow = ""; }, 2000);
}
async function ask(text) {
  text = text.trim();
  if (busy) return;
  busy = $("askbtn").disabled = true;
  $("askerr").textContent = "";
  $("tries").replaceChildren();
  if (text) {
    $("talk").append(el("p", { className: "you", textContent: text }), el("div", { className: "reply" }, ticks(null, true), el("p", { textContent: "Reading…" })));
    $("talk").scrollTop = $("talk").scrollHeight;
  }
  try {
    show(await api("/api/ask", { text }));
    $("question").value = "";
  } catch (err) { if (state) show(state); $("question").value = text; $("askerr").textContent = err.message; }
  busy = $("askbtn").disabled = false;
}
$("askform").addEventListener("submit", e => { e.preventDefault(); ask($("question").value); });

// ---------- sections on a phone, and reset
function go(tab) {
  document.body.dataset.tab = tab;
  for (const b of document.querySelectorAll(".tabs button")) b.toggleAttribute("aria-current", b.dataset.go === tab);
  window.scrollTo(0, 0);
  if (tab === "desk") $("talk").scrollTop = $("talk").scrollHeight;
}
for (const b of document.querySelectorAll(".tabs button")) b.addEventListener("click", () => go(b.dataset.go));
$("reset").addEventListener("click", () => $("sure").showModal());
$("sure").addEventListener("close", async () => {
  if ($("sure").returnValue !== "yes") return;
  $("sure").returnValue = "";
  try { const s = await api("/api/reset", {}); state = null; show(s); drawNote(); } catch (err) { $("payerr").textContent = err.message; }
});

// ---------- start, and keep trying while the server is away
async function start() {
  try {
    setup = await api("/api/setup");
    const s = await api("/api/state");
    $("modelline").textContent = modelLine();
    radios($("kinds"), "kind", Object.keys(KIND).map(k => [k, KIND[k].name]), kind, v => choose(v));
    showComposer();
    show(s);
    $("paybtn").disabled = $("askbtn").disabled = false;
  } catch (err) {
    $("payerr").textContent = `${err.message} This page keeps trying on its own.`;
    setTimeout(start, 10000);
  }
}
drawWaves();
$("paybtn").textContent = "Connecting…";
$("paybtn").disabled = $("askbtn").disabled = true;
start();
