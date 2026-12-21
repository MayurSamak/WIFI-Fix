<div align="center">
  
# Wi-Fi Check & Fix

### Production Edition v28.2 — Full
![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)
![Edition](https://img.shields.io/badge/Edition-v28.2%20Full-orange.svg)
![Agent](https://img.shields.io/badge/Agent-v1.3.4-cyan.svg)
![Platform](https://img.shields.io/badge/Platform-Windows%20%2B%20Web-lightgrey.svg)

**Monitor · Dashboard · Report · Auto-Fix**

[GitHub Pages](https://mayursamak.github.io/WIFI-Fix/) ·
[Netlify](https://wifi-fix-dns.netlify.app)

</div>

---

## About

A production-grade Wi-Fi diagnosis and repair tool.

- Live **Monitor**
- Agent **Dashboard**
- Smart **Report**
- Walk test, speed, ping and bufferbloat testing
- DNS race with exact manual steps
- Guided fixes
- Real **Auto-Fix** for your own router / PC

> **Browser mode** works for every visitor with nothing installed.
>
> **Auto-Fix** also needs the local Agent running on that visitor's
> own PC. A website alone cannot start a program on your PC or
> change your router — browsers block that.

---

## Contents

- [Two modes](#two-modes)
- [How to make it work](#how-to-make-it-work)
- [What each file does](#what-each-file-does)
- [What the Agent does](#what-the-agent-does)
- [First-time setup](#first-time-setup)
- [Stopping and restarting](#stopping-and-restarting)
- [Deploying the website](#deploying-the-website)
- [Privacy and safety](#privacy-and-safety)
- [Troubleshooting](#troubleshooting)
- [Files in this package](#files-in-this-package)
- [License](#license)

---

## Two modes

### Browser mode

- **Needs:** just open the live site.
- **Works:** speed test, ping, jitter, bufferbloat, DNS race,
  stability check, diagnosis, walk test, live monitor,
  smart report and history.

### Auto-Fix mode

- **Needs:** Browser mode + Agent running on your PC.
- **Works:** everything above, plus real fixes applied for you:
  router channel, router / PC DNS, 5 GHz band, WPS off,
  router restart, security check and bufferbloat guidance.
- Every fix is verified with before / after tests.
- Every fix can be undone.

> No website can change your PC's DNS, restart your router, or
> start a program on your PC by itself. That is a browser
> security rule, not a missing feature.
>
> The Agent is the bridge: a small Python program on your own PC
> that only your allowed website addresses can talk to,
> only from your own PC.

---

## How to make it work

### Option A — Full mode on your PC (recommended)

This runs **both** servers on your PC: the website and the Agent.

#### You need once

- Python 3 (free): https://www.python.org/downloads/
- During install, tick **“Add python.exe to PATH”**.
- Nothing else: no `pip install`, no Node, no database.

#### Steps

1. Unzip this package to a folder, e.g. `Documents\WIFI-Fix`.
2. Keep all files together. Do not move single files out.
3. Double-click **`start-everything.bat`**.
4. If Windows asks, allow it. It only opens local ports
   `8080` and `8765` on this PC (`127.0.0.1` / localhost).
5. Two black console windows open:
   - **Wi-Fi Auto-Fix Agent** — `http://127.0.0.1:8765`
   - **Wi-Fi Website** — `http://localhost:8080`
6. Your browser opens **http://localhost:8080** automatically.
7. The page connects to the Agent by itself.
   No pairing codes, no PIN. Auto-Fix unlocks.
8. **Keep both black windows open** while you use the site.
9. First time only: save your router login and build your
   fix plan — see [First-time setup](#first-time-setup).

#### Check it is really running

- Website: open http://localhost:8080 — v28.2 page loads.
- Agent: open http://127.0.0.1:8765 — dashboard loads,
  version **1.3.4**, gateway and allowed websites shown.
- Website status should read **connected**, not
  “Browser mode working. Auto-Fix agent is off…”.

> Do **not** double-click `index.html` directly (`file://…`).
> The hero video and Agent connection need the page served
> over `http://localhost:8080` or a hosted https site.

#### Administrator rights

Most things work without them.

One fix — setting DNS on this PC when the router locks DNS —
needs Windows admin rights. If the app says so:

1. Close the Agent window.
2. Right-click `agent\run-agent.bat`.
3. Choose **Run as administrator**.
4. Run that fix again.

Nothing is changed when Windows refuses.

---

### Option B — Hosted website + Agent on your PC

Use the public site, but still get real Auto-Fix.

1. Open the live site (GitHub Pages or Netlify).
2. In the site's **Setup** section, download the Agent:
   `downloads/wifi-agent-v1.3.4.zip`
3. Unzip it and double-click **`run-agent.bat`** inside.
4. Keep its black window open. Python 3 required.
5. Refresh the hosted page. It auto-connects to the Agent.
   Start order does not matter — the page retries.
6. Save router login and build plan — see
   [First-time setup](#first-time-setup).

#### Allowed websites

These are **built-in allowed** in Agent v1.3.4:

- `https://mayursamak.github.io`
- `https://wifi-fix-dns.netlify.app`

No manual “add website” step is needed for them.

Using your **own** Netlify / GitHub address instead?

1. Open http://127.0.0.1:8765
2. Go to **Allowed websites**.
3. Paste your exact site address,
   e.g. `https://your-site.netlify.app`
4. Click **Add website**.

Only the dashboard on your PC can add addresses.
A website can never authorize another website.

Each visitor who wants Auto-Fix runs the Agent on
**their own** PC for **their own** router.

---

### Option C — Browser mode only (any visitor)

Open the live site and use it. Nothing to run.

- Speed, DNS race, diagnosis, walk test, monitor
  and report all work.
- Where a fix needs the Agent, the page shows the exact
  manual steps instead.
- The Agent-off note is neutral — not an error.

---

## What each file does

### `start-everything.bat`

The one-click starter (Windows).

- Opens the Agent window.
- Opens the Website window.
- Opens your browser at http://localhost:8080
- Use this for full mode.

### `run-local.bat`

Starts **only the website server** on Windows.

- Finds Python (`python` or `py`).
- Runs `server.py 8080`.
- Opens the browser.
- Use if the Agent is already running.

### `run-local.sh`

Same website-only starter for macOS / Linux.

```bash
./run-local.sh
```

### `server.py`

Tiny local web server. Python standard library only.

- Serves this folder at `http://127.0.0.1:8080`
- HTTP Range support, so the hero video seeks smoothly.
- Correct MIME types.
- No-cache headers, so updates show immediately.

```bash
python server.py 8080
```

Port is optional.

### `agent\run-agent.bat`

Starts **only the Agent** on Windows.

- Checks port `8765` (already-running / busy detection).
- Finds Python and runs `agent.py`.
- Opens the dashboard at http://127.0.0.1:8765
- Run as administrator only if a PC-DNS fix asks for it.

### `agent\agent.py`

The Auto-Fix Agent itself. Python standard library only.

- Listens on `127.0.0.1:8765`
- Serves its dashboard.
- Answers the website API: `/status`, `/scan`, `/speed`,
  `/dns`, `/plan`, `/fix`, `/undo`, `/monitor`, …
- Detects your gateway and router family.
- Measures speed and DNS.
- Applies approved fixes and verifies them.
- Logs every change and supports undo.

Dry-run — reports what fixes *would* do, changes nothing:

```bat
run-agent.bat --dry-run
```

### `index.html` / `style.css` / `app.js`

The v28.2 website.

- Hero, Speed Test, Diagnose, Walk Test, Setup,
  Dashboard, Auto-Fix, Live Monitor, Privacy, Smart Report
- 6 themes, light / dark, Hindi / English
- Output popups appear top-centre, never hidden behind
  the Powered-by-Netlify badge.

### Other files

| File | Purpose |
|---|---|
| `assets/` | Hero video + poster |
| `downloads/wifi-agent-v1.3.4.zip` | Agent-only download |
| `_headers` | Netlify security headers |
| `LICENSE` | MIT license |

### Ports used (this PC only)

| Port | Used by |
|---|---|
| `8080` | Local website |
| `8765` | Agent |

Both bind to localhost / `127.0.0.1`.
Nothing is exposed to your LAN or the internet.
No router port-forwarding is needed or wanted.

### Files the Agent creates

Created on first run, in `agent\`, stay on your PC:

| File | Contains |
|---|---|
| `wifi-autofix-config.json` | Allowed sites + router login |
| `wifi-autofix-state.json` | Undo history, last results |
| `wifi-autofix-log.jsonl` | Action log, before / after |

Delete the config file any time to forget the
saved router password.

---

## What the Agent does

Every fix is:

- approved by you, one by one
- measured before
- verified after
- logged
- undoable with **Undo last fix**

If the Agent cannot recognize your router's admin pages,
it does read-only diagnostics and says so. It never blindly
submits forms it could not parse and verify.

### Fixes

**Move 2.4 GHz to quietest channel**
Scans nearby networks, scores channels, sets the quietest,
verifies, speed-tests before / after.

**Move 5 GHz to quietest channel**
Same, for the faster 5 GHz band.

**Turn on the 5 GHz band**
Enables 5 GHz if your router has it off.

**Use fastest DNS (router)**
Times Cloudflare / Google / Quad9 from your connection,
sets the fastest on the router.

**Set fastest DNS on this PC**
When the router locks DNS: sets the winner on this PC
via Windows `netsh`, verifies, flushes cache.
Needs admin. Undo restores DHCP / previous.

**Turn off WPS**
Safer. Does not affect normal use.

**Restart the router**
Uses the router's own restart control, verifies it went
offline and came back, re-tests speed. Slow ISP pages fall
back to a guided physical restart. Never factory-reset.

**Security check (read-only)**
WPS state, encryption strength, default admin password,
remote-management and firmware notes.

**Bufferbloat (SQM / QoS)**
Grades ping-under-load A–F. OpenWrt set directly,
other routers get exact cap values to enter.

**Line stability check**
Repeated speed tests. Steady vs swinging verdict
with consistency score.

### Diagnostics

- Readiness verdicts: gaming / HD calls / 4K / downloads
- Live latency monitor: router vs internet, spikes marked
- Smart report you can copy / download — useful proof
  for your ISP if the line is slow beside the router

### Router support

- Implemented: TP-Link, Netgear, D-Link, ASUS, OpenWrt
- ISP ONT / fiber routers: read-only diagnostics +
  patient restart handling
- Unknown routers: diagnostics only
- ISP-locked routers that refuse changes are detected
  and reported plainly, never forced

---

## First-time setup

1. Start everything (Option A or B) and open the website.
2. Go to **Dashboard**, or http://127.0.0.1:8765
3. Open **Router login**.
4. Enter your router admin username / password.
   Often `admin` / printed on the router sticker.
   This is *not* your Wi-Fi password.
5. Click **Save on this PC**.
6. Click **Scan & build plan**.
7. Click **Approve & run** on one fix at a time.
8. Watch the before → after numbers.
9. Use **Undo last fix** to restore the old setting.
10. Re-run **Speed Test / Report** to confirm.

> The router login is stored only in
> `agent\wifi-autofix-config.json` on your PC and sent
> only to your router on your home network.
>
> Never type it into chat, email, or any website other
> than this local dashboard.

---

## Stopping and restarting

### Stop

- Close the two black windows, or press `Ctrl+C` in each.
- Nothing keeps running in the background.
- Nothing is installed system-wide.
- Your router keeps the last applied settings.
  Undo first if you want previous settings back.

### Restart / update

1. Stop the Agent first.
2. Replace the files with the newer package.
3. Keep these files to preserve login and history:
   - `agent\wifi-autofix-config.json`
   - `wifi-autofix-state.json`
   - `wifi-autofix-log.jsonl`
4. Run `start-everything.bat` again.

If an old Agent still holds port `8765`, the launcher
detects it and tells you to close the old window first.

---

## Deploying the website

The website is static — drag-and-drop works.

### GitHub Pages

1. Upload **all contents of this folder**
   (not the folder itself) to the repo root.
2. Commit to `main`.
3. Open repo **Settings → Pages**.
4. Choose **Deploy from a branch → `main` / `(root)`**.
5. Click **Save**.
6. Leave **Custom domain blank**.

> `index.html` must be at the repo root,
> or Pages shows the README instead of the website.

### Netlify

1. Drag this folder's contents into Netlify's
   deploy drop zone, or connect the GitHub repo.
2. `_headers` is applied automatically.

### After deploying to a new address

Add that exact address once in the Agent dashboard →
**Allowed websites**. The two live addresses above are
already built in.

Hosted visitors get Browser mode immediately.
Auto-Fix works for each visitor who runs the Agent
on their own PC.

---

## Privacy and safety

### Your network only

- The Agent finds your local gateway, e.g. `192.168.0.1`
  — a private home address, not your public IP.
- It refuses non-local targets.
- It cannot be pointed at someone else's router.

### Only your websites can drive it

- Direct mode, no pairing codes.
- Requests must come from this PC **and** an exact
  allowed website address.
- Other sites get `403`.
- Built-in addresses are not shown to visitors.
- Sensitive actions are rate-limited.
- State-changing local calls are audit-logged.

### Password stays home

- Saved only in the local config file.
- Sent only to your router.
- Plain text in that file — anyone with your Windows
  account could read it.
- Delete the file to forget it.

### No attacks, no spying

- No deauth, password guessing or WPS PIN attacks.
- No neighbour scanning beyond the network list
  Windows itself shows.
- No telemetry.
- Outbound only to: your router (LAN), Cloudflare
  speed-test endpoints, public DNS resolvers (timing),
  and — while the live monitor is on — `1.1.1.1:443`.

### Logged and reversible

Every change is logged with before / after values.
Channel, DNS, WPS and PC-DNS changes undo in one click.

---

## Troubleshooting

### “Browser mode working. Auto-Fix agent is off…”

Normal when the Agent is not running — not an error.
Double-click `start-everything.bat` (or
`agent\run-agent.bat`). The page auto-connects
within a few seconds.

### Agent not answering

- Keep the Agent black window open.
- Test http://127.0.0.1:8765
- Close old Agent windows (port `8765` busy).
- Run again, then hard-refresh (`Ctrl+F5`).

### Python not found

Install Python 3 from python.org, tick
**“Add python.exe to PATH”**, run the `.bat` again.

### Port 8080 / 8765 busy

Close the old website / Agent windows, or restart
the PC, then start again.

### Hosted page says not allowed

Add your exact site address in Agent dashboard →
**Allowed websites**. Include `https://`, no path.

The two live addresses need no adding with
Agent v1.3.4 — update the Agent if yours is older.

### Fix locked / “Router login not saved”

Dashboard → Router login → **Save on this PC** →
Scan again.

### PC DNS fix needs administrator

Close Agent, right-click `agent\run-agent.bat` →
**Run as administrator**, re-run the fix.

### Router didn't answer in time

Slow ISP admin pages. Nothing was changed.
Retry when the router is less busy, or restart it first.
Re-saving the login clears the cached verdict.

### GitHub Pages shows only README

`index.html` is not at repo root (one folder too deep).
Drag the folder's **inside contents** to root, commit,
wait for Pages rebuild.

### Hero video doesn't play locally

Open http://localhost:8080, not the `index.html`
file directly.

---

## Files in this package

```text
index.html                        Website v28.2
style.css                         Styles
app.js                            Website logic
assets/                           Hero video + poster
start-everything.bat              Agent + website + browser
run-local.bat                     Website only (Windows)
run-local.sh                      Website only (macOS/Linux)
server.py                         Local server (port 8080)
agent/agent.py                    Auto-Fix Agent v1.3.4
agent/run-agent.bat               Agent launcher (Windows)
agent/README.md                   Deep Agent documentation
downloads/wifi-agent-v1.3.4.zip   Agent-only download
_headers                          Netlify security headers
LICENSE                           MIT
README.md                         This file
```

---

## License

MIT — see `LICENSE`.

Copyright (c) 2026 Mayur Samak.
