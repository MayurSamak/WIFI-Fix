# Wi-Fi Check & Fix — Production Edition v28.2 (Full)

![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)
![Edition](https://img.shields.io/badge/Edition-v28.2%20Full-orange.svg)
![Agent](https://img.shields.io/badge/Agent-v1.3.3-cyan.svg)

**v28.2:** output popups moved to top-centre (clear of the Powered by Netlify badge at bottom-right); browser fixes clearly need no PC start. **v28 = v27 furnished production style + everything from the old full edition:**
live **Monitor**, agent **Dashboard**, smart **Report**, walk test, diagnosis,
DNS race, guided fixes and real **Auto-Fix** through the local agent.

> Live site: https://wifi-fix-dns.netlify.app — deploy this folder there to make it v28.

## Two modes, honest limits

| Mode | Works where | What it does |
|---|---|---|
| **Browser mode** | Anywhere, no install | Speed test, ping/bufferbloat, DNS race, diagnosis, walk test, live monitor, smart report |
| **Auto-Fix mode** | Your Windows PC | Real router/PC fixes (restart, channel, DNS) via the free local Agent on your own PC |

A website alone cannot change your PC DNS or restart your router — browsers
block that. That is why Auto-Fix uses the local Agent. No fake claims.

## Sections (all functional)

Speed Test · Diagnose · Walk Test · Setup wizard · Dashboard ·
Auto-Fix · Live Monitor · Privacy · Smart Report — plus 6 colour themes,
light/dark, Hindi/English toggle.

## Run it

**On your PC (full Auto-Fix):** unzip, double-click `start-everything.bat`
→ browser opens http://localhost:8080, agent runs on 127.0.0.1:8765.
Keep both windows open. Python 3 required (tick "Add python.exe to PATH").

**On Netlify (browser mode + your agent):** drag this folder's contents to
Netlify, open the site, download the Agent from the Setup section, run it,
then allow your site address once in Dashboard → Allowed websites.

**GitHub:** upload all contents of this folder to the repo root.

## Privacy & safety

- Router password goes browser → agent on your own PC only; never to any server.
- Exact-address allowlist: only websites you added may run fixes; others get 403.
- Built-in allowed addresses are not shown to visitors.
- Gateway numbers like 192.168.0.1 are private home addresses, not your public IP.
- No account, no tracking; history/report stay in your browser.

## Files

| File | Purpose |
|---|---|
| `index.html` / `style.css` / `app.js` | The website (v28) |
| `assets/` | Hero video + poster |
| `agent/` | Auto-Fix Agent v1.3.3 source |
| `downloads/wifi-agent-v1.3.3.zip` | Agent-only download for hosted-page users |
| `start-everything.bat` | Start agent + website together (Windows) |
| `run-local.bat` / `run-local.sh` / `server.py` | Local website server |
| `_headers` | Netlify security headers |
| `LICENSE` | MIT |

## Troubleshooting

- **Agent not answering:** run `start-everything.bat`, keep window open; test http://127.0.0.1:8765
- **Port 8765 busy:** close old agent windows or restart PC
- **Python missing:** install Python 3 from python.org, tick "Add python.exe to PATH"
- **Hosted page locked:** allow its address once via the local site Dashboard

## License

MIT — see `LICENSE`. Copyright (c) 2026 Mayur Samak.
