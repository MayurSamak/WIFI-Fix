# 📶 Wi-Fi Check & Fix — The Complete Guide

### Slow Wi-Fi? Freezing calls? Speed test says one thing, real life says another?

**Wi-Fi Check & Fix** finds the real problem, explains it in plain words, and — with the Auto-Fix Agent on your own PC — actually fixes it and proves the fix with before/after numbers. No pairing codes. No account. No password ever leaves your PC.

This guide covers the **v23 pair** — two zip files, two different jobs, explained one after another:

| Package | What it is | Who it's for |
|---|---|---|
| 🌐 **`wifi-netlify-v23.zip`** | The public website. Drag-and-drop deploy on Netlify. Nothing installs on any PC. | Sharing with anyone. Testing speed, DNS and stability from any browser. |
| 🛠️ **`wifi-complete-v23.zip`** | The same website **plus** the Auto-Fix Agent that runs on your Windows PC and applies real fixes. | You, when you want automatic DNS fixing, router restart and guided repair — not just advice. |

> **The one-line rule:** the website *measures and explains*. The agent *fixes*. A browser alone can never change your PC's DNS or restart your home router — browser security blocks **every** website from doing that, and Netlify's cloud server cannot reach inside your home network. Anyone claiming otherwise is faking it. This product is honest about that line, and gives you both sides of it.

---

## 🗺️ How it works — the architecture in 30 seconds

```
┌─────────────────────────────┐        ┌──────────────────────────────┐        ┌─────────────────┐
│  🌐 WEBSITE (Netlify)       │        │  🛠️ AUTO-FIX AGENT (your PC) │        │  📡 YOUR ROUTER │
│                             │  HTTPS │                              │  LAN   │                 │
│  Speed test • DNS race      │ ─────► │  127.0.0.1:8765              │ ─────► │  192.168.0.1    │
│  Stability • Diagnosis      │  page  │  "this PC only"              │  admin │  TP-Link etc.   │
│  Dashboard • Reports        │ ◄───── │  Applies fixes, logs, undo   │ ◄───── │                 │
└─────────────────────────────┘        └──────────────────────────────┘        └─────────────────┘
        ▲                                        ▲
        │                                        │
   Any visitor,                            Only exact website
   any browser                             addresses YOU allowed
```

Three parts, three trust zones:

1. **The website** lives on Netlify. Anyone can open it. It runs tests *inside the visitor's own browser*, so every visitor measures **their own** connection — never yours.
2. **The agent** is a small program on **your** Windows PC. It listens only on `127.0.0.1` — an address that means "this computer itself." Nobody on the internet can reach it. It only obeys exact website addresses you have allowed (see *Allowed websites* below).
3. **Your router** is touched only by the agent, only on your home network, only after you approve a fix, and every change is logged and reversible with **Undo**.

**Direct mode — no pairing codes, ever.** Earlier versions made you type pairing codes; that friction was removed. Now the agent simply runs *directly* for the exact website addresses on your allowed list, from your PC only. Open the site, and if the agent is running and the site is allowed, everything just connects: *"✓ Connected directly."*

---

## 🌐 SECTION 1 — `wifi-netlify-v23.zip` (Website Only)

### What you get

A complete, public, production website in one zip (about 2.1 MB): `index.html`, `app.js`, `style.css`, hero media, and — cleverly — the downloadable agent (`downloads/wifi-agent-v1.3.1.zip`, 75 KB) with its SHA-256 checksum shown on the page, so your visitors can upgrade themselves to auto-fix without you sending them anything else.

### Deploy it (2 minutes, no coding)

1. Go to [Netlify](https://www.netlify.com) → your site → **Deploys**.
2. **Drag-and-drop `wifi-netlify-v23.zip`** onto the deploy area.
3. Done. Your address stays the same (for example `https://wifi-fix-dns.netlify.app`).
4. Share that link with anyone — family, friends, your whole apartment building. It works for every visitor, on phone or PC, with nothing to install.

### What every visitor can do — browser-only, zero install

| Feature | What it does | Why it matters |
|---|---|---|
| ⚡ **Speed Test** | Real download/upload speed + ping, measured live in the browser | Your plan may say 200 Mbps; this shows what you actually get, here, now |
| 🧭 **Find the problem** | A short guided quiz — everywhere or one room? one device or all? evenings only? random drops? — ending in a plain-language verdict | Separates "weak Wi-Fi signal" from "ISP line problem" from "one bad device" before you change anything |
| 🚶 **Walk Test** | Test this spot, walk, test again — compare beside-router vs far-corner numbers | Proves whether distance/walls are the problem. The single most useful test in home Wi-Fi |
| 🏁 **Race DNS** | Times Cloudflare (1.1.1.1), Google (8.8.8.8) and AdGuard (94.140.14.14) from *your* connection and crowns the fastest | DNS is the phonebook of the internet. A slow one makes every page *start* loading late, even on a fast line |
| 📈 **Check stability** | 20 quick latency probes → median, jitter, spike spread, failed % | A connection can be "fast" yet freeze on calls. Spikes and jitter are the hidden cause — this exposes them |
| 🔁 **Record & re-test** | Records your speed now, so any fix can be *proven* with a re-test | No more "feels faster?" — numbers before, numbers after |
| 🧙 **Setup in 5 steps** | A wizard with auto-detect ticks: download agent → run it → allow this website → save router login → scan & fix. Includes troubleshooting for every step | A brand-new user goes from link to auto-fix without asking you anything |
| ⬇️ **Download Agent** | One button downloads the agent zip from the site itself, checksum shown with a Copy button | Public-ready: your visitors self-serve the upgrade |
| 🔒 **Privacy section** | Plain-words promise: password only to your own PC, visitors see only their own agent | Trust, stated where users actually worry |
| 🇮🇳 **Hindi/English toggle** | Setup + privacy headings switch language | Built for real Indian homes, not just engineers |
| 📱 **Mobile responsive** | Full layout works in phone portrait | Most people test Wi-Fi standing in the bad corner with a phone |

### What Section 1 honestly cannot do

- ❌ **Change your PC's DNS automatically.** Browsers are forbidden from touching system network settings.
- ❌ **Restart your router or change router settings.** Netlify's server is in a data centre; your router is in your home. There is no path between them — and there shouldn't be.
- ✅ Instead, the site gives you the *exact* manual steps with copy buttons (for example: *"Fastest here: Cloudflare — set DNS to 1.1.1.1, backup 1.0.0.1. On Windows: Settings → Network → Wi-Fi → your network → DNS server assignment → Manual…"*).

Want those steps done *for* you, automatically? That's Section 2.

### Privacy for public sharing — read this before you share

When another person opens your website:

- They see **their own** gateway and **their own** agent status — or "agent not answering" if they haven't installed it.
- They **cannot** see your IP address, your router, or your password. There is no server collecting anything; the site is static files.
- The line *"gateway 192.168.0.1 reachable"* is **not your public address**. `192.168.0.1` is a private home-network address used by lakhs of homes. Your public IP is never shown anywhere.

---

## 🛠️ SECTION 2 — `wifi-complete-v23.zip` (Website + Auto-Fix Agent)

### What you get

Everything in Section 1, **plus** the local half of the product:

```
wifi-complete/
├── start-everything.bat     ← double-click this; website + agent start together
├── website/                 ← the same site, served locally at http://localhost:8080
│   └── downloads/           ← agent zip your visitors can download
└── agent/
    ├── agent.py             ← the Auto-Fix Agent (v1.3.1)
    ├── run-agent.bat        ← start agent alone
    └── README.md            ← agent's own manual
```

### Install it (3 minutes, one time)

1. **Python 3** once from [python.org](https://www.python.org/downloads/) — tick **"Add python.exe to PATH"** on the installer's first screen. (Skip if already installed.)
2. **Unzip `wifi-complete-v23.zip`** anywhere — Desktop is fine. Updating later? Unzip the new version *over* the old folder; your saved router login and config are **not inside the zip**, so they are preserved automatically.
3. **Double-click `start-everything.bat`.** Two things start: the agent at `http://127.0.0.1:8765` and the website locally at `http://localhost:8080`. Keep the black console window open while you use it; press **Ctrl+C** there to stop.
4. **Allow your Netlify website (first time only).** Open `http://localhost:8080` → **Dashboard** → **Allowed websites** → add your Netlify address (e.g. `https://wifi-fix-dns.netlify.app`) → **Add website**.
   - *Why this one local step?* Security. A hosted page must never be able to authorise *itself* to control your PC — otherwise any website you visit could do it. You, sitting at your PC, grant the permission once. After that, everything happens inside the Netlify site.
5. **Save your router login.** Open your Netlify site → **Dashboard** → **Router login** → enter the router *admin* username/password (often `admin` / printed on the router sticker — this is **not** your Wi-Fi password) → **Save on this PC**.
   - The password travels browser → `127.0.0.1` agent on your PC only. Never to Netlify. Never stored in the browser. The field clears itself after saving, the Auto-Fix locks clear, and the plan reloads.
6. **Scan & build plan.** Tap it. The agent checks your gateway, router family (e.g. TP-Link), PC DNS and nearby networks, then builds a plain-language fix plan.
7. **Approve & run** a fix. The agent speed-tests, applies the change, verifies it, speed-tests again, and shows **before → after** numbers.
8. Changed your mind? **Undo last fix** puts the previous setting back. Every action is written to the **Activity log**.

From then on, daily use is: start the agent, open your Netlify site, and the Dashboard greets you with *"✓ Connected directly. Agent v1.3.1 is running · gateway reachable · router login saved · router family tplink · PC DNS …"* — no codes, no second website, all in one place.

### 🔐 Allowed websites — the heart of the security model

The agent obeys **only** exact website addresses on this list, and only from your PC:

- **Built-in addresses** (`http://localhost:8080`, `http://127.0.0.1:8080`, `https://muse.ai`) always work internally — and are **hidden from the user list**, so what you see is only what *you* added.
- **Your added sites** each show with a working **Remove** button. Removing works per-site: remove one Netlify address, the other stays allowed. Removing the site you're currently on asks for confirmation first, and the list updates immediately with a clear ✓ message.
- **Any other website is refused** with a plain explanation (HTTP 403 under the hood). A random site you visit cannot use your agent, cannot see your router, cannot do anything.
- **Adding** a site is deliberately stricter than removing one: only the local dashboard/built-in addresses can add. Removing is safe, so any already-allowed site may remove. Built-ins can never be removed.
- Non-local addresses must use **https**. Adding a site lets only that one site use the agent — it does not share your router password with anyone, ever.
- Sensitive actions (fixes, undo, saving credentials) are also rate-limited per website, and state-changing calls are logged.

### 🎛️ Every option, explained

| Option | Where | Purpose — what it actually does |
|---|---|---|
| **Check connection** | Dashboard / Router fixes | Pings the agent and reports version, gateway, login-saved state, router family, PC DNS. Your first tap when anything looks off |
| **Router login → Save on this PC** | Dashboard | Stores router admin credentials in the agent on your PC, unlocking router fixes. Show/hide toggle, autocomplete off, field cleared after save |
| **Allowed websites → Add / Remove** | Dashboard | Grants or revokes which exact sites may use your agent (see security model above) |
| **Scan & build plan** | Dashboard / Auto-Fix | Diagnoses gateway, DNS, router and nearby networks; produces the fix list with plain-language reasons |
| **Approve & run** (per fix) | Auto-Fix plan | Applies one fix with before/after speed proof. Nothing runs without your approval |
| **Compare DNS** | Auto-Fix | Agent-side DNS comparison to pick the fastest resolver for *your* line |
| **Agent speed test** | Auto-Fix | Speed measured by the agent on the PC — the before/after yardstick for fixes |
| **Undo last fix** | Auto-Fix | Reverts the most recent change to its previous setting. "Nothing to undo" is reported honestly |
| **Activity log** | Auto-Fix | Every fix, undo and credential save, timestamped. Your audit trail |
| **Live Monitor → Start/Stop** | Auto-Fix | Watches latency live so you can catch spikes as they happen |
| **Race DNS** | Browser fixes | Browser-side DNS race (Cloudflare/Google/AdGuard) with manual steps + copy buttons |
| **Check stability** | Browser fixes | 20 probes → median/jitter/spike spread. Verdict in plain words: *"Unstable — spikes like these cause freezes"* |
| **Record & re-test** | Browser fixes | Baseline now, compare after any change |
| **Smart Report** | Report | One-page summary of everything measured. **Copy as text** or **Print** |
| **Set latest as baseline** | History | Pins today's results as the "before" picture for future comparisons |
| **Provider complaint → Generate** | Report | Builds a ready-to-send ISP complaint from your *measured* numbers — plan speed vs actual, spikes, drops — with a Copy button |
| **हिंदी toggle** | Header | Switches setup/privacy language |
| **Download Agent + Copy checksum** | Setup wizard | For your visitors: agent zip + SHA-256 to verify the download is genuine |

### 🩺 Reading your results like a pro

Real example from a real run on a 200 Mbps plan:

- **DNS race:** Cloudflare 34 ms · Google 66 ms · AdGuard unreachable → *set Cloudflare 1.1.1.1 (backup 1.0.0.1)*. Pages start loading sooner; raw download speed is unchanged — DNS fixes *responsiveness*, not bandwidth.
- **Stability:** median 80 ms · jitter 17 ms · **spike spread 1089 ms** · 0% failed → *unstable*. Freezes on calls are caused by those spikes, not by headline speed.
- **The separating test:** restart the router, then test **beside the router**. Fast beside it but slow in your room = Wi-Fi distance/walls (move router, change channel/band, add a mesh point). Still slow beside it = line/router/ISP problem (the generated complaint earns its keep).
- **Bufferbloat:** ping that explodes *while* downloading means one big download strangles every call and game. The speed test grades this; QoS/SQM on the router is the cure where supported.
- **2.4 GHz vs 5 GHz:** 5 GHz is faster but dies through walls and floors; 2.4 GHz reaches further at lower speed. A PC one floor away from the router often lives on 2.4 GHz whether you chose it or not — the Walk Test numbers will tell you.

### 🔄 Updating to a new version

1. Unzip the new **complete** package over your existing folder (saved login/config preserved).
2. Close the old agent window, run `start-everything.bat` again — Dashboard should show the new agent version.
3. Drag-drop the new **netlify** zip onto your Netlify site. Address stays the same; if it's already allowed, nothing else to redo.

---

## 🛡️ Security & privacy — the full promise

- **Your router password stays on your PC.** It is sent from your browser directly to the agent at `127.0.0.1` and stored there. It is never sent to Netlify, never stored in browser storage, never shared with any other party.
- **The agent is unreachable from the internet.** It binds to loopback only (`127.0.0.1:8765`). `127.0.0.1` and `localhost` both mean "this computer itself" — they are not internet addresses, and no visitor can connect to yours.
- **Exact-origin allowlist.** Only the precise website addresses you approved may ask the agent to act. Lookalike domains, subdomains you didn't add, and random sites are refused.
- **No pairing codes to leak, no account to hack, no tracking.** Direct mode removed the code-typing trap entirely; authorisation *is* the allowlist plus physical presence at your PC for the one-time add.
- **Ethical by design.** The agent only ever touches **your own** router and PC, with your approval, one fix at a time. No deauthentication, no password guessing, no neighbour-Wi-Fi tricks — those were asked for once and refused, permanently.
- **Everything is logged and reversible.** Activity log for audit, Undo for regret.
- **Public sharing is safe.** Visitors run tests against their own connection and, if they install the agent, their own router. Your deployment exposes nothing of yours.

## 🧯 Troubleshooting — when something doesn't work

| Symptom | Likely cause | Fix |
|---|---|---|
| "Agent not answering" on the Netlify site | Agent not running, or site not yet allowed | Run `start-everything.bat`; then one-time add of the Netlify address from `http://localhost:8080` → Dashboard → Allowed websites; tap **Check connection** |
| `http://127.0.0.1:8765` doesn't open | Agent window closed, or Python missing/not on PATH | Reinstall Python 3 with "Add to PATH" ticked; run `run-agent.bat` again and keep the console open |
| Port 8765 busy | Old agent still running | Close the old console window (Ctrl+C), then start again |
| Windows Firewall prompt | First run | Allow on **Private** networks only — never Public |
| Remove button seems to do nothing | Agent older than v1.3.1 | Update to the v23 complete package and restart the agent; v1.3.1 fixed per-site removal from the Netlify page |
| Router login won't save / fixes stay locked | Wrong admin credentials (Wi-Fi password ≠ admin password), or gateway unreachable | Check the router sticker; confirm you can open the router page (e.g. `http://192.168.0.1`) in your browser first |
| Speed dropped after a fix | A spike during the re-test, or the fix genuinely hurt | Re-test twice; if still bad, **Undo last fix**. (v24 automates this: median-of-2 re-test + red warning + prominent Undo) |
| DNS race winner ≠ DNS the agent set | Known v23 bug: agent re-measured and could pick Google even when Cloudflare won your race | Fixed in **v24** — plan now uses your exact race winner (e.g. Cloudflare 1.1.1.1) and names it on the card |
| Tests work but router fixes locked on phone/tablet | Agent runs on a PC; phones can't host it | Use the phone for browser tests/Walk Test; run fixes from the PC |
| Everything fast beside router, slow in my room | Distance, walls, floors, 5 GHz not reaching | Walk Test to prove it, then: move router higher/central, try the other band, change channel, or add a mesh/access point |

## ❓ FAQ

**Do I need both zips?**
Only if you want auto-fix. Website alone = measure, diagnose, guided manual steps. Website + agent = fixes applied for you with proof.

**Can the agent be hosted on Netlify so my PC runs nothing?**
No — and this is physics, not a missing feature. Code on Netlify runs in Netlify's data centre; it cannot reach your home router or change your PC's DNS. The agent *must* live on a device inside your home network. What v23 gives you instead: the website carries the agent download, so every visitor can self-install in minutes.

**Will other users see my address or use my router?**
No. Each visitor's browser talks to *their own* PC. Your agent answers only your PC and your allowed sites.

**What does "gateway 192.168.0.1" mean? Is that my IP leaking?**
It's your router's private home address — the same number in lakhs of homes. Your public IP is never displayed.

**Is my router password sent anywhere?**
Only browser → your PC agent. Not to Netlify, not to any cloud, not stored in the browser.

**Which fixes can the agent apply automatically?**
DNS setting on the PC, router restart, and the plan items your router family supports — each shown with its reason, each approved by you, each verified and undoable. Anything it cannot do safely, it explains instead of faking.

**What if I remove my Netlify site from Allowed websites?**
That site instantly loses agent access; browser tests keep working. Re-add it anytime from the local dashboard. Removing one site never affects another.

**Does it work for my visitors on their own routers?**
Yes — that's the public-ready design: 5-step wizard, in-site agent download with checksum, one-time allow step explained in plain words, Hindi/English toggle.

## 🚀 Version notes — where v23 sits

- **v23 (this guide):** public-ready pair. All-in-one Dashboard (router login inside the site, no link-outs), built-in addresses hidden, per-site Remove fixed (agent v1.3.1), setup wizard, privacy section, 146 agent tests passing.
- **v24:** DNS plan uses your *exact race winner* (Cloudflare 1.1.1.1 when it wins), speed re-test runs twice with median, >50% drop triggers a red warning with prominent Undo.
- **v26:** Netlify-only edition — agent UI removed entirely for a pure measure-diagnose-guide site: full check, bufferbloat grade, guided fix cards with copy buttons, ISP complaint generator. Choose v26 if you never want a PC component; choose v23/v24 if you want real auto-fix.

## ✅ Production checklist

**Owner (you):**
- [ ] Netlify site deployed from `wifi-netlify-v23.zip`, link opens on phone + PC
- [ ] Complete package unzipped, `start-everything.bat` runs, Dashboard shows agent **v1.3.1**
- [ ] Netlify address added once from `localhost:8080`; only your added sites listed
- [ ] Router login saved; locks cleared; **Scan & build plan** shows your router family
- [ ] One fix approved, before/after numbers seen, **Undo** tested once
- [ ] Speed + stability + Walk Test recorded as baseline

**Sharing publicly:**
- [ ] Share the Netlify link only — never your agent folder or saved config
- [ ] Tell visitors: tests work instantly; auto-fix needs the 5-step agent setup on their own PC

---
