# 📶 Wi-Fi Check & Fix — Local Edition: The Complete Guide

### Slow Wi-Fi? Freezing calls? Speed test says one thing, real life says another?

**Wi-Fi Check & Fix (Local Edition)** finds the real problem, explains it in plain words, actually fixes it on your own PC and router, and proves every fix with before/after numbers. No pairing codes. No account. No cloud. No password ever leaves your PC.

Everything runs **inside your home, on your computer**:

| Piece | Address | Job |
|---|---|---|
| 🌐 **Local website** | `http://localhost:8080` | The dashboard you see and tap — speed test, DNS race, stability, diagnosis, fix plan, reports |
| 🛠️ **Auto-Fix Agent** | `http://127.0.0.1:8765` | The small program on your PC that applies fixes: sets DNS, restarts the router, verifies results |
| 📡 **Your router** | e.g. `192.168.0.1` | Touched only by the agent, only on your home network, only after you approve |

> **The one-line rule:** the website *measures and explains*, the agent *fixes*. A browser alone can never change your PC's DNS or restart your router — browser security blocks **every** website from doing that. So this edition puts a trusted helper, the agent, on your own PC to do the fixing safely. Anyone claiming a plain web page can do it alone is faking it.

*A hosted public version of the website also exists separately; this guide is only for the local edition that runs entirely on your PC.*

---

## 🗺️ How it works — the architecture in 30 seconds

```
┌──────────────────────────────┐        ┌──────────────────────────────┐        ┌─────────────────┐
│  🌐 LOCAL WEBSITE            │        │  🛠️ AUTO-FIX AGENT (your PC) │        │  📡 YOUR ROUTER │
│  http://localhost:8080       │        │  http://127.0.0.1:8765       │        │  192.168.0.1    │
│                              │  local │                              │  LAN   │                 │
│  Speed test • DNS race       │ ─────► │  "this PC only"              │ ─────► │  TP-Link etc.   │
│  Stability • Diagnosis       │  calls │  Applies fixes, logs, undo   │ ◄───── │                 │
│  Dashboard • Reports         │ ◄───── │                              │        │                 │
└──────────────────────────────┘        └──────────────────────────────┘        └─────────────────┘
```

Three parts, three trust zones:

1. **The local website** is served from your own PC at `http://localhost:8080`. `localhost` means "this computer itself" — it is not an internet address, and nobody outside your PC can open it.
2. **The agent** listens only on `127.0.0.1:8765` — again, "this computer itself." Nobody on the internet can reach it. It obeys only the exact website addresses on your allowed list (see *Allowed websites* below).
3. **Your router** is contacted only by the agent, only inside your home network, only after you approve a fix. Every change is logged, verified with a speed re-test, and reversible with **Undo**.

**Direct mode — no pairing codes, ever.** Earlier versions made you type pairing codes; that friction was removed. The agent simply runs *directly* for the exact website addresses you allowed, from your PC only. Start it, open the local site, and the Dashboard greets you with *"✓ Connected directly."*

---

## 📦 What you get

One folder, everything included:

```
wifi-complete/
├── start-everything.bat     ← double-click this; website + agent start together
├── website/                 ← the site, served locally at http://localhost:8080
└── agent/
    ├── agent.py             ← the Auto-Fix Agent (v1.3.1 in v23, v1.3.2 in v24)
    ├── run-agent.bat        ← start the agent alone
    └── README.md            ← the agent's own manual
```

Your saved router login and settings live in the agent's own config file on your PC. That file is **never inside the update zip**, so updating never wipes your login.

---

## 🚀 Install it — 3 minutes, one time

1. **Install Python 3** once from [python.org](https://www.python.org/downloads/) — tick **"Add python.exe to PATH"** on the installer's first screen. Skip this if Python is already installed.
2. **Unzip the complete package** anywhere — Desktop is fine. Keep the folder where it is; shortcuts can point to it.
3. **Double-click `start-everything.bat`.** Two things start together:
   - the **agent** at `http://127.0.0.1:8765`
   - the **website** at `http://localhost:8080`
   
   Keep the black console window open while you use it. Press **Ctrl+C** in that window to stop everything.
4. **Open `http://localhost:8080`** in your browser. The Dashboard should show *"✓ Connected directly"* with the agent version, gateway status, router family and PC DNS.
5. **Save your router login.** Dashboard → **Router login** → enter the router *admin* username/password → **Save on this PC**.
   - The admin login is often `admin` / printed on the router sticker. It is **not** your Wi-Fi password — they are different keys for different doors.
   - The password travels from your browser to the agent on your PC only. It is never stored in the browser, and the field clears itself after saving. The Auto-Fix locks clear and the plan reloads automatically.
6. **Tap Scan & build plan.** The agent checks your gateway, router family (for example TP-Link), PC DNS and nearby networks, then builds a plain-language fix plan.
7. **Approve & run** a fix. The agent speed-tests, applies the change, verifies it, speed-tests again, and shows **before → after** numbers.
8. Changed your mind? **Undo last fix** puts the previous setting back. Every action is written to the **Activity log**.

**Daily use after that:** double-click `start-everything.bat`, open `http://localhost:8080`, done. No codes, no second site, everything in one place.

> 💡 **Tip:** bookmark `http://localhost:8080`, or drag the address to your desktop as a shortcut. The site only answers while the agent window is running — that is by design, so nothing listens on your PC when you don't want it to.

---

## 🔐 Allowed websites — the heart of the security model

The agent obeys **only** exact website addresses on this list, and only from your PC:

- **Built-in addresses** (`http://localhost:8080`, `http://127.0.0.1:8080`, and the hosted Muse address) always work internally — and are **hidden from the user list**, so what you see is only what *you* added. In this local edition you normally never need to add anything: the local site is already trusted.
- **Any site you add** shows with a working **Remove** button. Removing works per-site: remove one address, the others stay allowed. Removing the site you are currently on asks for confirmation first, and the list updates immediately with a clear ✓ message.
- **Any other website is refused** with a plain explanation (HTTP 403 under the hood). A random site you visit cannot use your agent, cannot see your router, cannot do anything.
- **Adding** a site is deliberately stricter than removing one: only the local dashboard and built-in addresses can add. A web page must never be able to authorise *itself* to control your PC — otherwise any site you visit could. Removing is safe, so any already-allowed site may remove. Built-ins can never be removed.
- Non-local addresses must use **https**. Adding a site lets only that one site use the agent — it never shares your router password with anyone.
- Sensitive actions (fixes, undo, saving credentials) are rate-limited per website and written to the activity log.

---

## 🎛️ Every option, explained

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
| **Speed Test** | Browser fixes | Real download/upload speed + ping, measured live in the browser |
| **Find the problem** | Browser fixes | Guided quiz — everywhere or one room? one device or all? evenings only? — ending in a plain-language verdict |
| **Walk Test** | Browser fixes | Test this spot, walk, test again — beside-router vs far-corner numbers prove whether distance/walls are the problem |
| **Race DNS** | Browser fixes | Times Cloudflare (1.1.1.1), Google (8.8.8.8) and AdGuard (94.140.14.14) from your connection and crowns the fastest, with exact manual steps + copy buttons |
| **Check stability** | Browser fixes | 20 quick probes → median, jitter, spike spread, failed %. Verdict in plain words: *"Unstable — spikes like these cause freezes"* |
| **Record & re-test** | Browser fixes | Records your speed now, so any fix can be *proven* with a re-test instead of "feels faster?" |
| **Smart Report** | Report | One-page summary of everything measured. **Copy as text** or **Print** |
| **Set latest as baseline** | History | Pins today's results as the "before" picture for future comparisons |
| **Provider complaint → Generate** | Report | Builds a ready-to-send ISP complaint from your *measured* numbers — plan speed vs actual, spikes, drops — with a Copy button |
| **हिंदी toggle** | Header | Switches setup/privacy language between Hindi and English |

---

## 🩺 Reading your results like a pro

Real example from a real run on a 200 Mbps plan:

- **DNS race:** Cloudflare 34 ms · Google 66 ms · AdGuard unreachable → *set Cloudflare 1.1.1.1 (backup 1.0.0.1)*. Pages start loading sooner; raw download speed is unchanged — DNS fixes *responsiveness*, not bandwidth.
- **Stability:** median 80 ms · jitter 17 ms · **spike spread 1089 ms** · 0% failed → *unstable*. Freezes on calls are caused by those spikes, not by headline speed.
- **The separating test:** restart the router, then test **beside the router**. Fast beside it but slow in your room = Wi-Fi distance/walls (move the router, change channel/band, add a mesh point). Still slow beside it = line/router/ISP problem — and the generated complaint earns its keep.
- **Bufferbloat:** ping that explodes *while* downloading means one big download strangles every call and game. The speed test grades this; QoS/SQM on the router is the cure where supported.
- **2.4 GHz vs 5 GHz:** 5 GHz is faster but dies through walls and floors; 2.4 GHz reaches further at lower speed. A PC one floor away from the router often lives on 2.4 GHz whether you chose it or not — the Walk Test numbers will tell you.

---

## 🔄 Updating to a new version

1. Unzip the new complete package **over your existing folder**. Your saved router login and config are not inside the zip, so they are preserved automatically.
2. Close the old agent console window (Ctrl+C), then double-click `start-everything.bat` again.
3. Open `http://localhost:8080` → Dashboard should show the new agent version, login still saved, allowed sites unchanged.
4. Run **Scan & build plan** once to confirm everything still connects.

**Version notes:** v23 ships agent **v1.3.1** (per-site Remove fixed, built-in addresses hidden, all-in-one Dashboard). **v24** (agent v1.3.2) makes the DNS plan use your *exact race winner* — Cloudflare 1.1.1.1 when it wins — and the after-fix speed re-test runs twice with a median; a drop over 50% triggers a red warning with a prominent **Undo** button.

---

## 🛡️ Security & privacy — the full promise

- **Your router password stays on your PC.** It goes from your browser to the agent at `127.0.0.1` and is stored there. It is never sent to any cloud, never stored in browser storage, never shared with any other party.
- **Nothing listens to the internet.** The website binds to `localhost:8080` and the agent to `127.0.0.1:8765` — both mean "this computer itself." No visitor, no neighbour, no website can connect to yours.
- **Exact-origin allowlist.** Only the precise website addresses you approved may ask the agent to act. Lookalike domains, subdomains you didn't add, and random sites are refused.
- **No pairing codes to leak, no account to hack, no tracking.** Authorisation *is* the allowlist plus physical presence at your PC.
- **`192.168.0.1` is not your public address.** It is your router's private home-network address, the same number in lakhs of homes. Your public IP is never displayed anywhere.
- **Ethical by design.** The agent only ever touches **your own** router and PC, with your approval, one fix at a time. No deauthentication, no password guessing, no neighbour-Wi-Fi tricks — those were asked for once and refused, permanently.
- **Everything is logged and reversible.** Activity log for audit, Undo for regret.

### Honest limits

- The agent must be **running** for fixes. Close the console window and the website stops answering — start it again with `start-everything.bat`. (Browser-only tests also live on the local site, so they need the same window open in this edition.)
- It fixes **settings**, not physics: it cannot raise your ISP plan speed, repair a damaged line, or make 5 GHz pass through three floors. What it does is find the real cause, fix what is fixable, and give you measured proof for the rest.
- Router features vary by family. Anything your router cannot do safely, the plan explains instead of faking.

---

## 🧯 Troubleshooting — when something doesn't work

| Symptom | Likely cause | Fix |
|---|---|---|
| `http://localhost:8080` doesn't open | Agent/website window not running | Double-click `start-everything.bat` and keep the console window open |
| "Agent not answering" in the Dashboard | Agent stopped, or old window closed | Restart with `start-everything.bat`, then tap **Check connection** |
| `http://127.0.0.1:8765` doesn't open | Python missing or not on PATH | Reinstall Python 3 with **"Add python.exe to PATH"** ticked, then run again |
| Port 8765 or 8080 busy | Old copy still running | Close the old console window (Ctrl+C), then start again — only one copy at a time |
| Windows Firewall prompt | First run | Allow on **Private** networks only — never Public |
| Router login won't save / fixes stay locked | Wrong admin credentials (Wi-Fi password ≠ admin password), or gateway unreachable | Check the router sticker; confirm the router page (e.g. `http://192.168.0.1`) opens in your browser first |
| Remove button seems to do nothing | Agent older than v1.3.1 | Update the package and restart the agent; v1.3.1 fixed per-site removal |
| Speed dropped after a fix | A spike during the re-test, or the fix genuinely hurt | Re-test twice; if still bad, **Undo last fix**. v24 automates this with median-of-2 + warning |
| DNS race winner ≠ DNS the agent set | Known v23 bug: agent re-measured and could pick Google even when Cloudflare won your race | Fixed in **v24** — the plan now uses your exact race winner and names it on the card |
| Everything fast beside router, slow in my room | Distance, walls, floors, 5 GHz not reaching | Walk Test to prove it, then move the router higher/central, try the other band, change channel, or add a mesh/access point |
| Tests fine, calls still freeze in the evening | Peak-hour congestion or latency spikes | Live Monitor during a call + stability check; the numbers feed the ISP complaint generator |

---

## ❓ FAQ

**Do I need internet for the local site to open?**
The page itself is served from your PC, so it opens offline. The tests inside it — speed, DNS race, stability — measure your live connection, so those need internet to mean anything.

**What do `localhost` and `127.0.0.1` mean? Are they safe?**
Both mean "this computer itself." They are not internet addresses, they cannot be reached from outside, and they are exactly why your password and router stay private.

**Can another person use my agent or see my router?**
No. The agent answers only your PC and your allowed website addresses. There is no public link to share and nothing exposed to share it through.

**Is my router password sent anywhere?**
Only browser → agent on your PC. Not to any cloud, not stored in the browser, cleared from the form after saving.

**Which fixes can the agent apply automatically?**
DNS setting on the PC, router restart, and the plan items your router family supports — each shown with its reason, each approved by you, each verified with before/after numbers and undoable.

**What if I remove a site from Allowed websites?**
That site instantly loses agent access. Re-add it anytime from the local Dashboard. Removing one site never affects another, and built-ins can never be removed.

**Does it work on my phone or tablet?**
The agent runs on a Windows PC, so fixes are run from the PC. For the Walk Test, carry the PC/laptop to the bad corner, or note the spot and compare readings — the numbers are what matter.

**How do I stop everything?**
Press **Ctrl+C** in the console window, or just close it. Nothing keeps running in the background, nothing auto-starts with Windows unless you set that up yourself.

**How do I uninstall?**
Delete the folder. Your saved login/config file goes with it. If a fix changed your PC DNS and you want the old setting back first, use **Undo last fix** before deleting.

---

## ✅ Production checklist

- [ ] Python 3 installed with "Add to PATH" ticked
- [ ] `start-everything.bat` runs; `http://localhost:8080` opens; Dashboard shows **✓ Connected directly**
- [ ] Agent version confirmed (v1.3.1 on v23, v1.3.2 on v24); gateway reachable; router family detected
- [ ] Router login saved; Auto-Fix locks cleared
- [ ] **Scan & build plan** shows your plan; one fix approved; before/after numbers seen
- [ ] **Undo last fix** tested once, so you trust it before you need it
- [ ] Speed + stability + Walk Test recorded as baseline (**Set latest as baseline**)
- [ ] Allowed websites list shows only sites you added; built-ins hidden
- [ ] Bookmark/shortcut to `http://localhost:8080` saved for daily use

---

*Wi-Fi Check & Fix — Local Edition: measure honestly, fix safely, prove it with numbers. Everything on your PC, nothing in the cloud.* 📶
