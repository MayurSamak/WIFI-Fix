Wi-Fi Check & Fix — Combined README
Two packages, two different jobs. Use them in order: first the Netlify website (public, no install), then the complete package (auto-fix agent on your PC) only if you want automatic fixes.

Section 1 — wifi-netlify-v23.zip (Website only)
What it is: The public website. Drag-and-drop deploy on Netlify. Nothing runs on your PC.
Deploy:
Netlify → your site → Deploys → drag-drop wifi-netlify-v23.zip.
Open your site address (e.g. https://wifi-fix-dns.netlify.app).
Share the link with anyone — it works for every visitor.
What works in browser only:
Speed test, DNS race (Cloudflare/Google/AdGuard), stability/jitter check
Before/after re-test record
Setup wizard + Download Agent button for users who want auto-fix
Privacy section, Hindi/English toggle, mobile responsive
What it cannot do alone:
Change PC DNS automatically
Restart router / apply router fixes
Browser security blocks every website from this. For auto-fix, use Section 2.
Privacy: Visitors see only their own agent/router. Your IP, router and password are never shown to anyone. 192.168.0.1 is a private home address used by lakhs of homes, not your public IP.

Section 2 — wifi-complete-v23.zip (Website + Auto-Fix Agent)
What it is: Same website plus the local agent that runs on your Windows PC and applies fixes automatically (DNS set, router restart, scan & build plan, security check).
Install:
Unzip wifi-complete-v23.zip over your existing folder. Your saved router login/config is preserved (not inside the zip).
Double-click start-everything.bat. Agent runs at http://127.0.0.1:8765, website locally at http://localhost:8080.
First time only: open http://localhost:8080 → Dashboard → Allowed websites → add your Netlify address (e.g. https://wifi-fix-dns.netlify.app). This one-time local add is the security rule — a hosted page cannot allow itself.
Open your Netlify site → Dashboard → Router login → enter admin username/password → Save on this PC. Password goes browser → your PC agent only, never to Netlify, never stored in browser.
Tap Scan & build plan → approve fixes → re-test.
Allowed websites:
Built-in addresses (localhost, 127.0.0.1, muse.ai) are hidden from the user list and always work internally.
Only sites you added are shown, each with a working Remove button.
Any other website is refused (403). Adding a site does not share your router password with anyone.
Direct mode: No pairing codes. Agent runs directly for exact allowed website addresses, from your PC only.
If agent not running: Website tests still work; router fixes stay locked until you start start-everything.bat again.
Update rule: When a new version zip arrives, unzip complete package over old folder, restart agent, drag-drop netlify zip on Netlify. Saved login stays.

Which one should I use?
Need
Use
Share with public / test speed & DNS
Section 1 only
Auto DNS change + router fixes on my PC
Section 1 + Section 2
No PC install at all
Section 1, guided manual steps
Latest note: v24 fixes DNS choice to your race winner (Cloudflare 1.1.1.1) and adds speed-drop warning + Undo. v26 is Netlify-only with no agent UI. This README describes the v23 pair you uploaded.
