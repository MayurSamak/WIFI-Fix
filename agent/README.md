# Wi-Fi Auto-Fix Agent

A small program you run on **your own Windows PC** that actually fixes
Wi-Fi problems on **your own router** — automatically, not just advice.
It works with the **Wi-Fi Check & Fix** website: the website finds and
explains the problem, this agent applies the fix on your router and
proves it worked with before/after speed tests.

It is built the way an ethical cybersecurity person would build it:
it only ever touches your own network, it never attacks anything,
and every change is logged and reversible.

---

## First run (Windows, 3 minutes)

1. Install **Python 3** once from https://www.python.org/downloads/
   — tick **"Add python.exe to PATH"** on the installer's first screen.
2. Double-click **`run-agent.bat`** in this folder.
3. Your browser opens the agent dashboard at `http://127.0.0.1:8765`.
   (That address means "this PC only" — nobody else can reach it.)
   There are no pairing codes: the agent runs directly for
   allowed website addresses (see "Direct mode" below).
4. In the dashboard, enter your **router admin username/password**
   (the one for your router's settings page, often `admin` / something
   printed on the router sticker) and click **Save on this PC**.
5. Click **"Scan & build my fix plan"**. You will see your nearby
   networks, a plain-language verdict, and a list of fixes.
6. Click **Approve & run** on a fix. The agent runs a quick speed
   test, applies the change on your router, verifies it, runs the
   speed test again, and shows you the before → after numbers.
7. Changed your mind? **Undo last fix** puts the previous setting back.

Keep the black console window open while you use the agent.
Press **Ctrl+C** there to stop it.

## Direct mode — no pairing codes (v1.3.0)

There is nothing to pair and no code to type. The agent runs
**directly** for exact website addresses you allow, from this PC
only. A request is accepted only when it comes from this PC
(loopback) **and** from one of:

- this agent's own dashboard page,
- an **allowed website address** — the built-ins
  `http://localhost:8080`, `http://127.0.0.1:8080` and
  `https://muse.ai`, plus any address you add yourself, or
- a local tool on this PC sending no website address (those
  state-changing calls are written to the activity log).

Any other website gets a clear refusal: *"This website address is
not allowed to use the agent. Open the agent dashboard on this PC
→ Allowed websites → add <address>."* Sensitive actions (fixes,
undo, saving credentials, monitor control, physical-restart
result) are also rate-limited to 60 per minute per website.

**Exact flow (local website):**

1. Start the agent (`run-agent.bat`, as administrator) and keep its
   black console window open. The console lists the allowed
   websites and the dashboard address.
2. Open the website at **http://localhost:8080** (via `run-local.bat`
   — not by double-clicking `index.html`). It connects directly —
   no Generate code, no PIN, nothing to paste. The status line
   should turn green with your agent version and gateway.
3. Tap **Scan & build plan**. Each website request appears in the
   agent's console window as a line like
   `[23:15:02] API GET /plan origin=http://localhost:8080` — if the
   website ever says the agent is not answering, those lines (or
   their absence) tell you whether requests are arriving at all.

**Using Netlify (or any https host):**

1. Deploy the website and copy its address, e.g.
   `https://mywifi.netlify.app`.
2. Open the agent dashboard on this PC (`http://127.0.0.1:8765`)
   → **Allowed websites** → paste the address → **Add website**.
3. Open your deployed site. Every function runs directly.

Only the agent dashboard on this PC (or a built-in website) can
ADD to the allowed list — a website you added can never add
another one. Removing only shrinks access, so any already-allowed
website can remove an added address (agent v1.3.1+, Interface v22:
the Remove button works on the hosted all-in-one site, per-address —
removing one site never removes another). Addresses must be exact (scheme + host + port, no
wildcards, no paths); non-local addresses must use https. Removing
an address takes effect immediately.

If the website says it is not allowed: confirm the agent console
window is still open, and check the address in **Allowed
websites** matches the site's address exactly (including
`https://` and any port). The website's `/status` check reports
`origin_allowed` so the site itself can tell you which address to
add.

**The security trade-off, plainly:** Pairing codes were removed at
the owner's request; protection now = the agent only obeys his
exact website addresses from his own PC, everything logged and
undoable. Random websites have a different address and are refused
before anything runs; the agent still binds to `127.0.0.1` only,
so nothing off this PC can reach it at all. Old pairing endpoints
answer `410 pairing_removed` with a pointer to Allowed websites,
and an old `X-Pair-Token` header from an older website version is
simply ignored.

## The security model — plain words

- **Your network only.** The agent finds your router's local address
  (like `192.168.1.1`) and refuses to talk to any non-local address.
  It cannot be pointed at someone else's router.
- **Only your websites can drive it.** Direct mode: the agent
  obeys only the exact website addresses in **Allowed websites**
  (plus its own dashboard and local tools on this PC), and only
  from this PC. State-changing local-tool calls are audit-logged
  (`direct_local_access`) and sensitive endpoints are rate-limited
  (60/minute).
- **Your password stays home.** The router password you type is saved
  in `wifi-autofix-config.json` in this folder, on this PC, and is
  sent only to your router on your home network when you run a fix.
  It is never sent to the website, to Muse, or anywhere else.
  (It is stored as plain text in that local file — that's why the
  file stays on your PC and the agent binds to `127.0.0.1` only.
  Anyone with access to your Windows account could read it, the same
  as a password saved in a text file. Delete the file any time to
  forget the password.)
- **No attacks, ever.** No deauthentication, no password guessing,
  no WPS PIN attacks, no scanning neighbours beyond the network list
  Windows itself shows you (`netsh wlan show networks`).
- **No spying.** No telemetry or analytics. The only outbound
  connections are: your router (LAN), Cloudflare's speed-test servers
  (to prove fixes worked), public DNS resolvers (to time them), and —
  only while the live monitor is on — TCP connect probes to
  `1.1.1.1` port 443 (latency timing only, no data sent).
- **Logged and reversible.** Every change writes a line to
  `wifi-autofix-log.jsonl` with the time, the action, and the
  before/after values. Channel, router DNS, PC DNS and WPS changes
  can be undone with one click.
- **Fail-safe.** If the agent doesn't recognize your router's admin
  pages, it does read-only diagnostics and says so — it never
  blindly submits forms it couldn't parse and verify.
- **Dry-run mode:** start with `run-agent.bat --dry-run` (or
  `python agent.py --dry-run`) and fixes only *report* what they
  would do. Nothing changes.

## What each fix does

| Fix | What happens |
|---|---|
| Move 2.4 GHz to the quietest channel | Scans nearby networks, scores channels 1/6/11 by overlap + signal, sets the quietest, verifies, speed-tests before/after |
| Move 5 GHz to the quietest channel | Same for the faster 5 GHz band |
| Turn on the 5 GHz band | Enables 5 GHz if your router has it off (faster at close range) |
| Use the fastest DNS resolver | Times Cloudflare (1.1.1.1), Google (8.8.8.8) and Quad9 (9.9.9.9) from your connection, sets the fastest on the router |
| Set fastest DNS on this PC (router locks DNS) | Same measurement, but sets the winner on this PC's network adapter instead — see below |
| Turn off WPS (safer) | WPS PIN mode has known weaknesses; off is safer and doesn't affect normal use |
| Restart the router | Finds the router's own restart control (with patient budgets for slow ISP routers), verifies the router went offline and came back with a fresh login, and re-tests speed. If the admin pages are too slow to reach, switches to a guided physical restart (30 s unplug countdown + automatic re-test) |
| Security check (read-only) | Reports WPS state, Wi-Fi encryption strength (flags WEP/TKIP/old WPA), whether your admin password is still a factory default, remote-management and firmware notes |
| Fix bufferbloat (SQM / QoS caps) | If ping explodes while downloading, sets SQM caps at ~90% of measured speed (OpenWrt directly; other routers get exact values to enter) |
| Line stability check (read-only) | Three quick speed tests; reports whether your line speed is steady or swinging |

## Advanced diagnostics (v1.2.0)

The speed test now measures much more than raw Mbps:

- **Bufferbloat grade (A–F).** Bufferbloat is why calls and games lag
  while someone downloads: the router queues too much data, so ping
  explodes under load. The agent measures ping idle, then again
  *during* the download, and grades the increase: **A** under 5 ms
  added, **B** under 30, **C** under 60, **D** under 200, **F** 200+.
  Grades D/F add a fix to your plan: **SQM** (Smart Queue Management)
  caps bandwidth at ~90% of your measured speed so the queue stays
  short. On **OpenWrt** the agent sets SQM directly and verifies it;
  on TP-Link/Netgear/D-Link/ASUS/ISP routers it gives you the exact
  cap values and where to enter them (QoS pages) instead of guessing.
- **Readiness verdicts.** From your measured numbers: Online gaming,
  Video calls (HD), 4K streaming, Large downloads — each **Great /
  OK / Struggles** with the one number that decided it (e.g. "upload
  1.9 Mbps — HD calls want 5+").
- **Live monitor.** Start it in the dashboard to watch latency every
  2 seconds: your router vs the internet, drawn as a live chart with
  spikes marked. It uses **TCP connect timing** (an honest stand-in
  for ping — real ICMP ping needs admin privileges), keeps the last
  ~4 minutes, and stops itself after 30 minutes. Router line spiking
  alone = Wi-Fi/local problem; both spiking together = line/ISP.
- **Consistency score.** Each speed run reports min/typical/max
  download and a stability %. Across runs (the agent keeps your last
  20), if your worst run is under 40% of your typical speed the plan
  flags an **unstable line** — evidence worth taking to your provider.

## When your router locks DNS — the PC DNS fix

Some ISP routers (many fiber/ONT boxes) simply don't expose a DNS
setting. When the agent verifies that — it logs in and finds no DNS
form — it stops offering the router DNS fix and offers **"Set fastest
DNS on this PC"** instead. That fix:

- measures Cloudflare/Google/Quad9 from your connection and picks the
  fastest (same measurement as the router fix),
- sets it on **this PC's active network adapter** with Windows'
  built-in `netsh` (`netsh interface ip set dns … static …`), then
  re-reads the setting to verify it stuck, and flushes the DNS cache,
- speeds up **page starts** (the "looking up…" pause). It does **not**
  change your raw download speed — the agent says so on the card, and
  its before/after speed test will show roughly the same Mbps,
- affects **only this PC**. Other phones/laptops keep using the
  router's DNS until you run the agent there too,
- **needs administrator rights**: Windows refuses adapter DNS changes
  otherwise. If you see "needs administrator rights", close the
  agent, right-click `run-agent.bat` → **Run as administrator**, and
  run the fix again. Nothing is changed when Windows refuses,
- is fully undoable: **Undo last fix** restores your previous servers,
  or switches the adapter back to automatic (DHCP) DNS if that's what
  you had.

Your current PC DNS is shown in the dashboard's Status card.

## Router support — honest status

The agent recognizes admin-page families and drives them through a
parse-then-submit form engine (it reads the actual settings form,
changes one value, submits, then re-reads to verify):

- **TP-Link** (classic `/userRpm/` admin): implemented — channel,
  WPS, DNS, restart.
- **Netgear**: implemented — channel, WPS, DNS, restart.
- **D-Link**: implemented — channel, WPS, DNS, restart.
- **ASUS**: implemented — channel, WPS, DNS, restart.
- **OpenWrt (LuCI)**: implemented — login + wireless/DNS pages.
- **ISP ONT/fiber routers** (Huawei/ZTE/FiberHome-style, including
  ISP-branded pages): detection (login-page signatures + URL shapes,
  cached after first success) and read-only diagnostics implemented;
  restart is attempted through the ONT's own reboot control with
  patient budgets for slow admin pages, verified by the router
  going offline and returning. Other changes attempted only when a
  settings form is clearly identifiable, otherwise the agent says
  "not supported on this router" instead of forcing it. If the
  admin pages are too slow to reach at all, the restart fix becomes
  a guided physical restart (countdown + automatic re-test) instead
  of an error.
- **Unknown routers**: read-only diagnostics + speed/DNS tests;
  fixes report "not supported" rather than guessing.

⚠️ **First-run verification needed:** the router-action code is
implemented and unit-tested for its logic (form parsing, congestion
scoring, auth, safety guards), but it has **not yet been run against
your specific router** — that happens on your first run. Every action
verifies its own result and reports honestly if verification fails.
Some newer TP-Link models use an encrypted login page; on those, the
agent will report that login isn't supported yet instead of guessing.

## Honest limits

- Some ISP-locked routers refuse setting changes or hide them. The
  agent detects this and tells you plainly; it cannot override an
  ISP lock (and shouldn't).
- If the problem is the internet line itself (slow even standing next
  to the router), no router setting can fix it — the agent's
  before/after numbers give you proof to take to your provider.
- Channel scanning uses Windows `netsh`, so channel fixes need
  Windows. Speed/DNS tests and the dashboard work anywhere Python 3
  runs.
- The agent must be running (console window open) for the website to
  reach it. Closing the window stops it completely.

## Troubleshooting

- **A fix is "🔒 Locked" / says "Router login not saved yet"?**
  Since v1.2.6, fixes that need your router login (channels, router
  DNS, 5 GHz, WPS, restart, bufferbloat) check for a saved login
  *before* touching the router. If none is saved, the plan shows
  them locked with the reason, and running one returns the same
  guidance instantly instead of timing out: open this dashboard →
  **Router login** → enter your router admin username/password →
  **Save on this PC** → run the fix again. The security check still
  runs without a login, but only its scan-based parts (Wi-Fi
  encryption) — router-page checks (WPS, firmware, remote
  management) are marked "couldn't read" until the login is saved.
  PC-side fixes (PC DNS, stability check) never need the login.
  Once the login is saved, the next Scan/plan also identifies your
  router family, so Status stops showing "unknown".
- **Status stuck on "Loading…"?** The dashboard now protects itself:
  status requests time out after 5 seconds, retry, and then show a
  plain "The agent isn't answering" card with a Retry button instead
  of spinning forever. If you see that card: (1) check the black
  console window is still open and shows `Self-check /status OK`;
  (2) close **all** agent console windows (an old agent still holding
  port 8765 is the usual cause after an update — the new launcher
  detects this and says so); (3) run `run-agent.bat` again and
  hard-refresh the dashboard tab (Ctrl+F5). The console prints each
  startup step with a timestamp, so if it hangs, the last line shows
  exactly where — paste those lines when asking for help. Since
  v1.2.2 the status endpoint itself answers in well under 2 seconds
  even when Windows network tools (netsh) or the router are slow:
  slow details are filled in from a background check and the Status
  card refreshes itself when they arrive.
- If a fix says **"the router didn't answer in time"**, your router's
  admin pages are slower than the agent's time budget (common on ISP
  routers). Nothing was changed. The agent treats that setting as
  unavailable and offers the PC-side alternative where one exists
  (e.g. PC DNS); re-running the check when the router is less busy,
  or restarting the router first, often lets it answer. Saving your
  router login again clears the cached verdict so the agent re-checks.
- **Restart says the admin pages are too slow?** Since v1.2.3 the
  restart fix is patient: family detection and login get their own
  45 s budgets (detection is cached after the first success), the
  restart-control search gets 60 s with a fresh-session retry
  halfway, and one slow page never aborts the search. The dashboard
  shows live progress ("Looking for the restart control…",
  "waiting for router to come back (Xs)") and the result shows
  offline/back timings. Success means: router unreachable for at
  least 10 s, then answering again, then a fresh login verified.
  If the admin pages still can't be reached, the fix switches to a
  **guided physical restart**: unplug, tap the countdown button,
  wait 30 s, plug back in — the agent watches for the router's
  return and re-tests speed automatically. Either way the restart
  outcome is verified, never a bare timeout error. The agent never
  submits a factory-reset control; if your router only exposes one,
  it falls back to the physical restart.

## Files in this folder

- `agent.py` — the whole agent (Python 3 standard library only;
  nothing to pip-install)
- `run-agent.bat` — Windows launcher with friendly Python guidance
- `tests/test_agent.py` — unit tests (143 tests: parsers, congestion
  scoring, safety guards, direct-mode origin auth, PC-DNS set/undo/plan
  fallback, bufferbloat grading, readiness rules, monitor,
  consistency, SQM form handling, live DNS/speed probes, v1.2.1
  slow-router timeout discipline, v1.2.2 status fast-path — /status
  under 2 s with hung network tools, bind-conflict handling,
  dashboard robustness checks — v1.2.3 slow-ONT restart: family
  detection caching, reboot-control finding with factory-reset
  exclusion, down-and-return verification, and the guided
  physical-restart fallback — v1.2.4 website connectivity:
  local-origin CORS allowlist with Private-Network preflight
  support, POST aliases for read routes, and console request
  logging — v1.2.6 credential gating: login pre-checks, plan
  locking, terminal progress — v1.2.9 Private-Network opt-in on
  actual responses too — and v1.3.0 direct mode: pairing codes
  removed; origin allowlist (built-ins + owner-added https origins
  for Netlify-style deploys), 403 origin_forbidden with add-this-
  address guidance, /status direct-mode fields, /origins endpoints
  with no self-authorization, sensitive-endpoint rate limiting,
  no-Origin local-access audit logging, and 410 pairing_removed
  on every old pairing route)
- Created on first run: `wifi-autofix-config.json` (your allowed
  website addresses + router login, local only),
  `wifi-autofix-log.jsonl` (action log), `wifi-autofix-state.json`
  (undo history, last results; pre-v1.3.0 pairing-code records may
  linger there, unused)

## Updating to a newer agent version

Stop the agent (Ctrl+C in its console window), then replace
`agent.py` (and `README.md` / `tests/` if you like) with the new
copies. **Keep** `wifi-autofix-config.json`, `wifi-autofix-state.json`
and `wifi-autofix-log.jsonl` — your saved router login, allowed
websites and undo history live in those separate files, so updating
the script preserves them. Start `run-agent.bat` again; the console
prints the new version and your allowed websites. The website
connects directly — there is no code to generate.

## Removing it

Close the console window and delete this folder. Nothing is installed
system-wide, nothing runs in the background afterwards, and your
router keeps whatever settings were last applied (use **Undo** first
if you want the previous settings back).

## For the curious: local API

Base: `http://127.0.0.1:8765` · `GET /status` and `GET /origins`
(readable; `/status` reports `direct_mode`, `allowed_origins`,
`origin_allowed`, `request_origin`) · direct-mode authorization
(loopback client + loopback Host + dashboard session, allowlisted
`Origin`, or no `Origin`) for `GET /scan`, `GET /speed`,
`GET /dns`, `GET /plan`, `GET /log`, `GET /fixes`, `GET /monitor`,
`POST /credentials`, `POST /fix` (`{"fix_id": "channel_24"}`),
`POST /undo`, `POST /monitor` (`{"on": true}`). Read routes also
accept `POST` as an alias. An unlisted `Origin` gets `403`
`error: "origin_forbidden"` naming the address to add. Sensitive
endpoints (`/fix`, `/undo`, `/credentials`,
`/physical-restart/result`, `POST /monitor`) are rate-limited to
60/minute per origin (`429` `error: "rate_limited"`); state-changing
no-`Origin` calls are logged as `direct_local_access`.
`X-Pair-Token` is ignored.

Allowed-websites API: `GET /origins` (built-in/custom/all +
`origin_allowed` + `request_origin`), `POST /origins/add` and
`POST /origins/remove` (`{"origin": "https://mywifi.netlify.app"}`).
Changes are accepted only from the dashboard session or a built-in
origin — config-added origins and no-`Origin` tools get `403`, so a
website can never authorize another website. Built-ins cannot be
removed (`400`); invalid origins (wildcards, paths, non-loopback
http) get `400`. `/dashboard/website-origins` (GET/POST) remains as
the dashboard's alias. Every old pairing route (`/pairing/*`,
`/dashboard/pairing/*`, `/pairing/bootstrap`) answers `410`
`error: "pairing_removed"`.

Credential gating (v1.2.6): `/plan` and `/fixes` mark each fix
with `requires_login`, `locked`, and `lock_reason`; `/plan` and
`/scan` also report `credentials_saved` and `router_family`
(detection runs and persists when a login is saved). Running a
login-dependent fix with no saved login returns immediately —
before any router contact — with `reason: "credentials_missing"`
and the save-your-login guidance (the security check instead
returns its partial scan-only report with the same reason).
`/fix-progress` always reaches a terminal state
(`active: false`, stage `done`/`error`/`physical`) after a fix
run. The dashboard's own routes accept the dashboard session
(per-process nonce), which also gates allowed-websites changes.
Browser access is CORS-restricted: loopback origins (any port) and
allowlisted origins may read responses, with preflight and
Private-Network-Access support — but readability is not
authorization, and data endpoints still 403 any unlisted Origin,
so the website at `http://localhost:8080` (or your added Netlify
address) can call the agent directly while random sites cannot.

`GET /speed` also returns `bufferbloat` (idle/loaded/delta/grade),
`readiness` (gaming/calls/4K/downloads verdicts), `consistency`
(min/median/max + stability %) and `history_consistency` across your
last 20 runs. `GET /plan` adds `flags` (e.g. `bufferbloat_F`,
`unstable_line`) plus the same diagnostics. `GET /monitor` returns the
rolling latency series with `spike_indexes` and an honest
`probe_method` label.
