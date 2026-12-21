#!/usr/bin/env python3
"""
Wi-Fi Auto-Fix Agent — a small local program that automatically fixes
Wi-Fi problems on YOUR OWN router.

Security model (ethical, own-network only):
  * Talks only to your local default gateway (RFC1918 private IP).
    Refuses any non-local target.
  * Router admin credentials are typed into this agent's LOCAL page,
    stored only in a local config file on this PC, and sent only to
    your router on your LAN. Never to any website or server.
  * No telemetry, no analytics. Outbound connections are limited to:
    (a) your router on the LAN, (b) Cloudflare speed-test endpoints
    for before/after verification, (c) public DNS resolvers for
    latency probes, (d) TCP connect probes to 1.1.1.1:443 while the
    live monitor is on (latency only, no data sent).
  * No attacks: no deauthentication, no credential guessing, no WPS
    PIN attacks, no scanning other people's networks beyond the SSID
    list your own operating system already shows you.
  * Every change is logged with before/after values and can be undone.
  * Direct mode (v1.3.0): there are no pairing codes. The agent
    runs directly for exact website addresses the owner allows.
    A request is authorized only from this PC (loopback client and
    loopback Host) and only when it comes from this agent's own
    dashboard session, from an allowed website origin (built-ins
    plus origins added under "Allowed websites" in the dashboard),
    or from a local tool sending no Origin header. Any other
    website origin is refused (403), so random websites cannot
    drive the agent. State-changing local-tool requests are
    audit-logged, and sensitive endpoints are rate-limited.
  * One fix (PC DNS) changes this PC's own network-adapter DNS when
    the router locks its DNS setting. It needs administrator rights
    on Windows, is verified by re-reading the setting, and can be
    undone. It touches no other device.

Runs with Python 3 standard library only — no pip installs needed.
"""

import argparse
import base64
import hashlib
import hmac
import http.cookiejar
import ipaddress
import json
import os
import re
import secrets
import socket
import statistics
import struct
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import webbrowser
from datetime import datetime, timedelta, timezone
from html.parser import HTMLParser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

VERSION = "1.3.4"

# Router HTTP timeout discipline: no single request may hang the agent,
# and the DNS probe/fix get a total budget so a slow ISP ONT admin UI
# can never block a plan or a fix indefinitely.
ROUTER_REQUEST_TIMEOUT = 6.0     # seconds, per router HTTP request
DNS_PROBE_BUDGET = 25.0          # seconds, whole DNS probe (login + pages)
DNS_FIX_BUDGET = 25.0            # seconds, whole router-DNS fix attempt
ROUTER_OP_BUDGET = 25.0          # seconds, default total budget per router op
SECURITY_CHECK_BUDGET = 8.0      # seconds, per security-report router check
SECURITY_TOTAL_BUDGET = 30.0     # seconds, whole security report
# Restart gets its own, more patient budgets: ISP ONT admin pages can
# take many seconds each, detection gates every later step, and a
# reboot legitimately takes minutes to come back. Detection and login
# each get a dedicated budget (never one shared pool that detection
# can starve), the restart-control search gets 60 s with a fresh
# session retry halfway, and down-and-return verification watches for
# up to 3 minutes.
FAMILY_DETECT_BUDGET = 45.0      # seconds, router family detection only
LOGIN_BUDGET = 45.0              # seconds, login phase only
RESTART_SEARCH_BUDGET = 60.0     # seconds, hunting the restart control
RESTART_RETRY_AT = 30.0          # seconds into search: fresh-session retry
RESTART_REQUEST_TIMEOUT = 10.0   # seconds, per request on restart paths
RESTART_DOWN_WAIT = 60.0         # seconds to wait for router to go down
RESTART_RETURN_WINDOW = 180.0    # seconds to wait for it to come back
RESTART_POLL_INTERVAL = 3.0      # seconds between reachability polls
RESTART_DOWN_MIN_S = 10.0        # seconds unreachable = a real reboot
PHYSICAL_COUNTDOWN_S = 30        # unplug countdown for physical restart
HOST = "127.0.0.1"          # loopback ONLY — never exposed to the LAN
DEFAULT_PORT = 8765

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
CONFIG_PATH = os.path.join(BASE_DIR, "wifi-autofix-config.json")
LOG_PATH = os.path.join(BASE_DIR, "wifi-autofix-log.jsonl")
STATE_PATH = os.path.join(BASE_DIR, "wifi-autofix-state.json")

SPEED_DOWN = "https://speed.cloudflare.com/__down"
SPEED_UP = "https://speed.cloudflare.com/__up"

# Public DNS resolvers probed for latency (DoH + plain UDP).
DNS_RESOLVERS = [
    {"ip": "1.1.1.1", "name": "Cloudflare", "doh": "https://1.1.1.1/dns-query"},
    {"ip": "1.0.0.1", "name": "Cloudflare (secondary)", "doh": "https://1.0.0.1/dns-query"},
    {"ip": "8.8.8.8", "name": "Google", "doh": "https://8.8.8.8/resolve"},
    {"ip": "8.8.4.4", "name": "Google (secondary)", "doh": "https://8.8.4.4/resolve"},
    {"ip": "9.9.9.9", "name": "Quad9", "doh": "https://9.9.9.9/dns-query"},
]

# Canonical provider pairs (primary, secondary). A DNS fix always sets
# a matched pair from ONE provider — never e.g. Google's secondary as
# primary with Google's primary as backup (the 2026-12-18 bug where the
# site race said Cloudflare fastest but the agent set 8.8.4.4/8.8.8.8).
DNS_PROVIDER_PAIRS = [
    {"name": "Cloudflare", "primary": "1.1.1.1", "secondary": "1.0.0.1"},
    {"name": "Google", "primary": "8.8.8.8", "secondary": "8.8.4.4"},
    {"name": "AdGuard", "primary": "94.140.14.14",
     "secondary": "94.140.15.15"},
    {"name": "Quad9", "primary": "9.9.9.9", "secondary": "149.112.112.112"},
]
DNS_FALLBACK = dict(DNS_PROVIDER_PAIRS[0], source="fallback")


def _provider_for_ip(ip):
    for p in DNS_PROVIDER_PAIRS:
        if ip in (p["primary"], p["secondary"]):
            return p
    return None


def _validate_site_dns_race(race):
    """Validate a site-measured DNS race result. Only allowlisted
    provider pairs are accepted — a page can never make the agent set
    an arbitrary DNS server. Returns chosen dict or None."""
    if not isinstance(race, dict):
        return None
    primary = str(race.get("primary") or race.get("ip") or "").strip()
    provider = _provider_for_ip(primary)
    if not provider or primary != provider["primary"]:
        return None
    secondary = str(race.get("secondary") or race.get("alt") or "").strip()
    if secondary and secondary != provider["secondary"]:
        return None
    ms = race.get("ms")
    return {"name": provider["name"], "primary": provider["primary"],
            "secondary": provider["secondary"], "source": "site_race",
            "ms": ms if isinstance(ms, (int, float)) else None}


def _choose_dns(params=None):
    """Pick the DNS pair to set, in priority order:
    1. the website's measured race winner (params['dns_race']),
       validated against the provider allowlist;
    2. the agent's own measurement, normalized to a provider pair;
    3. Cloudflare fallback when nothing answered.
    Returns (chosen, dns_measurement_or_None)."""
    params = params or {}
    site = _validate_site_dns_race(params.get("dns_race"))
    if site:
        return site, params.get("dns_race")
    dns = measure_dns()
    if dns.get("ok") and dns.get("fastest"):
        fastest, secondary = _pick_dns_pair(dns)
        provider = _provider_for_ip(fastest["ip"])
        if provider:
            return ({"name": provider["name"],
                     "primary": provider["primary"],
                     "secondary": provider["secondary"],
                     "source": "agent_measure",
                     "ms": fastest.get("udp_ms") or fastest.get("doh_ms")},
                    dns)
        return ({"name": fastest["name"], "primary": fastest["ip"],
                 "secondary": secondary, "source": "agent_measure",
                 "ms": fastest.get("udp_ms") or fastest.get("doh_ms")}, dns)
    return dict(DNS_FALLBACK), dns


# Tiny list of factory-default admin passwords. Used ONLY to warn the
# user if the password THEY typed is still a factory default. The agent
# never tries passwords on its own (no guessing, ever).
KNOWN_DEFAULT_PASSWORDS = {"admin", "password", "1234", "12345", "123456",
                           "admin123", "root", "user", "support", ""}

PREFERRED_24 = [1, 6, 11]
COMMON_5GHZ = [36, 40, 44, 48, 149, 153, 157, 161, 165]

DRY_RUN = False  # set by --dry-run


# ----------------------------------------------------------------------
# Config / log / state helpers
# ----------------------------------------------------------------------

def _load_json(path, default):
    try:
        with open(path, "r", encoding="utf-8") as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return default


def _save_json(path, data):
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(data, fh, indent=2)
    os.replace(tmp, path)


def load_config():
    cfg = _load_json(CONFIG_PATH, {})
    if not isinstance(cfg.get("website_origins"), list):
        cfg["website_origins"] = []
    if "pair_token" not in cfg:
        cfg["pair_token"] = secrets.token_hex(16)
        cfg["_note"] = ("Local-only config for Wi-Fi Auto-Fix Agent. "
                        "Router credentials below are stored on this PC only "
                        "and are sent only to your router on your LAN.")
        _save_json(CONFIG_PATH, cfg)
    return cfg


def save_config(cfg):
    _save_json(CONFIG_PATH, cfg)


def log_action(action, ok, before=None, after=None, message=""):
    entry = {
        "ts": datetime.now(timezone.utc).isoformat(),
        "action": action,
        "ok": bool(ok),
        "before": before,
        "after": after,
        "message": message,
        "dry_run": DRY_RUN,
    }
    try:
        with open(LOG_PATH, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(entry) + "\n")
    except OSError:
        pass
    return entry


def read_log(limit=100):
    entries = []
    try:
        with open(LOG_PATH, "r", encoding="utf-8") as fh:
            for line in fh:
                line = line.strip()
                if line:
                    try:
                        entries.append(json.loads(line))
                    except ValueError:
                        continue
    except OSError:
        pass
    return entries[-limit:]


def load_state():
    return _load_json(STATE_PATH, {"undo_stack": [], "last_speed": None,
                                    "last_scan": None, "router_family": None,
                                    "pairing_codes": []})


def save_state(state):
    # Pairing codes live in the state file but are managed under their
    # own lock. A non-pairing save (undo stack, speed history, …) must
    # never clobber a pairing update that landed after that caller
    # loaded its copy of the state, so the on-disk pairing_codes win
    # unless the caller explicitly marks a pairing update.
    pairing_update = bool(state.pop("_pairing_update", False))
    if not pairing_update:
        disk = _load_json(STATE_PATH, {})
        if isinstance(disk, dict) and "pairing_codes" in disk:
            state["pairing_codes"] = disk["pairing_codes"]
    _save_json(STATE_PATH, state)


# ----------------------------------------------------------------------
# Pairing codes (v1.2.5): expiring, revocable website credentials
# ----------------------------------------------------------------------
# The website authenticates with the X-Pair-Token header, whose value
# is now a pairing CODE. Generated codes are 8 characters from an
# unambiguous alphabet, shown once at creation, and stored only as
# SHA-256 hashes in the state file. The pre-v1.2.5 static token is
# migrated as a clearly labelled legacy code with no expiry; it keeps
# working until revoked in the dashboard. Multiple codes may be
# active at once (one per browser, say); auth succeeds when ANY
# active, unexpired code matches.

PAIRING_EXPIRY_OPTIONS = {
    "1d": timedelta(days=1),
    "1w": timedelta(days=7),
    "1m": timedelta(days=30),
    "never": None,
}
PAIRING_DEFAULT_EXPIRY = "1w"
PAIRING_EXPIRY_LABELS = {
    "1d": "1 day",
    "1w": "1 week",
    "1m": "1 month",
    "never": "Never",
}
# No I/O/0/1 — codes are read aloud and typed by hand.
PAIRING_CODE_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
_PAIRING_LOCK = threading.RLock()
# Per-process dashboard session nonce, embedded only in the dashboard
# HTML served on loopback. It lets the local dashboard manage pairing
# codes (the bootstrap path) without already holding a pairing code,
# while blind cross-site requests — which cannot read the nonce —
# stay locked out.
_DASHBOARD_NONCE = secrets.token_hex(16)


def _now_utc(now=None):
    if now is None:
        return datetime.now(timezone.utc)
    if now.tzinfo is None:
        return now.replace(tzinfo=timezone.utc)
    return now.astimezone(timezone.utc)


def _iso_z(dt):
    return _now_utc(dt).isoformat().replace("+00:00", "Z")


def _parse_iso(value):
    if not value or not isinstance(value, str):
        return None
    try:
        dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return _now_utc(dt)


def _hash_secret(secret):
    return hashlib.sha256(str(secret).encode("utf-8")).hexdigest()


def _normalize_pairing_code(value):
    """Canonical form of a generated code: uppercase alphanumerics
    only, so 'abcd-2345', 'ABCD 2345' and 'abcd2345' all match."""
    return re.sub(r"[^A-Z0-9]", "", str(value or "").upper())


def _format_pairing_code(raw8):
    return "%s-%s" % (raw8[:4], raw8[4:])


def _last4_for_secret(secret):
    alnum = re.sub(r"[^A-Za-z0-9]", "", str(secret or ""))
    return alnum[-4:].upper() if alnum else "????"


def _new_pairing_record(secret, label, expires_at, legacy=False, now=None,
                        record_id=None):
    now = _now_utc(now)
    return {
        "id": record_id or secrets.token_hex(8),
        "label": label,
        "hash": _hash_secret(secret),
        "last4": _last4_for_secret(secret),
        "created_at": _iso_z(now),
        "expires_at": _iso_z(expires_at) if expires_at else None,
        "revoked": False,
        "revoked_at": None,
        "legacy": bool(legacy),
    }


def _save_pairing_state(state):
    state["_pairing_update"] = True
    save_state(state)


def _ensure_pairing_codes(cfg, state=None, persist=True, now=None):
    """Load state and migrate the legacy static token (once).

    Returns (state, codes). The legacy record is created only when no
    legacy record exists yet, so revoking it is permanent — a restart
    never resurrects a revoked legacy token."""
    with _PAIRING_LOCK:
        if state is None:
            state = load_state() or {}
        codes = state.get("pairing_codes")
        changed = False
        if not isinstance(codes, list):
            codes = []
            state["pairing_codes"] = codes
            changed = True
        filtered = [c for c in codes if isinstance(c, dict)]
        if len(filtered) != len(codes):
            changed = True
        # Always rebind: callers append to the returned list and then
        # save the state, so the returned list must BE the state's.
        codes = filtered
        state["pairing_codes"] = codes
        legacy_token = (cfg or {}).get("pair_token", "")
        if legacy_token and not any(c.get("legacy") for c in codes):
            codes.append(_new_pairing_record(
                legacy_token, "Legacy token (pre-v1.2.5)", None,
                legacy=True, now=now, record_id="legacy-token"))
            changed = True
        if changed and persist:
            _save_pairing_state(state)
        return state, codes


def _pairing_expired(record, now=None):
    expires = _parse_iso(record.get("expires_at"))
    return bool(expires and _now_utc(now) >= expires)


def _pairing_active(record, now=None):
    return not record.get("revoked") and not _pairing_expired(record, now)


def _pairing_code_public(record, now=None):
    """Public view of a code record — never the hash or plaintext."""
    now = _now_utc(now)
    expires = _parse_iso(record.get("expires_at"))
    expired = bool(expires and now >= expires)
    return {
        "id": record.get("id"),
        "label": record.get("label") or "Pairing code",
        "last4": record.get("last4") or "????",
        "created_at": record.get("created_at"),
        "expires_at": record.get("expires_at"),
        "expires_in_s": (max(0, int((expires - now).total_seconds()))
                         if expires else None),
        "expired": expired,
        "revoked": bool(record.get("revoked")),
        "revoked_at": record.get("revoked_at"),
        "legacy": bool(record.get("legacy")),
        "active": bool(not record.get("revoked") and not expired),
    }


def pairing_status_payload(cfg, state=None, now=None, current_record=None):
    now = _now_utc(now)
    state, codes = _ensure_pairing_codes(cfg, state=state, now=now)
    public = [_pairing_code_public(c, now) for c in codes]
    active_last4 = None
    if current_record is not None and _pairing_active(current_record, now):
        active_last4 = current_record.get("last4")
    else:
        actives = [p for p in public if p["active"]]
        if actives:
            active_last4 = actives[-1]["last4"]
    return {
        "ok": True,
        "codes": public,
        "active_code_last4": active_last4,
        "active_count": sum(1 for p in public if p["active"]),
        "default_expiry": PAIRING_DEFAULT_EXPIRY,
        "expiry_options": [
            {"value": k, "label": PAIRING_EXPIRY_LABELS[k]}
            for k in ("1w", "1m", "never")],
    }


def generate_pairing_code(cfg, expiry=None, label=None, now=None, source=None):
    """Create a code; the plaintext is returned exactly once."""
    now = _now_utc(now)
    expiry = str(expiry or PAIRING_DEFAULT_EXPIRY).strip().lower()
    if expiry not in PAIRING_EXPIRY_OPTIONS:
        raise ValueError("expiry must be one of: 1d, 1w, 1m, never")
    delta = PAIRING_EXPIRY_OPTIONS[expiry]
    expires_at = (now + delta) if delta else None
    clean_label = str(label or "").strip()[:60] or {
        "1d": "1-day code", "1w": "Weekly code",
        "1m": "Monthly code", "never": "Non-expiring code"}[expiry]
    with _PAIRING_LOCK:
        state, codes = _ensure_pairing_codes(cfg, now=now)
        existing = {c.get("hash") for c in codes}
        while True:
            raw = "".join(secrets.choice(PAIRING_CODE_ALPHABET)
                          for _ in range(8))
            if _hash_secret(raw) not in existing:
                break
        record = _new_pairing_record(raw, clean_label, expires_at, now=now)
        codes.append(record)
        _save_pairing_state(state)
    log_action("pairing_code_generated", True,
               after={"id": record["id"], "last4": record["last4"],
                      "expires_at": record["expires_at"],
                      "label": clean_label,
                      "source": source or "api"},
               message="Pairing code ••••%s generated via %s "
                       "(expires: %s)."
                       % (record["last4"], source or "api",
                          record["expires_at"] or "never"))
    return {
        "ok": True,
        "code": _format_pairing_code(raw),
        "id": record["id"],
        "label": clean_label,
        "last4": record["last4"],
        "created_at": record["created_at"],
        "expires_at": record["expires_at"],
        "expiry": expiry,
        "message": "Copy this code now — it is shown once. The "
                   "Wi-Fi Check & Fix website pairs with it "
                   "automatically.",
    }


def revoke_pairing_code(cfg, code_id, current_record=None, now=None):
    now = _now_utc(now)
    with _PAIRING_LOCK:
        state, codes = _ensure_pairing_codes(cfg, now=now)
        record = next((c for c in codes if c.get("id") == code_id), None)
        if record is None:
            return {"ok": False, "error": "pairing_not_found",
                    "message": "That pairing code was not found."}
        already = bool(record.get("revoked"))
        if not already:
            record["revoked"] = True
            record["revoked_at"] = _iso_z(now)
            _save_pairing_state(state)
        remaining = sum(1 for c in codes if _pairing_active(c, now))
    warning = None
    if current_record is not None and current_record.get("id") == code_id:
        warning = ("You revoked the code used for this request. "
                   "Generate a new code in the website Dashboard and "
                   "pair the website again.")
    elif remaining == 0:
        warning = ("No active pairing codes remain. Restart the "
                   "agent and use the code printed in its console "
                   "window to pair the website again.")
    if not already:
        log_action("pairing_code_revoked", True,
                   after={"id": record["id"], "last4": record["last4"]},
                   message="Pairing code ••••%s revoked."
                           % record["last4"])
    return {
        "ok": True,
        "id": record["id"],
        "last4": record["last4"],
        "revoked": True,
        "already_revoked": already,
        "active_codes_remaining": remaining,
        "warning": warning,
        "message": ("Pairing code ••••%s revoked." % record["last4"]
                    if not already else
                    "Pairing code ••••%s was already revoked."
                    % record["last4"]),
    }


def authenticate_pairing(handler, cfg, now=None):
    """Check the X-Pair-Token header against the pairing codes.

    Returns {"ok": True, "record": …} or a 401-ready dict with a
    machine-readable error (pairing_required / pairing_invalid /
    pairing_expired / pairing_revoked) so the website can tell the
    user exactly what to do next."""
    now = _now_utc(now)
    given = (handler.headers.get("X-Pair-Token", "") or "").strip()
    if not given:
        return {"ok": False, "error": "pairing_required",
                "message": "Pairing token required. Tap Generate "
                           "code in the website Dashboard — pairing "
                           "is automatic."}
    _, codes = _ensure_pairing_codes(cfg, now=now)
    given_exact = _hash_secret(given)
    given_code = _hash_secret(_normalize_pairing_code(given))
    matched = None
    for record in codes:
        stored = str(record.get("hash") or "")
        if not stored:
            continue
        candidate = given_exact if record.get("legacy") else given_code
        if hmac.compare_digest(candidate, stored):
            matched = record
            break
    if matched is None:
        return {"ok": False, "error": "pairing_invalid",
                "message": "That pairing code was not recognized "
                           "(it may be left over from an older agent "
                           "install). Tap Generate code in the "
                           "website Dashboard to pair with a fresh "
                           "one."}
    if matched.get("revoked"):
        return {"ok": False, "error": "pairing_revoked",
                "message": "This pairing code was revoked. Generate "
                           "a new code in the website Dashboard.",
                "code_last4": matched.get("last4"),
                "expires_at": matched.get("expires_at")}
    if _pairing_expired(matched, now):
        expires = _parse_iso(matched.get("expires_at"))
        when = expires.strftime("%d %b %Y") if expires else "its expiry date"
        return {"ok": False, "error": "pairing_expired",
                "message": "This pairing code expired on %s. Generate "
                           "a new code in the website Dashboard." % when,
                "code_last4": matched.get("last4"),
                "expires_at": matched.get("expires_at")}
    return {"ok": True, "record": matched, "method": "pairing_code"}


def pairing_console_lines(cfg, now=None):
    """Startup summary of pairing state (no plaintext codes)."""
    now = _now_utc(now)
    _, codes = _ensure_pairing_codes(cfg, now=now)
    actives = [c for c in codes if _pairing_active(c, now)]
    lines = []
    if not actives:
        lines.append("Pairing: no active code — restart the agent "
                     "and use the code/PIN printed in this window, "
                     "then pair in the website Dashboard.")
        return lines
    legacy_active = any(c.get("legacy") for c in actives)
    expiring = [c for c in actives if c.get("expires_at")]
    if expiring:
        soonest = min(expiring,
                      key=lambda c: _parse_iso(c["expires_at"]) or now)
        expires = _parse_iso(soonest["expires_at"])
        days = max(0, int((expires - now).total_seconds() // 86400))
        lines.append(
            "Pairing code ••••%s expires in %d day%s (%s)."
            % (soonest.get("last4"), days, "" if days == 1 else "s",
               expires.strftime("%d %b %Y")))
    if legacy_active:
        lines.append("Legacy token active (no expiry) — generate a "
                     "weekly code in the website Dashboard and "
                     "revoke the legacy token when ready.")
    lines.append("Pairing codes are managed in the website "
                 "Dashboard. Website pairing: open "
                 "http://localhost:8080 → Dashboard → paste a code "
                 "(or enter the console PIN) → Pair agent.")
    return lines


# ----------------------------------------------------------------------
# Console bootstrap (v1.2.7): pairing without the agent dashboard page
# ----------------------------------------------------------------------
# Pairing starts from THIS console window + the website Dashboard —
# the agent's own dashboard page is now only a fallback. At startup
# the console prints the pairing state; when no active code exists
# (fresh install, or every code expired/revoked) a fresh 1-week code
# is generated and printed big, ready to paste into the website.
# A 6-digit PIN (15-minute TTL, single-use, 5 attempts) is also
# printed every start: the website exchanges it via
# POST /pairing/bootstrap for a pairing code, so code generation
# happens in the website Dashboard without any prior code. The PIN
# exists only in this process's memory and this console window —
# never in the state file or the action log.

BOOTSTRAP_PIN_TTL_S = 15 * 60
BOOTSTRAP_PIN_MAX_ATTEMPTS = 5
_BOOTSTRAP_PIN = {"pin": None, "expires_at": None, "attempts": 0,
                  "used": False}
_BOOTSTRAP_LOCK = threading.Lock()


def new_bootstrap_pin(now=None):
    """Mint a fresh console PIN (called once per agent start)."""
    now = _now_utc(now)
    pin = "%06d" % secrets.randbelow(1000000)
    with _BOOTSTRAP_LOCK:
        _BOOTSTRAP_PIN.update(
            pin=pin,
            expires_at=now + timedelta(seconds=BOOTSTRAP_PIN_TTL_S),
            attempts=0, used=False)
    return pin


def _bootstrap_pin_snapshot(now=None):
    now = _now_utc(now)
    with _BOOTSTRAP_LOCK:
        snap = dict(_BOOTSTRAP_PIN)
    available = bool(
        snap.get("pin") and not snap.get("used")
        and snap.get("attempts", 0) < BOOTSTRAP_PIN_MAX_ATTEMPTS
        and snap.get("expires_at") and now < snap["expires_at"])
    return available, snap


def bootstrap_available(now=None):
    """True while a console PIN can still be exchanged for a code."""
    return _bootstrap_pin_snapshot(now)[0]


def bootstrap_pairing(cfg, pin, expiry=None, label=None, now=None):
    """Exchange the console PIN for a pairing code (website-first
    pairing). Returns the generate_pairing_code result on success,
    or a 401-ready bootstrap_pin_invalid dict. Raises ValueError
    for a bad expiry (checked first, so it never burns the PIN)."""
    now = _now_utc(now)
    expiry_norm = str(expiry or PAIRING_DEFAULT_EXPIRY).strip().lower()
    if expiry_norm not in PAIRING_EXPIRY_OPTIONS:
        raise ValueError("expiry must be one of: 1d, 1w, 1m, never")
    given = re.sub(r"\D", "", str(pin or ""))
    with _BOOTSTRAP_LOCK:
        state = _BOOTSTRAP_PIN
        if not state.get("pin"):
            return {"ok": False, "error": "bootstrap_pin_invalid",
                    "message": "No pairing PIN is active. Restart "
                               "the agent — a fresh PIN is printed "
                               "in its console window."}
        if state.get("used"):
            return {"ok": False, "error": "bootstrap_pin_invalid",
                    "message": "That PIN was already used. Restart "
                               "the agent for a fresh PIN, or "
                               "generate a code in the website "
                               "Dashboard."}
        if state.get("attempts", 0) >= BOOTSTRAP_PIN_MAX_ATTEMPTS:
            return {"ok": False, "error": "bootstrap_pin_invalid",
                    "message": "Too many wrong PIN tries — the PIN "
                               "is cancelled. Restart the agent for "
                               "a fresh PIN."}
        if not state.get("expires_at") or now >= state["expires_at"]:
            return {"ok": False, "error": "bootstrap_pin_invalid",
                    "message": "That PIN expired (PINs last 15 "
                               "minutes). Restart the agent for a "
                               "fresh PIN."}
        if not hmac.compare_digest(given, state["pin"]):
            state["attempts"] += 1
            remaining = BOOTSTRAP_PIN_MAX_ATTEMPTS - state["attempts"]
            if remaining <= 0:
                return {"ok": False, "error": "bootstrap_pin_invalid",
                        "message": "Wrong PIN — too many wrong "
                                   "tries, so the PIN is cancelled. "
                                   "Restart the agent for a fresh "
                                   "PIN."}
            return {"ok": False, "error": "bootstrap_pin_invalid",
                    "message": "Wrong PIN. Check the 6 digits in "
                               "the agent console window "
                               "(%d %s left)."
                               % (remaining,
                                  "try" if remaining == 1 else "tries")}
        state["used"] = True
    result = generate_pairing_code(
        cfg, expiry=expiry_norm,
        label=str(label or "").strip()[:60] or "Website pairing",
        now=now)
    log_action("pairing_bootstrap_used", True,
               after={"id": result["id"], "last4": result["last4"],
                      "expires_at": result["expires_at"]},
               message="Pairing code ••••%s generated via the "
                       "console PIN (website bootstrap)."
                       % result["last4"])
    result["bootstrap"] = True
    return result


def startup_pairing_banner(cfg, now=None):
    """Console banner lines for pairing at agent start.

    With an active code: one summary line. With none: a fresh
    1-week code is generated and printed big so the website can
    pair immediately. A fresh 15-minute PIN is always minted and
    printed, so the website Dashboard can generate codes without
    the agent dashboard page ever being opened."""
    now = _now_utc(now)
    _, codes = _ensure_pairing_codes(cfg, now=now)
    actives = [c for c in codes if _pairing_active(c, now)]
    lines = []
    if not actives:
        generated = generate_pairing_code(
            cfg, expiry="1w", label="Startup code", now=now)
        expires = _parse_iso(generated["expires_at"])
        lines.append("YOUR PAIRING CODE: %s (expires %s)"
                     % (generated["code"],
                        expires.strftime("%d %b %Y")
                        if expires else "in 1 week"))
        lines.append("Or open the website Dashboard and tap "
                     "Generate code — pairing is automatic.")
    else:
        expiring = [c for c in actives if c.get("expires_at")]
        if expiring:
            chosen = min(
                expiring,
                key=lambda c: _parse_iso(c["expires_at"]) or now)
            expires = _parse_iso(chosen["expires_at"])
            lines.append(
                "Pairing: code ••••%s active (expires %s). Manage "
                "codes in the website Dashboard."
                % (chosen.get("last4"),
                   expires.strftime("%d %b %Y") if expires else "soon"))
        else:
            chosen = actives[-1]
            lines.append(
                "Pairing: code ••••%s active (never expires). "
                "Manage codes in the website Dashboard."
                % chosen.get("last4"))
        if any(c.get("legacy") for c in actives):
            lines.append("Legacy token also active (no expiry) — "
                         "you can revoke it in the website "
                         "Dashboard.")
    pin = new_bootstrap_pin(now=now)
    lines.append("Website pairing PIN: %s (valid 15 minutes)" % pin)
    lines.append("Pair from the website Dashboard: tap Generate "
                 "code and pairing is automatic. (PIN kept for "
                 "older website versions.)")
    return lines


# ----------------------------------------------------------------------
# Network basics
# ----------------------------------------------------------------------

_RFC1918 = [ipaddress.ip_network("10.0.0.0/8"),
            ipaddress.ip_network("172.16.0.0/12"),
            ipaddress.ip_network("192.168.0.0/16"),
            ipaddress.ip_network("127.0.0.0/8"),
            ipaddress.ip_network("169.254.0.0/16")]


def is_private_ip(text):
    """True only for RFC1918 / loopback / link-local addresses.

    Deliberately stricter than ipaddress.is_private (which also counts
    benchmarking/CGNAT ranges): a home router lives in RFC1918 space,
    and the agent must refuse everything else as a target.
    """
    try:
        ip = ipaddress.ip_address(text)
    except ValueError:
        return False
    return any(ip in net for net in _RFC1918)


def _parse_ipconfig_gateway(text):
    """Extract the first IPv4 default gateway from Windows ipconfig output."""
    for line in text.splitlines():
        if "default gateway" in line.lower():
            m = re.search(r"(\d{1,3}(?:\.\d{1,3}){3})", line)
            if m and m.group(1) != "0.0.0.0":
                return m.group(1)
    return None


def _parse_proc_net_route(text):
    """Extract default gateway from Linux /proc/net/route content."""
    for line in text.splitlines()[1:]:
        parts = line.split()
        if len(parts) >= 3 and parts[1] == "00000000" and parts[2] != "00000000":
            raw = int(parts[2], 16)
            return socket.inet_ntoa(struct.pack("<I", raw))
    return None


def detect_gateway():
    """Detect the local default gateway. Returns an IP string or None.

    Refuses (returns None) if the detected gateway is not a private
    LAN address — the agent must never talk to a public target.
    """
    gw = None
    if sys.platform.startswith("win"):
        try:
            out = subprocess.run(["ipconfig"], capture_output=True, text=True,
                                 timeout=5).stdout
            gw = _parse_ipconfig_gateway(out)
        except (OSError, subprocess.SubprocessError):
            gw = None
    else:
        try:
            with open("/proc/net/route", "r", encoding="utf-8") as fh:
                gw = _parse_proc_net_route(fh.read())
        except OSError:
            gw = None
        if not gw:
            try:
                out = subprocess.run(["ip", "route", "show", "default"],
                                     capture_output=True, text=True,
                                     timeout=5).stdout
                m = re.search(r"default via (\d{1,3}(?:\.\d{1,3}){3})", out)
                if m:
                    gw = m.group(1)
            except (OSError, subprocess.SubprocessError):
                pass
    if gw and not is_private_ip(gw):
        return None  # safety: never target a public address as "router"
    return gw


def gateway_reachable(gateway, timeout=2.0):
    if not gateway:
        return False
    try:
        with socket.create_connection((gateway, 80), timeout=timeout):
            return True
    except OSError:
        pass
    try:
        with socket.create_connection((gateway, 443), timeout=timeout):
            return True
    except OSError:
        return False


# ----------------------------------------------------------------------
# Wi-Fi scan (Windows netsh) + congestion analysis
# ----------------------------------------------------------------------

def parse_netsh_networks(text):
    """Parse `netsh wlan show networks mode=bssid` output.

    Returns a list of dicts: ssid, bssid, auth, encryption, signal_pct,
    band ('2.4'/'5'/'6' or None), channel (int or None), radio.
    """
    networks = []
    current = None      # current SSID block
    bssid_entry = None  # current BSSID sub-block

    def flush():
        if bssid_entry is not None and current is not None:
            entry = dict(current)
            entry.update(bssid_entry)
            networks.append(entry)

    for raw in text.splitlines():
        line = raw.strip()
        m = re.match(r"SSID\s+\d+\s*:\s*(.*)$", line)
        if m:
            flush()
            bssid_entry = None
            current = {"ssid": m.group(1).strip(), "auth": None,
                       "encryption": None}
            continue
        m = re.match(r"BSSID\s+\d+\s*:\s*([0-9a-fA-F:]{17})", line)
        if m:
            flush()
            bssid_entry = {"bssid": m.group(1).lower(), "signal_pct": None,
                           "band": None, "channel": None, "radio": None}
            continue
        if ":" not in line:
            continue
        key, _, value = line.partition(":")
        key = key.strip().lower()
        value = value.strip()
        if key == "authentication" and current is not None:
            current["auth"] = value
        elif key == "encryption" and current is not None:
            current["encryption"] = value
        elif bssid_entry is not None:
            if key == "signal":
                mm = re.search(r"(\d+)\s*%", value)
                if mm:
                    bssid_entry["signal_pct"] = int(mm.group(1))
            elif key == "band":
                if "2.4" in value:
                    bssid_entry["band"] = "2.4"
                elif value.startswith("5"):
                    bssid_entry["band"] = "5"
                elif value.startswith("6"):
                    bssid_entry["band"] = "6"
            elif key == "channel":
                mm = re.search(r"(\d+)", value)
                if mm:
                    bssid_entry["channel"] = int(mm.group(1))
            elif key == "radio type":
                bssid_entry["radio"] = value
    flush()
    # Fill band from channel when netsh omits Band (older Windows).
    for n in networks:
        if n["band"] is None and n["channel"] is not None:
            n["band"] = "2.4" if n["channel"] <= 14 else "5"
    return networks


def parse_netsh_interfaces(text):
    """Parse `netsh wlan show interfaces` for the current connection."""
    info = {}
    for raw in text.splitlines():
        if ":" not in raw:
            continue
        key, _, value = raw.partition(":")
        key = key.strip().lower()
        value = value.strip()
        if key == "ssid":
            info["ssid"] = value
        elif key == "bssid":
            info["bssid"] = value.lower()
        elif key == "signal":
            m = re.search(r"(\d+)\s*%", value)
            if m:
                info["signal_pct"] = int(m.group(1))
        elif key == "channel":
            m = re.search(r"(\d+)", value)
            if m:
                info["channel"] = int(m.group(1))
        elif key == "band":
            info["band"] = "2.4" if "2.4" in value else ("5" if value.startswith("5") else value)
        elif key == "authentication":
            info["auth"] = value
        elif key == "state":
            info["state"] = value
    return info


def run_wifi_scan():
    """Run the OS Wi-Fi scan. Windows only; honest fallback elsewhere."""
    if not sys.platform.startswith("win"):
        return {"ok": False, "supported": False,
                "message": "Wi-Fi scanning uses Windows `netsh`. "
                           "On this system the agent can still run speed/DNS "
                           "tests and router fixes, but channel analysis "
                           "needs Windows.",
                "networks": [], "current": {}}
    try:
        nets = subprocess.run(["netsh", "wlan", "show", "networks", "mode=bssid"],
                              capture_output=True, text=True, timeout=30).stdout
        ifs = subprocess.run(["netsh", "wlan", "show", "interfaces"],
                             capture_output=True, text=True, timeout=30).stdout
    except (OSError, subprocess.SubprocessError) as exc:
        return {"ok": False, "supported": True,
                "message": "netsh scan failed: %s" % exc,
                "networks": [], "current": {}}
    return {"ok": True, "supported": True, "message": "",
            "networks": parse_netsh_networks(nets),
            "current": parse_netsh_interfaces(ifs)}


def congestion_scores_24(networks):
    """Score 2.4 GHz channels 1-13. Lower = less congested.

    A network on channel c interferes with channels within ±4; weight
    falls off with distance and grows with signal strength.
    """
    scores = {ch: 0.0 for ch in range(1, 14)}
    for n in networks:
        if n.get("band") != "2.4" or n.get("channel") is None:
            continue
        sig = (n.get("signal_pct") or 50) / 100.0
        weight = 0.3 + sig  # even weak networks count a little
        for ch in scores:
            dist = abs(ch - n["channel"])
            if dist <= 4:
                scores[ch] += weight * (5 - dist) / 5.0
    return scores


def recommend_channel_24(networks):
    scores = congestion_scores_24(networks)
    best = min(PREFERRED_24, key=lambda c: scores[c])
    return {"channel": best, "scores": {str(k): round(v, 3) for k, v in scores.items()},
            "preferred_scores": {str(c): round(scores[c], 3) for c in PREFERRED_24}}


def recommend_channel_5(networks):
    scores = {ch: 0.0 for ch in COMMON_5GHZ}
    for n in networks:
        if n.get("band") != "5" or n.get("channel") is None:
            continue
        sig = (n.get("signal_pct") or 50) / 100.0
        if n["channel"] in scores:
            scores[n["channel"]] += 0.3 + sig
        else:
            # 40/80 MHz wide channels also load their neighbours a bit.
            for ch in scores:
                if abs(ch - n["channel"]) <= 8:
                    scores[ch] += (0.3 + sig) * 0.5
    best = min(COMMON_5GHZ, key=lambda c: scores[c])
    return {"channel": best, "scores": {str(k): round(v, 3) for k, v in scores.items()}}


def scan_report(scan):
    nets = scan.get("networks", [])
    rec24 = recommend_channel_24(nets)
    rec5 = recommend_channel_5(nets)
    current = scan.get("current", {})
    verdict = []
    if current.get("band") == "2.4" and current.get("channel") is not None:
        cur_score = rec24["scores"].get(str(current["channel"]), 0)
        best_score = rec24["scores"].get(str(rec24["channel"]), 0)
        if current["channel"] != rec24["channel"] and cur_score > best_score + 0.5:
            verdict.append("Your 2.4 GHz channel %s is crowded; channel %s "
                           "looks much quieter." % (current["channel"], rec24["channel"]))
        else:
            verdict.append("Your 2.4 GHz channel looks fine.")
    if current.get("signal_pct") is not None and current["signal_pct"] < 50:
        verdict.append("Signal here is weak (%s%%) — distance or walls are "
                       "likely part of the problem." % current["signal_pct"])
    return {"ok": scan.get("ok", False), "supported": scan.get("supported", False),
            "message": scan.get("message", ""), "networks": nets,
            "current": current, "recommend_24": rec24, "recommend_5": rec5,
            "verdict": verdict}


# ----------------------------------------------------------------------
# Speed verification (Cloudflare endpoints)
# ----------------------------------------------------------------------

def _timed_get(url, timeout=20):
    req = urllib.request.Request(url, headers={"User-Agent": "wifi-autofix-agent/" + VERSION})
    start = time.perf_counter()
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        data = resp.read()
    return data, time.perf_counter() - start


def measure_latency(samples=5):
    times = []
    for _ in range(samples):
        try:
            _, dt = _timed_get(SPEED_DOWN + "?bytes=0", timeout=10)
            times.append(dt * 1000.0)
        except (urllib.error.URLError, OSError):
            continue
    if not times:
        return {"ok": False, "message": "Latency probe failed (no internet?)"}
    med = statistics.median(times)
    jitter = statistics.median([abs(t - med) for t in times]) if len(times) > 1 else 0.0
    return {"ok": True, "ping_ms": round(med, 1), "jitter_ms": round(jitter, 1),
            "samples_ms": [round(t, 1) for t in times]}


def measure_download(target_bytes=10_000_000, max_seconds=12.0,
                     loaded_latency=False):
    """Download throughput test.

    Also records per-window throughput samples (for consistency scoring)
    and, when loaded_latency=True, probes latency DURING the download
    (bufferbloat measurement: how much ping rises while the link is busy).
    """
    url = "%s?bytes=%d" % (SPEED_DOWN, target_bytes)
    req = urllib.request.Request(url, headers={"User-Agent": "wifi-autofix-agent/" + VERSION})
    loaded = []
    stop_probe = threading.Event()

    def _probe():
        while not stop_probe.is_set():
            try:
                _, dt = _timed_get(SPEED_DOWN + "?bytes=0", timeout=10)
                loaded.append(dt * 1000.0)
            except (urllib.error.URLError, OSError):
                pass
            stop_probe.wait(0.3)

    probe_thread = None
    if loaded_latency:
        probe_thread = threading.Thread(target=_probe, daemon=True)
        probe_thread.start()
    start = time.perf_counter()
    got = 0
    samples = []
    window_start = start
    window_bytes = 0
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:
            while True:
                chunk = resp.read(65536)
                if not chunk:
                    break
                got += len(chunk)
                window_bytes += len(chunk)
                now = time.perf_counter()
                if now - window_start >= 0.5:
                    samples.append(round(window_bytes * 8 / (now - window_start) / 1e6, 2))
                    window_start = now
                    window_bytes = 0
                if now - start > max_seconds:
                    break
    except (urllib.error.URLError, OSError) as exc:
        stop_probe.set()
        return {"ok": False, "message": "Download test failed: %s" % exc}
    stop_probe.set()
    if probe_thread:
        probe_thread.join(timeout=2)
    dt = time.perf_counter() - start
    if dt <= 0 or got == 0:
        return {"ok": False, "message": "Download test returned no data"}
    if window_bytes > 0 and dt - (window_start - start) > 0.05:
        samples.append(round(window_bytes * 8 / (dt - (window_start - start)) / 1e6, 2))
    result = {"ok": True, "mbps": round(got * 8 / dt / 1e6, 2),
              "bytes": got, "seconds": round(dt, 2),
              "samples_mbps": samples}
    if loaded_latency:
        result["loaded_latency_ms"] = ([round(t, 1) for t in loaded]
                                       if loaded else [])
    return result


def measure_upload(payload_bytes=5_000_000):
    payload = os.urandom(payload_bytes)
    req = urllib.request.Request(SPEED_UP, data=payload, method="POST",
                                 headers={"User-Agent": "wifi-autofix-agent/" + VERSION,
                                          "Content-Type": "application/octet-stream"})
    start = time.perf_counter()
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            resp.read()
    except (urllib.error.URLError, OSError) as exc:
        return {"ok": False, "message": "Upload test failed: %s" % exc}
    dt = time.perf_counter() - start
    if dt <= 0:
        return {"ok": False, "message": "Upload test failed"}
    return {"ok": True, "mbps": round(payload_bytes * 8 / dt / 1e6, 2),
            "bytes": payload_bytes, "seconds": round(dt, 2)}


def bufferbloat_grade(delta_ms):
    """Grade added latency under load (DSLReports-style bands).

    A: <5 ms added · B: <30 · C: <60 · D: <200 · F: 200 or more.
    """
    if delta_ms is None:
        return None
    d = max(float(delta_ms), 0.0)
    if d < 5:
        return "A"
    if d < 30:
        return "B"
    if d < 60:
        return "C"
    if d < 200:
        return "D"
    return "F"


def bufferbloat_report(idle_ms, loaded_samples_ms):
    """Idle vs loaded latency → delta + grade (plain-words ready)."""
    if idle_ms is None or not loaded_samples_ms or len(loaded_samples_ms) < 3:
        return {"ok": False, "idle_ms": idle_ms, "loaded_ms": None,
                "delta_ms": None, "grade": None,
                "message": "Not enough loaded-latency samples to grade "
                           "bufferbloat (download finished too fast)."}
    loaded = round(statistics.median(loaded_samples_ms), 1)
    delta = round(loaded - idle_ms, 1)
    grade = bufferbloat_grade(delta)
    words = {
        "A": "Excellent — ping barely moves while downloading.",
        "B": "Good — small lag increase under load.",
        "C": "Noticeable — calls may stutter while downloads run.",
        "D": "Bad — your connection chokes when busy: calls and games "
             "lag while downloads run.",
        "F": "Severe — ping explodes under load; calls/games will "
             "struggle whenever anything downloads.",
    }[grade]
    return {"ok": True, "idle_ms": idle_ms, "loaded_ms": loaded,
            "delta_ms": delta, "grade": grade,
            "loaded_samples": len(loaded_samples_ms), "message": words}


def _verdict(level, deciding):
    return {"verdict": level, "deciding_number": deciding}


def readiness_verdicts(download_mbps, upload_mbps, ping_ms, jitter_ms,
                       bufferbloat_delta_ms=None):
    """Plain verdicts: Great / OK / Struggles, each with its deciding number."""
    d = download_mbps or 0
    u = upload_mbps or 0
    p = ping_ms if ping_ms is not None else 9999
    j = jitter_ms if jitter_ms is not None else 9999
    bb = bufferbloat_delta_ms if bufferbloat_delta_ms is not None else 0

    if p < 30 and j < 10 and bb < 30 and d >= 10:
        gaming = _verdict("Great", "ping %.0f ms, jitter %.0f ms" % (p, j))
    elif p < 80 and j < 30 and bb < 100 and d >= 5:
        gaming = _verdict("OK", "ping %.0f ms (under 80 is playable)" % p)
    else:
        gaming = _verdict("Struggles",
                          "ping %.0f ms / jitter %.0f ms — games want "
                          "ping under 80 and jitter under 30" % (p, j))

    if d >= 10 and u >= 5 and p < 100 and j < 30:
        calls = _verdict("Great", "upload %.1f Mbps (HD calls want 5+)" % u)
    elif d >= 3 and u >= 1.5 and p < 200:
        calls = _verdict("OK", "upload %.1f Mbps (HD calls want 5+)" % u)
    else:
        calls = _verdict("Struggles",
                         "upload %.1f Mbps / download %.1f Mbps — HD calls "
                         "want 5 up and 10 down" % (u, d))

    if d >= 50:
        stream = _verdict("Great", "download %.1f Mbps (4K wants 25+, 50 is comfy)" % d)
    elif d >= 25:
        stream = _verdict("OK", "download %.1f Mbps (4K wants 25+)" % d)
    else:
        stream = _verdict("Struggles", "download %.1f Mbps (4K wants 25+)" % d)

    if d > 0:
        mins = 8000 / d / 60.0  # 1 GB ≈ 8000 Mbit
        if d >= 100:
            dl = _verdict("Great", "1 GB in about %.1f min at %.1f Mbps" % (mins, d))
        elif d >= 25:
            dl = _verdict("OK", "1 GB in about %.1f min at %.1f Mbps" % (mins, d))
        else:
            dl = _verdict("Struggles", "1 GB takes about %.0f min at %.1f Mbps" % (mins, d))
    else:
        dl = _verdict("Struggles", "no download speed measured")

    return {"online_gaming": gaming, "video_calls_hd": calls,
            "streaming_4k": stream, "large_downloads": dl}


def consistency_from_samples(samples_mbps):
    """Min/median/max + stability % from per-window throughput samples."""
    vals = [v for v in (samples_mbps or []) if v and v > 0]
    if len(vals) < 2:
        return {"ok": False, "message": "Not enough samples for consistency."}
    if len(vals) >= 4:
        vals = vals[1:]  # first window is connection ramp-up, not real speed
    med = statistics.median(vals)
    lo, hi = min(vals), max(vals)
    stability = round(min(100.0, lo / med * 100.0), 1) if med else 0.0
    return {"ok": True, "min_mbps": lo, "median_mbps": round(med, 2),
            "max_mbps": hi, "stability_pct": stability,
            "samples": len(vals)}


def history_consistency(history):
    """Cross-run consistency from stored speed results (last 20)."""
    downs = [h.get("download_mbps") for h in (history or [])
             if h.get("download_mbps")]
    if len(downs) < 3:
        return {"ok": False, "runs": len(downs),
                "message": "Run the speed test a few times (3+) to judge "
                           "line consistency."}
    med = statistics.median(downs)
    lo, hi = min(downs), max(downs)
    unstable = lo < 0.4 * med
    return {"ok": True, "runs": len(downs), "min_mbps": lo,
            "median_mbps": round(med, 2), "max_mbps": hi,
            "stability_pct": round(min(100.0, lo / med * 100.0), 1) if med else 0.0,
            "unstable": unstable,
            "message": ("Unstable line: your worst run (%.1f Mbps) is under "
                        "40%% of your typical %.1f Mbps — the line speed "
                        "swings a lot." % (lo, med)) if unstable else
                       "Line speed is fairly consistent across runs."}


def run_speed_test(quick=False):
    lat = measure_latency(samples=3 if quick else 5)
    down = measure_download(2_000_000 if quick else 10_000_000,
                            loaded_latency=True)
    up = measure_upload(1_000_000 if quick else 5_000_000)
    bb = bufferbloat_report(lat.get("ping_ms"),
                            down.get("loaded_latency_ms") or [])
    readiness = readiness_verdicts(
        down.get("mbps"), up.get("mbps"), lat.get("ping_ms"),
        lat.get("jitter_ms"), bb.get("delta_ms"))
    consistency = consistency_from_samples(down.get("samples_mbps"))
    result = {"ok": bool(down.get("ok")), "latency": lat, "download": down,
              "upload": up, "bufferbloat": bb, "readiness": readiness,
              "consistency": consistency,
              "ts": datetime.now(timezone.utc).isoformat()}
    state = load_state()
    state["last_speed"] = result
    history = state.get("speed_history", [])
    if down.get("ok"):
        history.append({"ts": result["ts"],
                        "download_mbps": down.get("mbps"),
                        "upload_mbps": up.get("mbps"),
                        "ping_ms": lat.get("ping_ms"),
                        "jitter_ms": lat.get("jitter_ms"),
                        "bufferbloat_grade": bb.get("grade")})
        state["speed_history"] = history[-20:]
    result["history_consistency"] = history_consistency(state.get("speed_history", []))
    save_state(state)
    return result


# ----------------------------------------------------------------------
# Live latency monitor (TCP connect timing — honest label, no ICMP)
# ----------------------------------------------------------------------

def tcp_latency_ms(host, port=443, timeout=2.0):
    """Time one TCP connection. This is TCP connect latency, NOT ICMP ping
    (raw ICMP needs privileges) — the API/dashboard label it as such."""
    start = time.perf_counter()
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return round((time.perf_counter() - start) * 1000.0, 1)
    except OSError:
        return None


class LatencyMonitor:
    """Background sampler: gateway vs internet TCP latency every 2 s.

    Keeps the last 120 samples (~4 minutes), auto-stops after 30 minutes.
    Probe function is injectable for tests.
    """

    def __init__(self, probe_fn=None, interval=2.0, max_samples=120,
                 max_seconds=1800):
        self._probe = probe_fn or self._default_probe
        self.interval = interval
        self.max_samples = max_samples
        self.max_seconds = max_seconds
        self.samples = []
        self._thread = None
        self._stop = threading.Event()
        self._lock = threading.Lock()
        self.gateway = None
        self.started_at = None

    def _default_probe(self, gateway):
        gw_ms = tcp_latency_ms(gateway, 80) if gateway else None
        if gw_ms is None and gateway:
            gw_ms = tcp_latency_ms(gateway, 443)
        return {"gateway_ms": gw_ms,
                "internet_ms": tcp_latency_ms("1.1.1.1", 443)}

    @property
    def running(self):
        return self._thread is not None and self._thread.is_alive()

    def start(self, gateway=None):
        if self.running:
            return {"ok": True, "monitoring": True,
                    "message": "Monitor already running."}
        self.gateway = gateway or detect_gateway()
        self._stop.clear()
        self.started_at = time.monotonic()
        with self._lock:
            self.samples = []
        self._thread = threading.Thread(target=self._loop, daemon=True)
        self._thread.start()
        return {"ok": True, "monitoring": True,
                "message": "Monitoring started (TCP latency every %g s; "
                           "auto-stops after 30 minutes)." % self.interval}

    def stop(self):
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=3)
        self._thread = None
        return {"ok": True, "monitoring": False,
                "message": "Monitoring stopped."}

    def _loop(self):
        while not self._stop.is_set():
            if time.monotonic() - self.started_at > self.max_seconds:
                break
            try:
                probe = self._probe(self.gateway)
            except Exception:
                probe = {"gateway_ms": None, "internet_ms": None}
            sample = {"ts": datetime.now(timezone.utc).isoformat(),
                      "gateway_ms": probe.get("gateway_ms"),
                      "internet_ms": probe.get("internet_ms")}
            with self._lock:
                self.samples.append(sample)
                del self.samples[:-self.max_samples]
            self._stop.wait(self.interval)

    def snapshot(self):
        with self._lock:
            samples = list(self.samples)
        inet = [s["internet_ms"] for s in samples if s["internet_ms"] is not None]
        spikes = []
        if len(inet) >= 5:
            med = statistics.median(inet)
            threshold = max(2 * med, med + 50)
            spikes = [i for i, s in enumerate(samples)
                      if s["internet_ms"] is not None
                      and s["internet_ms"] > threshold]
        return {"ok": True, "monitoring": self.running,
                "probe_method": "TCP connect timing to gateway (port 80/443) "
                                "and 1.1.1.1 (port 443) — TCP latency, "
                                "not ICMP ping",
                "interval_seconds": self.interval,
                "max_samples": self.max_samples,
                "samples": samples, "spike_indexes": spikes}


MONITOR = LatencyMonitor()


# ----------------------------------------------------------------------
# DNS resolver comparison (DoH + plain UDP timing)
# ----------------------------------------------------------------------

def build_dns_query(name="example.com", qid=0x1234):
    header = struct.pack(">HHHHHH", qid, 0x0100, 1, 0, 0, 0)
    qname = b""
    for part in name.split("."):
        qname += bytes([len(part)]) + part.encode("ascii")
    qname += b"\x00"
    return header + qname + struct.pack(">HH", 1, 1)  # A, IN


def udp_dns_time(server_ip, timeout=2.0):
    """Time one plain DNS query over UDP to a resolver IP."""
    query = build_dns_query()
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.settimeout(timeout)
    try:
        start = time.perf_counter()
        sock.sendto(query, (server_ip, 53))
        data, _ = sock.recvfrom(2048)
        dt = (time.perf_counter() - start) * 1000.0
        if len(data) >= 2 and data[:2] == query[:2]:
            return round(dt, 1)
        return None
    except OSError:
        return None
    finally:
        sock.close()


def doh_query_time(doh_url, timeout=5.0):
    """Time one DNS-over-HTTPS JSON query."""
    sep = "&" if "?" in doh_url else "?"
    url = doh_url + sep + "name=example.com&type=A"
    req = urllib.request.Request(url, headers={
        "Accept": "application/dns-json",
        "User-Agent": "wifi-autofix-agent/" + VERSION})
    start = time.perf_counter()
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            body = resp.read()
        dt = (time.perf_counter() - start) * 1000.0
        if b"Answer" in body or b'"Status"' in body:
            return round(dt, 1)
        return None
    except (urllib.error.URLError, OSError):
        return None


def measure_dns(samples=3):
    results = []
    for r in DNS_RESOLVERS:
        udp_times = [t for t in (udp_dns_time(r["ip"]) for _ in range(samples)) if t is not None]
        doh_times = [t for t in (doh_query_time(r["doh"]) for _ in range(samples)) if t is not None]
        results.append({
            "ip": r["ip"], "name": r["name"],
            "udp_ms": round(statistics.median(udp_times), 1) if udp_times else None,
            "doh_ms": round(statistics.median(doh_times), 1) if doh_times else None,
        })
    def sort_key(item):
        # Router DNS uses plain UDP, so prefer UDP time; fall back to DoH.
        v = item["udp_ms"] if item["udp_ms"] is not None else item["doh_ms"]
        return (v is None, v if v is not None else 1e9)
    results.sort(key=sort_key)
    fastest = results[0] if results and sort_key(results[0])[0] is False else None
    return {"ok": fastest is not None, "resolvers": results,
            "fastest": fastest,
            "message": "" if fastest else "No resolver answered — check internet connection."}


def _pick_dns_pair(dns):
    """Fastest resolver normalized to its provider's canonical pair:
    primary first, matched secondary (never 8.8.4.4 primary)."""
    fastest = dns["fastest"]
    provider = _provider_for_ip(fastest["ip"])
    if provider:
        return ({"ip": provider["primary"], "name": provider["name"],
                 "udp_ms": fastest.get("udp_ms"),
                 "doh_ms": fastest.get("doh_ms")},
                provider["secondary"])
    secondary = None
    for r in dns["resolvers"]:
        if r["ip"] != fastest["ip"] and (r["udp_ms"] is not None or r["doh_ms"] is not None):
            secondary = r["ip"]
            break
    return fastest, secondary


# ----------------------------------------------------------------------
# PC-side DNS (Windows netsh) — fallback when the router locks DNS
# ----------------------------------------------------------------------

def _is_windows():
    return sys.platform.startswith("win")


def is_admin_windows():
    """True/False on Windows (ctypes IsUserAnAdmin); None elsewhere."""
    if not _is_windows():
        return None
    try:
        import ctypes
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:
        return None


def parse_netsh_interface_list(text):
    """Parse `netsh interface show interface` into adapter rows."""
    rows = []
    for line in text.splitlines():
        m = re.match(r"^\s*(Enabled|Disabled)\s+(Connected|Disconnected)\s+(\S+)\s+(.+?)\s*$", line)
        if m:
            rows.append({"admin_state": m.group(1), "state": m.group(2),
                         "type": m.group(3), "name": m.group(4).strip()})
    return rows


def pick_active_adapter(rows, wlan_name=None):
    """Adapter carrying the connection: the WLAN adapter if connected,
    else the first Connected+Enabled adapter."""
    connected = [r for r in rows
                 if r["state"] == "Connected" and r["admin_state"] == "Enabled"]
    if wlan_name:
        for r in connected:
            if r["name"].lower() == wlan_name.lower():
                return r["name"]
    return connected[0]["name"] if connected else None


def parse_netsh_dns_servers(text):
    """Parse `netsh interface ip show dns` output.

    Returns {"mode": "dhcp"|"static"|"unknown", "servers": [...]}.
    """
    mode = "unknown"
    servers = []
    collecting = False
    for raw in text.splitlines():
        line = raw.strip()
        low = line.lower()
        if "statically configured dns servers" in low:
            mode = "static"
            collecting = True
            servers.extend(re.findall(r"\d{1,3}(?:\.\d{1,3}){3}", line))
            continue
        if "dns servers configured through dhcp" in low:
            mode = "dhcp"
            collecting = True
            if "none" not in low:
                servers.extend(re.findall(r"\d{1,3}(?:\.\d{1,3}){3}", line))
            continue
        if collecting:
            m = re.fullmatch(r"(\d{1,3}(?:\.\d{1,3}){3})", line)
            if m:
                servers.append(m.group(1))
            elif line:
                collecting = False
    clean = []
    for s in servers:
        try:
            ipaddress.ip_address(s)
        except ValueError:
            continue
        if s not in clean:
            clean.append(s)
    return {"mode": mode, "servers": clean}


def _run_netsh(args, timeout=20):
    return subprocess.run(["netsh"] + list(args), capture_output=True,
                          text=True, timeout=timeout)


def detect_active_adapter(quick=False):
    """Name of the Windows adapter carrying the connection, or None.

    quick=True (used by /status) caps every probe at ~3 s and skips the
    slow PowerShell fallback, so the status endpoint can never hang the
    dashboard for tens of seconds behind netsh.
    """
    if not _is_windows():
        return None
    tmo = 3 if quick else 20
    wlan_name = None
    try:
        out = _run_netsh(["wlan", "show", "interfaces"], timeout=tmo).stdout
        m = re.search(r"^\s*Name\s*:\s*(.+?)\s*$", out, re.MULTILINE)
        if m:
            wlan_name = m.group(1).strip()
    except (OSError, subprocess.SubprocessError):
        pass
    try:
        out = _run_netsh(["interface", "show", "interface"], timeout=tmo).stdout
        name = pick_active_adapter(parse_netsh_interface_list(out), wlan_name)
        if name:
            return name
    except (OSError, subprocess.SubprocessError):
        pass
    if quick:
        return wlan_name
    try:  # PowerShell fallback
        out = subprocess.run(
            ["powershell", "-NoProfile", "-Command",
             "Get-NetAdapter | Where-Object Status -eq 'Up' | "
             "Select-Object -First 1 -ExpandProperty Name"],
            capture_output=True, text=True, timeout=5).stdout.strip()
        return out.splitlines()[0].strip() if out else None
    except (OSError, subprocess.SubprocessError):
        return None


def pc_dns_current(adapter=None, quick=False):
    """Read this PC's DNS config for the active adapter."""
    if not _is_windows():
        return {"ok": False, "supported": False,
                "message": "PC DNS reading uses Windows netsh; "
                           "not supported on this system."}
    adapter = adapter or detect_active_adapter(quick=quick)
    if not adapter:
        return {"ok": False, "supported": True,
                "message": "No connected network adapter found. "
                           "Connect to Wi-Fi first."}
    try:
        res = _run_netsh(["interface", "ip", "show", "dns", adapter],
                         timeout=3 if quick else 20)
    except (OSError, subprocess.SubprocessError) as exc:
        return {"ok": False, "supported": True, "adapter": adapter,
                "message": "netsh DNS read failed: %s" % exc}
    parsed = parse_netsh_dns_servers(res.stdout)
    return {"ok": True, "supported": True, "adapter": adapter,
            "mode": parsed.get("mode") or "dhcp",
            "servers": parsed.get("servers") or []}


_PC_DNS_CACHE = {"at": 0.0, "value": None}


def pc_dns_status():
    """Compact PC-DNS summary for /status (None when unavailable).

    Never raises and never blocks for long: quick probes only, result
    cached for 30 s so dashboard refreshes stay instant.
    """
    try:
        if not _is_windows():
            return None
        now = time.time()
        if now - _PC_DNS_CACHE["at"] < 30:
            return _PC_DNS_CACHE["value"]
        cur = pc_dns_current(quick=True)
        value = None
        if cur.get("ok"):
            value = {"adapter": cur.get("adapter") or "",
                     "mode": cur.get("mode") or "dhcp",
                     "servers": cur.get("servers") or []}
        _PC_DNS_CACHE["at"] = now
        _PC_DNS_CACHE["value"] = value
        return value
    except Exception:
        return None


_ADMIN_GUIDANCE = ("Windows refused the DNS change — it needs administrator "
                   "rights. Close the agent, right-click run-agent.bat and "
                   "choose 'Run as administrator', then run this fix again. "
                   "Nothing was changed.")


def _netsh_failed(res):
    out = ((res.stdout or "") + " " + (res.stderr or "")).lower()
    if res.returncode != 0:
        return True
    return ("elevation" in out or "access is denied" in out
            or ("requires" in out and "administrator" in out))


def _flush_dns_cache():
    try:
        subprocess.run(["ipconfig", "/flushdns"], capture_output=True,
                       text=True, timeout=5)
    except (OSError, subprocess.SubprocessError):
        pass


def set_pc_dns(primary, secondary=None, adapter=None):
    """Set static DNS on this PC's active adapter; verify by re-reading."""
    if not _is_windows():
        return {"ok": False, "supported": False,
                "message": "PC-side DNS setting uses Windows netsh. "
                           "Linux/macOS support is out of scope for this version."}
    cur = pc_dns_current(adapter)
    if not cur.get("ok"):
        return cur
    adapter = cur["adapter"]
    before = {"adapter": adapter, "mode": cur["mode"], "servers": cur["servers"]}
    wanted = [primary] + ([secondary] if secondary else [])
    if cur["mode"] == "static" and cur["servers"] == wanted:
        return {"ok": True, "supported": True, "before": before,
                "after": before,
                "message": "This PC already uses %s." % primary}
    if DRY_RUN:
        return {"ok": True, "supported": True, "before": before,
                "after": {"adapter": adapter, "mode": "static",
                          "servers": wanted},
                "dry_run": True,
                "message": "Dry run: would set this PC's DNS to %s." % primary}
    if is_admin_windows() is False:
        return {"ok": False, "supported": True, "before": before,
                "needs_admin": True, "message": _ADMIN_GUIDANCE}
    try:
        res = _run_netsh(["interface", "ip", "set", "dns", adapter,
                          "static", primary])
        if _netsh_failed(res):
            return {"ok": False, "supported": True, "before": before,
                    "needs_admin": True, "message": _ADMIN_GUIDANCE}
        if secondary:
            res2 = _run_netsh(["interface", "ip", "add", "dns", adapter,
                               secondary, "index=2"])
            if _netsh_failed(res2):
                return {"ok": False, "supported": True, "before": before,
                        "needs_admin": True, "message": _ADMIN_GUIDANCE}
    except (OSError, subprocess.SubprocessError) as exc:
        return {"ok": False, "supported": True, "before": before,
                "message": "netsh DNS change failed: %s" % exc}
    _flush_dns_cache()
    after_cur = pc_dns_current(adapter)
    after = {"adapter": adapter, "mode": after_cur.get("mode"),
             "servers": after_cur.get("servers", [])}
    ok = after["servers"] == wanted
    return {"ok": ok, "supported": True, "before": before, "after": after,
            "message": ("DNS set on this PC (%s) and verified. Pages start "
                        "loading sooner; raw download speed is unchanged."
                        % primary if ok else
                        "Submitted the DNS change but re-reading shows %s — "
                        "please check the adapter settings."
                        % (after["servers"] or "no servers"))}


def restore_pc_dns(before):
    """Undo a PC DNS change: restore previous servers, or DHCP."""
    if not _is_windows():
        return {"ok": False, "supported": False,
                "message": "PC-side DNS undo uses Windows netsh; "
                           "not supported on this system."}
    before = before or {}
    adapter = before.get("adapter") or detect_active_adapter()
    if not adapter:
        return {"ok": False, "supported": True,
                "message": "No connected network adapter found to restore."}
    if DRY_RUN:
        return {"ok": True, "supported": True, "dry_run": True,
                "message": "Dry run: would restore this PC's DNS."}
    if is_admin_windows() is False:
        return {"ok": False, "supported": True, "needs_admin": True,
                "message": _ADMIN_GUIDANCE}
    servers = before.get("servers") or []
    to_dhcp = before.get("mode") == "dhcp" or not servers
    try:
        if to_dhcp:
            res = _run_netsh(["interface", "ip", "set", "dns", adapter, "dhcp"])
            if _netsh_failed(res):
                return {"ok": False, "supported": True, "needs_admin": True,
                        "message": _ADMIN_GUIDANCE}
        else:
            res = _run_netsh(["interface", "ip", "set", "dns", adapter,
                              "static", servers[0]])
            if _netsh_failed(res):
                return {"ok": False, "supported": True, "needs_admin": True,
                        "message": _ADMIN_GUIDANCE}
            for i, extra in enumerate(servers[1:], start=2):
                _run_netsh(["interface", "ip", "add", "dns", adapter,
                            extra, "index=%d" % i])
    except (OSError, subprocess.SubprocessError) as exc:
        return {"ok": False, "supported": True,
                "message": "netsh DNS restore failed: %s" % exc}
    _flush_dns_cache()
    after_cur = pc_dns_current(adapter)
    after = {"adapter": adapter, "mode": after_cur.get("mode"),
             "servers": after_cur.get("servers", [])}
    ok = (after["mode"] == "dhcp") if to_dhcp else (after["servers"] == servers)
    return {"ok": ok, "supported": True, "before": before, "after": after,
            "message": "This PC's DNS restored." if ok else
                       "Restore submitted but could not verify it."}


# ----------------------------------------------------------------------
# Router session + admin-page form engine
# ----------------------------------------------------------------------

class RouterError(Exception):
    pass


class RouterTimeoutError(RouterError):
    """The router did not answer within the time budget.

    A subclass of RouterError so existing handlers keep working, but
    distinguishable: a timeout is an expected router-behavior outcome
    (slow ISP ONT admin UIs do this), never a bare "unexpected error".
    """


def _is_timeout_exc(exc):
    """True if an exception represents a network timeout."""
    if isinstance(exc, (TimeoutError, socket.timeout)):
        return True
    reason = getattr(exc, "reason", None)
    if isinstance(reason, (TimeoutError, socket.timeout)):
        return True
    if getattr(exc, "errno", None) in (110, 10060):  # ETIMEDOUT / WSAETIMEDOUT
        return True
    text = ("%s %s" % (exc, reason or "")).lower()
    return "timed out" in text or "timeout" in text


class FormParser(HTMLParser):
    """Collect HTML forms: action, method, fields with current values.

    Also collects each form's buttons (submit/button inputs and <button>
    elements, with name/value/text/onclick) and page-level links and
    standalone buttons — ONT reboot controls are often a lone button
    whose text or onclick carries the reboot signal, invisible to a
    fields-only parse.
    """

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.forms = []
        self.links = []          # {href, text, onclick}
        self.standalone_buttons = []  # {name, value, text, onclick}
        self._form = None
        self._select = None
        self._option = None
        self._textarea = None
        self._button = None      # <button> being captured
        self._link = None        # <a> being captured

    def _add_button(self, button):
        if self._form is not None:
            self._form["buttons"].append(button)
        else:
            self.standalone_buttons.append(button)

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "form":
            self._form = {"action": a.get("action", ""),
                          "method": (a.get("method") or "get").lower(),
                          "fields": {}, "buttons": []}
        elif tag == "button":
            self._button = {"name": a.get("name", ""),
                            "value": a.get("value", ""),
                            "text": "", "onclick": a.get("onclick", ""),
                            "type": (a.get("type") or "submit").lower()}
        elif tag == "a":
            self._link = {"href": a.get("href", ""), "text": "",
                          "onclick": a.get("onclick", "")}
        elif self._form is not None and tag == "input":
            itype = (a.get("type") or "text").lower()
            if itype in ("submit", "button", "image", "reset"):
                self._add_button({"name": a.get("name", ""),
                                  "value": a.get("value", ""),
                                  "text": a.get("value", ""),
                                  "onclick": a.get("onclick", ""),
                                  "type": itype})
                return
            name = a.get("name")
            if not name:
                return
            if itype in ("checkbox", "radio"):
                self._form["fields"][name] = {
                    "type": itype, "value": a.get("value", "on"),
                    "checked": "checked" in a}
            else:
                self._form["fields"][name] = {"type": itype,
                                              "value": a.get("value", "")}
        elif tag == "input" and (a.get("type") or "").lower() in (
                "submit", "button", "image"):
            self._add_button({"name": a.get("name", ""),
                              "value": a.get("value", ""),
                              "text": a.get("value", ""),
                              "onclick": a.get("onclick", ""),
                              "type": (a.get("type") or "button").lower()})
        elif self._form is not None and tag == "select":
            self._select = {"name": a.get("name"), "options": [], "value": None}
        elif self._select is not None and tag == "option":
            self._option = {"value": a.get("value"), "selected": "selected" in a,
                            "text": ""}
        elif self._form is not None and tag == "textarea":
            self._textarea = a.get("name")

    def handle_data(self, data):
        if self._option is not None:
            self._option["text"] += data
        if self._button is not None:
            self._button["text"] += data
        if self._link is not None:
            self._link["text"] += data

    def handle_endtag(self, tag):
        if tag == "button" and self._button is not None:
            self._button["text"] = self._button["text"].strip()
            self._add_button(self._button)
            self._button = None
        elif tag == "a" and self._link is not None:
            self._link["text"] = self._link["text"].strip()
            self.links.append(self._link)
            self._link = None
        elif tag == "option" and self._option is not None and self._select is not None:
            if self._option["value"] is None:
                self._option["value"] = self._option["text"].strip()
            self._select["options"].append(self._option)
            if self._option["selected"]:
                self._select["value"] = self._option["value"]
            self._option = None
        elif tag == "select" and self._select is not None and self._form is not None:
            if self._select["value"] is None and self._select["options"]:
                self._select["value"] = self._select["options"][0]["value"]
            if self._select["name"]:
                self._form["fields"][self._select["name"]] = {
                    "type": "select", "value": self._select["value"],
                    "options": [o["value"] for o in self._select["options"]]}
            self._select = None
        elif tag == "form" and self._form is not None:
            self.forms.append(self._form)
            self._form = None


def parse_forms(html_text):
    parser = FormParser()
    try:
        parser.feed(html_text or "")
    except Exception:
        return []
    return parser.forms


def parse_page_controls(html_text):
    """Parse a page's forms + links + standalone buttons (for controls
    like reboot buttons that live outside a classic form)."""
    parser = FormParser()
    try:
        parser.feed(html_text or "")
    except Exception:
        return {"forms": [], "links": [], "buttons": []}
    return {"forms": parser.forms, "links": parser.links,
            "buttons": parser.standalone_buttons}


def form_submit_data(form, overrides=None, button=None):
    """Build the POST body for a parsed form, preserving other fields.

    If `button` (a parsed button dict) is given and has a name, its
    name=value pair is included — browsers send the clicked button,
    and many ONT handlers check for exactly that pair.
    """
    data = {}
    for name, field in form["fields"].items():
        if field["type"] in ("checkbox", "radio"):
            if field.get("checked"):
                data[name] = field["value"]
        else:
            data[name] = field.get("value", "")
    if button and button.get("name"):
        data[button["name"]] = button.get("value", "")
    if overrides:
        data.update(overrides)
    return data


_FAMILY_SIGNATURES = [
    ("openwrt", ("luci", "openwrt")),
    ("tplink", ("tp-link", "tplink", "tp link")),
    ("netgear", ("netgear", "genie")),
    ("dlink", ("d-link", "dlink")),
    ("asus", ("asus", "rt-ac", "rt-ax", "rt-n")),
    # ISP ONTs: Huawei HG-series, ZTE F/ZXHN series, FiberHome, and
    # ISP-branded pages (e.g. Excitel). Short tokens like "ont" are
    # matched on word boundaries so "content" never false-fires.
    ("isp_ont", ("huawei", "echolife", "hg8245", "hg8145", "hg8546",
                 "hg630", "zte", "zxhn", "f660", "f670", "f680",
                 "fiberhome", "an5506", "gpon", "epon", "xpon",
                 "excitel", "optical network", "ont")),
]


def _match_family(text, url=""):
    """Match a router family from page text + final URL, or None.

    URL shapes count too: LuCI paths, ZTE getpage.gp, and Huawei-style
    /html/...asp admin trees are strong ONT signals even when the
    visible text carries no brand word.
    """
    low = (text or "").lower()
    url_low = (url or "").lower()
    if "luci" in url_low or "/cgi-bin/luci" in url_low:
        return "openwrt"
    if "getpage.gp" in url_low or "zxhn" in url_low:
        return "isp_ont"
    if "/html/" in url_low and ".asp" in url_low:
        return "isp_ont"
    for family, words in _FAMILY_SIGNATURES:
        for w in words:
            if w == "ont":
                if re.search(r"\bont\b", low):
                    return family
            elif w in low:
                return family
    return None


def _persist_family(family):
    """Cache a detected router family in state (never "unknown", so an
    unrecognized router still gets re-detected on a later run)."""
    if not family or family == "unknown":
        return
    try:
        state = load_state()
        if state.get("router_family") != family:
            state["router_family"] = family
            save_state(state)
    except Exception:
        pass


def _cached_family():
    """State-cached family if usable as a detection shortcut."""
    try:
        fam = load_state().get("router_family")
    except Exception:
        return None
    if fam and fam != "unknown" and fam in (
            "openwrt", "tplink", "netgear", "dlink", "asus", "isp_ont"):
        return fam
    return None


class RouterSession:
    """HTTP session to the user's own router admin pages (LAN only)."""

    def __init__(self, gateway, username="", password="",
                 request_timeout=ROUTER_REQUEST_TIMEOUT):
        if not gateway or not is_private_ip(gateway):
            raise RouterError("Refusing to contact a non-local router address.")
        self.gateway = gateway
        self.base = "http://" + gateway
        self.username = username or ""
        self.password = password or ""
        self.jar = http.cookiejar.CookieJar()
        self.opener = urllib.request.build_opener(
            urllib.request.HTTPCookieProcessor(self.jar))
        self.logged_in = False
        self.family = None
        self.deadline = None  # monotonic total-budget deadline, if set
        self.request_timeout = request_timeout

    def _request(self, url, data=None, timeout=None):
        if timeout is None:
            timeout = self.request_timeout
        if self.deadline is not None:
            remaining = self.deadline - time.monotonic()
            if remaining <= 0:
                raise RouterTimeoutError(
                    "Router didn't answer in time (time budget used up).")
            timeout = min(timeout, remaining)
        headers = {"User-Agent": "wifi-autofix-agent/" + VERSION}
        if self.username or self.password:
            token = base64.b64encode(
                ("%s:%s" % (self.username, self.password)).encode()).decode()
            headers["Authorization"] = "Basic " + token
        body = None
        if data is not None:
            body = urllib.parse.urlencode(data).encode()
            headers["Content-Type"] = "application/x-www-form-urlencoded"
        req = urllib.request.Request(url, data=body, headers=headers)
        try:
            with self.opener.open(req, timeout=timeout) as resp:
                raw = resp.read()
                charset = resp.headers.get_content_charset() or "utf-8"
                return resp.status, resp.geturl(), raw.decode(charset, "replace")
        except urllib.error.HTTPError as exc:
            try:
                raw = exc.read()
            except Exception:
                raw = b""
            return exc.code, url, raw.decode("utf-8", "replace")
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            if _is_timeout_exc(exc):
                raise RouterTimeoutError(
                    "Router didn't answer in time (request timed out).")
            raise

    def get(self, path, timeout=None):
        url = path if path.startswith("http") else self.base + path
        return self._request(url, timeout=timeout)

    def post(self, path, data, timeout=None):
        url = path if path.startswith("http") else self.base + path
        return self._request(url, data=data, timeout=timeout)

    # -- family detection ------------------------------------------------

    def detect_family(self, budget=FAMILY_DETECT_BUDGET):
        """Identify the router family from its login/admin pages.

        Runs on its OWN budget (detection gates everything else, so it
        must not starve or be starved by the login/op budgets): a slow
        page never aborts detection — it moves to the next candidate
        while budget remains. Raises RouterTimeoutError only when NO
        page answered at all within the budget. A detected family is
        persisted to state so later fixes skip re-detection.
        """
        detect_deadline = time.monotonic() + budget
        if self.deadline is not None:
            detect_deadline = min(detect_deadline, self.deadline)
        answered = False
        paths = ("/", "/index.html", "/login.html", "/login.asp",
                 "/html/login.html", "/cgi-bin/luci/")
        for path in paths:
            if time.monotonic() >= detect_deadline:
                break
            outer_deadline = self.deadline
            self.deadline = detect_deadline
            try:
                status, url, text = self.get(path)
                answered = True
            except RouterTimeoutError:
                continue  # slow page: try the next candidate
            except (urllib.error.URLError, OSError):
                continue
            finally:
                self.deadline = outer_deadline
            family = _match_family(text, url)
            if family:
                self.family = family
                _persist_family(family)
                return family
        if not answered:
            raise RouterTimeoutError(
                "Router didn't answer in time during family detection "
                "(no admin page responded within %d s)." % int(budget))
        self.family = "unknown"
        return "unknown"

    # -- login -----------------------------------------------------------

    def login(self):
        """Try to establish an admin session. Returns (ok, message).

        Timeouts raise RouterTimeoutError (callers may retry once with a
        fresh session); other network failures become a plain RouterError
        instead of leaking out as a generic "unexpected error".
        """
        try:
            return self._login()
        except RouterTimeoutError:
            raise
        except (urllib.error.URLError, OSError) as exc:
            if _is_timeout_exc(exc):
                raise RouterTimeoutError(
                    "Router didn't answer in time during login.")
            raise RouterError(
                "Could not reach the router login page (%s)." % exc)

    def _login(self):
        family = self.family or self.detect_family()
        if family == "openwrt":
            status, _u, text = self.get("/cgi-bin/luci/")
            if "logout" in text.lower():
                self.logged_in = True
                return True, "Already logged in (OpenWrt)."
            status, _u, text = self.post("/cgi-bin/luci/",
                                         {"luci_username": self.username or "root",
                                          "luci_password": self.password})
            if "logout" in text.lower() or "overview" in text.lower():
                self.logged_in = True
                return True, "Logged in (OpenWrt LuCI)."
            return False, "OpenWrt login failed — check the admin password."
        # Generic: basic-auth routers answer directly; form-login routers
        # expose a login form we can fill with the user's own credentials.
        # ONT login forms often live on their own page, so if "/" carries
        # no password form, probe the usual login paths before giving up.
        status, _u, text = self.get("/")
        low = text.lower()
        if status == 200 and any(w in low for w in
                                 ("wireless", "status", "logout", "settings")) \
                and "login" not in low[:2000]:
            self.logged_in = True
            return True, "Router admin reachable."
        login_pages = [("/", text)]
        if not any(f["type"] == "password"
                   for form in parse_forms(text)
                   for f in form["fields"].values()):
            for extra in ("/login.asp", "/login.html", "/html/login.html",
                          "/cgi-bin/login"):
                try:
                    s2, _u2, t2 = self.get(extra)
                except RouterTimeoutError:
                    continue
                except (urllib.error.URLError, OSError):
                    continue
                if s2 == 200:
                    login_pages.append((extra, t2))
        for _page, page_text in login_pages:
            for form in parse_forms(page_text):
                fields = form["fields"]
                pw_field = next((n for n, f in fields.items() if f["type"] == "password"), None)
                if pw_field:
                    user_field = next((n for n in fields
                                       if "user" in n.lower() or "name" in n.lower()), None)
                    data = form_submit_data(form, {pw_field: self.password})
                    if user_field:
                        data[user_field] = self.username
                    action = urllib.parse.urljoin(self.base + "/", form["action"] or "/")
                    status2, _u2, text2 = self.post(action, data)
                    low2 = text2.lower()
                    if status2 == 200 and "login" not in low2[:2000] or "logout" in low2:
                        self.logged_in = True
                        return True, "Logged in via router login form."
                    return False, ("Router login form rejected the credentials — "
                                   "check the admin username/password.")
        if status == 401:
            return False, "Router asks for credentials the agent could not use (401)."
        # Reachable but no obvious login: proceed read-only; actions will
        # verify individually before claiming support.
        self.logged_in = status == 200
        return self.logged_in, "Router page reachable; login state unverified."


# Candidate admin pages per family. The form engine only ever submits a
# form it successfully parsed (preserving the other fields), and every
# change is re-read afterwards to verify — never blind-submit.
WIRELESS_PAGES = {
    "tplink": ["/userRpm/WlanNetworkRpm.htm", "/userRpm/WlanNetworkRpm5G.htm",
               "/userRpm/WlanNetworkRpm5G_2.htm"],
    "netgear": ["/WLG_wireless.htm", "/WLG_wireless2.htm"],
    "dlink": ["/wireless.asp", "/bsc_wlan.php", "/wireless.htm"],
    "asus": ["/Advanced_Wireless_Content.asp", "/Advanced_Wireless5g_Content.asp"],
    "openwrt": ["/cgi-bin/luci/admin/network/wireless"],
    "isp_ont": ["/html/amp/wlanbasic/wlanbasic.asp", "/wlan.asp", "/wireless.asp"],
    "unknown": ["/wireless.asp", "/wireless.htm", "/wlan.asp", "/admin/wireless"],
}
WPS_PAGES = {
    "tplink": ["/userRpm/WpsCfgRpm.htm"],
    "netgear": ["/WLG_wps.htm", "/wps.htm"],
    "dlink": ["/adv_wps.php", "/wps.asp"],
    "asus": ["/Advanced_WPS_Content.asp"],
    "openwrt": ["/cgi-bin/luci/admin/network/wireless"],
    "isp_ont": ["/wps.asp"],
    "unknown": ["/wps.asp", "/wps.htm"],
}
WAN_PAGES = {
    "tplink": ["/userRpm/WanCfgRpm.htm", "/userRpm/NetworkCfgRpm.htm"],
    "netgear": ["/BAS_ether.htm", "/WAN_wan.htm"],
    "dlink": ["/wan.asp", "/bsc_internet.php"],
    "asus": ["/Advanced_WAN_Content.asp"],
    "openwrt": ["/cgi-bin/luci/admin/network/network"],
    "isp_ont": ["/wan.asp", "/html/bbsp/wan/wan.asp"],
    "unknown": ["/wan.asp", "/wan.htm", "/network.asp"],
}
REBOOT_PAGES = {
    "tplink": ["/userRpm/SysRebootRpm.htm"],
    "netgear": ["/reboot.htm", "/FW_reboot.htm"],
    "dlink": ["/reboot.asp", "/tools_system.php"],
    "asus": ["/Advanced_System_Content.asp"],
    "openwrt": ["/cgi-bin/luci/admin/system/reboot"],
    # ISP ONTs: Huawei HG-series reset/management trees, ZTE getpage
    # management, FiberHome system pages, plus generic locations. The
    # control finder only ever submits a parsed reboot control (never
    # a factory-reset form), so a broad candidate list stays safe.
    "isp_ont": ["/html/ssmp/reset/reset.asp",
                "/html/ssmp/management/reset.asp",
                "/html/ssmp/management/management.asp",
                "/getpage.gp?pid=1002&nextpage=management/reboot.gp",
                "/reboot.asp", "/restart.asp", "/reset.asp",
                "/management.asp", "/system.asp", "/maintenance.asp"],
    "unknown": ["/reboot.asp", "/reboot.htm", "/restart.asp",
                "/reboot.html", "/restart.html", "/reset.asp",
                "/system/reboot.asp", "/admin/reboot.asp",
                "/reboot.cgi", "/cgi-bin/reboot", "/system.asp",
                "/management.asp", "/tools_system.php",
                "/maintenance.asp"],
}
STATUS_PAGES = {
    "tplink": ["/userRpm/StatusRpm.htm"],
    "netgear": ["/RST_status.htm", "/start.htm"],
    "dlink": ["/status.asp", "/st_device.php"],
    "asus": ["/index.asp"],
    "openwrt": ["/cgi-bin/luci/admin/status/overview"],
    "isp_ont": ["/status.asp", "/html/ssmp/deviceinfo/deviceinfo.asp"],
    "unknown": ["/status.asp", "/status.htm", "/index.html", "/"],
}


def _pages_for(table, family):
    pages = list(table.get(family, []))
    for p in table.get("unknown", []):
        if p not in pages:
            pages.append(p)
    return pages


def _find_channel_field(form):
    """Return (field_name, current_value, options) for a channel select."""
    for name, field in form["fields"].items():
        if "channel" not in name.lower():
            continue
        if field["type"] == "select":
            numeric = [o for o in field.get("options", [])
                       if str(o).strip().isdigit()]
            if numeric:
                return name, field.get("value"), numeric
        elif field["type"] in ("text", "number"):
            return name, field.get("value"), []
    return None


def _form_band(form, page_url, options):
    """Guess which band a wireless form controls."""
    url_low = page_url.lower()
    if "5g" in url_low or "5ghz" in url_low or "5_ghz" in url_low:
        return "5"
    nums = [int(o) for o in options if str(o).strip().isdigit()]
    if nums and min(nums) > 14:
        return "5"
    if nums and max(nums) <= 14:
        return "2.4"
    for name, field in form["fields"].items():
        if "band" in name.lower() and str(field.get("value", "")).strip() in ("5", "5GHz"):
            return "5"
    return "2.4"


def find_wireless_form(session, band):
    """Locate the parsed wireless form for a band. Returns dict or None."""
    for page in _pages_for(WIRELESS_PAGES, session.family or "unknown"):
        _check_deadline(session)
        try:
            status, url, text = session.get(page)
        except RouterTimeoutError:
            raise
        except (urllib.error.URLError, OSError) as exc:
            if _is_timeout_exc(exc):
                raise RouterTimeoutError(
                    "Router didn't answer in time (wireless page timed out).")
            continue
        if status != 200:
            continue
        for form in parse_forms(text):
            found = _find_channel_field(form)
            if not found:
                continue
            name, value, options = found
            if _form_band(form, url, options) == band:
                return {"page": page, "url": url, "form": form,
                        "channel_field": name, "current": value,
                        "options": options}
    return None


def read_channel(session, band):
    found = find_wireless_form(session, band)
    if not found:
        return None
    try:
        return int(found["current"])
    except (TypeError, ValueError):
        return None


def set_channel(session, band, channel):
    """Set a Wi-Fi channel via a parsed form; verify by re-reading."""
    found = find_wireless_form(session, band)
    if not found:
        return {"ok": False, "supported": False,
                "message": "Could not find a %s GHz channel setting on this "
                           "router's admin pages — not supported here." % band}
    before = found["current"]
    if found["options"] and str(channel) not in [str(o) for o in found["options"]]:
        return {"ok": False, "supported": False, "before": before,
                "message": "Channel %s is not offered by this router for %s GHz."
                           % (channel, band)}
    if DRY_RUN:
        return {"ok": True, "supported": True, "before": before,
                "after": str(channel), "dry_run": True,
                "message": "Dry run: would set %s GHz channel %s → %s."
                           % (band, before, channel)}
    action = urllib.parse.urljoin(found["url"], found["form"]["action"] or found["page"])
    data = form_submit_data(found["form"], {found["channel_field"]: str(channel)})
    try:
        session.post(action, data)
    except RouterTimeoutError:
        return {"ok": False, "supported": True, "before": before,
                "after": None, "reason": "submit_timeout",
                "message": "Found the channel setting, but the router "
                           "didn't answer in time when saving — the change "
                           "may not have applied. Check the router page."}
    time.sleep(2)
    try:
        after = read_channel(session, band)
    except RouterTimeoutError:
        return {"ok": False, "supported": True, "before": before,
                "after": None, "reason": "verify_timeout",
                "message": "Submitted the channel change, but the router "
                           "didn't answer in time to confirm it. Check "
                           "the router page manually."}
    ok = after is not None and int(after) == int(channel)
    return {"ok": ok, "supported": True, "before": before,
            "after": str(after) if after is not None else None,
            "message": ("Channel set and verified." if ok else
                        "Submitted the change but could not verify the new "
                        "channel — check the router page manually.")}


def _find_field(forms, name_pred, type_pred=None):
    for form in forms:
        for name, field in form["fields"].items():
            if name_pred(name.lower()) and (type_pred is None or type_pred(field)):
                return form, name, field
    return None


def _dns_candidate_pages(session):
    """Pages to check for a DNS form.

    ISP ONTs rarely expose DNS and their admin UIs are slow, so for
    isp_ont probe only the short ONT list — not the generic fallbacks
    that made the probe crawl page after page.
    """
    family = session.family or "unknown"
    if family == "isp_ont":
        return list(WAN_PAGES["isp_ont"])
    return _pages_for(WAN_PAGES, family)


def _find_dns_form(session):
    """Locate the router's DNS settings form, or None if not exposed.

    Returns (page, url, (form, dns1_name, dns1_field)). Read-only.
    Raises RouterTimeoutError if the router stops answering in time —
    callers turn that into "router DNS unavailable", never a hang.
    """
    for page in _dns_candidate_pages(session):
        if getattr(session, "deadline", None) is not None \
                and session.deadline - time.monotonic() <= 0:
            raise RouterTimeoutError(
                "Router didn't answer in time (DNS probe budget used up).")
        try:
            status, url, text = session.get(page)
        except RouterTimeoutError:
            raise
        except (urllib.error.URLError, OSError) as exc:
            if _is_timeout_exc(exc):
                raise RouterTimeoutError(
                    "Router didn't answer in time (DNS page timed out).")
            continue
        if status != 200:
            continue
        forms = parse_forms(text)
        hit = _find_field(forms, lambda n: ("dns" in n and ("1" in n or "pri" in n or n == "dns")))
        if hit:
            return page, url, hit
    return None


def _persist_dns_support(supported, reason, family=None):
    """Cache the router-DNS verdict + why, so plans stop retrying it."""
    state = load_state()
    if supported is not None:
        state["router_dns_supported"] = supported
    state["router_dns_reason"] = reason
    if family:
        state["router_family"] = family
    save_state(state)
    return state


def probe_router_dns(config):
    """Does this router expose a DNS setting? True/False, None if unknown.

    Logs in (one retry with a fresh session on timeout) and looks for
    the DNS form without changing anything, all inside DNS_PROBE_BUDGET.
    Outcomes:
      form found  -> True,  cached supported=True  (reason form_found)
      no form     -> False, cached supported=False (reason no_form)
      timeout     -> False, cached supported=False (reason timeout) —
                     a router that won't answer is treated as "router
                     DNS unavailable", so the plan offers PC DNS instead
                     of retrying a hanging probe forever.
      login fail  -> None (unknown; reason login_failed cached so the
                     plan can still offer PC DNS, and saving fresh
                     credentials clears it for a re-probe)
    """
    try:
        session = get_session(config, budget=DNS_PROBE_BUDGET,
                              retry_on_timeout=True,
                              detect_budget=10.0, login_budget=15.0)
    except RouterTimeoutError:
        _persist_dns_support(False, "timeout")
        return False
    except RouterError:
        _persist_dns_support(None, "login_failed")
        return None
    try:
        found = _find_dns_form(session) is not None
    except RouterTimeoutError:
        _persist_dns_support(False, "timeout", getattr(session, "family", None))
        return False
    _persist_dns_support(found, "form_found" if found else "no_form",
                         getattr(session, "family", None))
    return found


def set_dns(session, primary, secondary=None):
    found = _find_dns_form(session)
    if found:
        page, url, hit = found
        form, dns1_name, dns1_field = hit
        before = {"dns1": dns1_field.get("value", "")}
        overrides = {dns1_name: primary}
        hit2 = _find_field([form], lambda n: "dns" in n and ("2" in n or "sec" in n))
        if hit2 and secondary:
            before["dns2"] = hit2[2].get("value", "")
            overrides[hit2[1]] = secondary
        # Many routers need "use these DNS" mode enabled first.
        mode = _find_field([form], lambda n: "dns" in n and ("mode" in n or "manual" in n or "static" in n))
        if mode and mode[2]["type"] == "select":
            opts = [str(o).lower() for o in mode[2].get("options", [])]
            for i, o in enumerate(opts):
                if "manual" in o or "static" in o or "user" in o:
                    overrides[mode[1]] = mode[2]["options"][i]
                    break
        if DRY_RUN:
            return {"ok": True, "supported": True, "before": before,
                    "after": overrides, "dry_run": True,
                    "message": "Dry run: would set DNS to %s." % primary}
        action = urllib.parse.urljoin(url, form["action"] or page)
        try:
            session.post(action, form_submit_data(form, overrides))
        except RouterTimeoutError:
            # The form exists (router DNS is supported) but the submit
            # timed out — the change may or may not have landed. Say so
            # plainly; do not claim success or "unsupported".
            return {"ok": False, "supported": True, "before": before,
                    "after": {"dns1": None}, "reason": "submit_timeout",
                    "message": "Found the DNS setting, but the router "
                               "didn't answer in time when saving — the "
                               "change may not have applied. Check the "
                               "router page, or use the PC DNS fix."}
        time.sleep(2)
        # Verify by re-reading the same page.
        verify_timed_out = False
        try:
            _s, _u, text2 = session.get(page)
            hit_after = _find_field(parse_forms(text2),
                                    lambda n: ("dns" in n and ("1" in n or "pri" in n or n == "dns")))
            after_val = hit_after[2].get("value", "") if hit_after else None
        except RouterTimeoutError:
            after_val = None
            verify_timed_out = True
        except (urllib.error.URLError, OSError):
            after_val = None
        ok = after_val == primary
        result = {"ok": ok, "supported": True, "before": before,
                  "after": {"dns1": after_val},
                  "message": ("DNS set and verified." if ok else
                              "Submitted DNS change but could not verify it.")}
        if verify_timed_out:
            result["reason"] = "verify_timeout"
            result["message"] = ("Submitted the DNS change, but the "
                                 "router didn't answer in time to confirm "
                                 "it. Check the router page manually.")
        elif not ok:
            result["reason"] = "form_rejected"
            result["message"] = ("The router's DNS form did not accept "
                                 "the change (it re-read as %r). Some ISP "
                                 "routers lock DNS even when a form is "
                                 "shown — the PC DNS fix works instead."
                                 % (after_val,))
        return result
    return {"ok": False, "supported": False, "reason": "no_form",
            "message": "No DNS setting found on this router's admin pages — "
                       "not supported here (some ISP routers lock DNS)."}


def set_wps(session, enabled):
    for page in _pages_for(WPS_PAGES, session.family or "unknown"):
        _check_deadline(session)
        try:
            status, url, text = session.get(page)
        except RouterTimeoutError:
            raise
        except (urllib.error.URLError, OSError) as exc:
            if _is_timeout_exc(exc):
                raise RouterTimeoutError(
                    "Router didn't answer in time (WPS page timed out).")
            continue
        if status != 200:
            continue
        forms = parse_forms(text)
        hit = _find_field(forms, lambda n: "wps" in n)
        if not hit:
            continue
        form, name, field = hit
        if field["type"] in ("checkbox", "radio"):
            before = "on" if field.get("checked") else "off"
            overrides = {}
            if enabled:
                overrides[name] = field["value"]
            data = form_submit_data(form, overrides)
            if not enabled:
                data.pop(name, None)  # unchecked checkbox = absent field
        elif field["type"] == "select":
            before = field.get("value")
            opts = field.get("options", [])
            target = None
            for o in opts:
                low = str(o).lower()
                if enabled and low in ("1", "on", "enable", "enabled", "true"):
                    target = o
                if not enabled and low in ("0", "off", "disable", "disabled", "false"):
                    target = o
            if target is None:
                continue
            data = form_submit_data(form, {name: target})
        else:
            continue
        if DRY_RUN:
            return {"ok": True, "supported": True, "before": before,
                    "after": "on" if enabled else "off", "dry_run": True,
                    "message": "Dry run: would turn WPS %s." % ("on" if enabled else "off")}
        action = urllib.parse.urljoin(url, form["action"] or page)
        try:
            session.post(action, data)
        except RouterTimeoutError:
            return {"ok": False, "supported": True, "before": before,
                    "after": None, "reason": "submit_timeout",
                    "message": "Found the WPS setting, but the router "
                               "didn't answer in time when saving — the "
                               "change may not have applied."}
        time.sleep(2)
        try:
            after = read_wps(session)
        except RouterTimeoutError:
            return {"ok": False, "supported": True, "before": before,
                    "after": None, "reason": "verify_timeout",
                    "message": "Submitted the WPS change, but the router "
                               "didn't answer in time to confirm it."}
        ok = (after == ("on" if enabled else "off"))
        return {"ok": ok, "supported": True, "before": before, "after": after,
                "message": ("WPS state verified." if ok else
                            "Submitted WPS change but could not verify it.")}
    return {"ok": False, "supported": False,
            "message": "No WPS setting found on this router — not supported here."}


def read_wps(session):
    for page in _pages_for(WPS_PAGES, session.family or "unknown"):
        _check_deadline(session)
        try:
            status, _url, text = session.get(page)
        except RouterTimeoutError:
            raise
        except (urllib.error.URLError, OSError) as exc:
            if _is_timeout_exc(exc):
                raise RouterTimeoutError(
                    "Router didn't answer in time (WPS page timed out).")
            continue
        if status != 200:
            continue
        hit = _find_field(parse_forms(text), lambda n: "wps" in n)
        if not hit:
            continue
        field = hit[2]
        if field["type"] in ("checkbox", "radio"):
            return "on" if field.get("checked") else "off"
        if field["type"] == "select":
            v = str(field.get("value", "")).lower()
            return "on" if v in ("1", "on", "enable", "enabled", "true") else "off"
    return None


SQM_PAGES = {
    "openwrt": ["/cgi-bin/luci/admin/network/sqm"],
}


def _find_sqm_fields(form):
    """Locate download/upload/enabled fields in an SQM form, or None."""
    down = up = enabled = None
    for name, field in form["fields"].items():
        low = name.lower()
        if "download" in low and field["type"] in ("text", "number"):
            down = (name, field)
        elif "upload" in low and field["type"] in ("text", "number"):
            up = (name, field)
        elif "enabled" in low and field["type"] in ("checkbox", "radio"):
            enabled = (name, field)
    if down and up:
        return {"download": down, "upload": up, "enabled": enabled}
    return None


def find_sqm_form(session):
    """Locate a safely identifiable SQM form (OpenWrt LuCI), or None."""
    for page in SQM_PAGES.get(session.family or "", []):
        _check_deadline(session)
        try:
            status, url, text = session.get(page)
        except RouterTimeoutError:
            raise
        except (urllib.error.URLError, OSError) as exc:
            if _is_timeout_exc(exc):
                raise RouterTimeoutError(
                    "Router didn't answer in time (SQM page timed out).")
            continue
        if status != 200:
            continue
        for form in parse_forms(text):
            fields = _find_sqm_fields(form)
            if fields:
                return {"page": page, "url": url, "form": form,
                        "fields": fields}
    return None


def read_sqm(session):
    found = find_sqm_form(session)
    if not found:
        return None
    f = found["fields"]
    en = f["enabled"]
    return {"download_kbps": f["download"][1].get("value"),
            "upload_kbps": f["upload"][1].get("value"),
            "enabled": bool(en[1].get("checked")) if en else None}


def set_sqm(session, download_kbps, upload_kbps):
    """Enable SQM with bandwidth caps; verify by re-reading. OpenWrt only."""
    found = find_sqm_form(session)
    if not found:
        return {"ok": False, "supported": False,
                "message": "No SQM form found on this router — SQM set is "
                           "implemented for OpenWrt (LuCI) only."}
    before = read_sqm(session)
    f = found["fields"]
    overrides = {f["download"][0]: str(int(download_kbps)),
                 f["upload"][0]: str(int(upload_kbps))}
    if f["enabled"]:
        overrides[f["enabled"][0]] = f["enabled"][1]["value"]
    if DRY_RUN:
        return {"ok": True, "supported": True, "before": before,
                "after": {"download_kbps": str(int(download_kbps)),
                          "upload_kbps": str(int(upload_kbps)),
                          "enabled": True},
                "dry_run": True,
                "message": "Dry run: would enable SQM at %d/%d kbps."
                           % (download_kbps, upload_kbps)}
    action = urllib.parse.urljoin(found["url"], found["form"]["action"] or found["page"])
    try:
        session.post(action, form_submit_data(found["form"], overrides))
    except RouterTimeoutError:
        return {"ok": False, "supported": True, "before": before,
                "after": None, "reason": "submit_timeout",
                "message": "Found the SQM settings, but the router "
                           "didn't answer in time when saving — the "
                           "change may not have applied."}
    time.sleep(2)
    try:
        after = read_sqm(session)
    except RouterTimeoutError:
        return {"ok": False, "supported": True, "before": before,
                "after": None, "reason": "verify_timeout",
                "message": "Submitted SQM settings, but the router "
                           "didn't answer in time to confirm them."}
    ok = bool(after and str(after.get("download_kbps")) == str(int(download_kbps))
              and str(after.get("upload_kbps")) == str(int(upload_kbps)))
    return {"ok": ok, "supported": True, "before": before, "after": after,
            "message": ("SQM enabled and verified." if ok else
                        "Submitted SQM settings but could not verify them.")}


def sqm_guidance(family, download_kbps, upload_kbps):
    """Exact values to set manually, per router family (guidance-only)."""
    where = {
        "tplink": "Advanced → QoS (or Bandwidth Control): enable QoS, set "
                  "total bandwidth to the values below, prioritise your "
                  "call/gaming devices.",
        "netgear": "Advanced → Setup → QoS Setup: enable QoS, set uplink/"
                   "downlink limits to the values below.",
        "dlink": "Advanced → QoS Engine: enable traffic shaping, set "
                 "uplink/downlink speeds to the values below.",
        "asus": "Adaptive QoS → QoS: enable, choose your priority mode, set "
                "bandwidth limits to the values below (or use Traditional "
                "QoS with these caps).",
        "isp_ont": "ISP routers often hide QoS. Look for QoS/Bandwidth "
                   "Control in the admin pages; if absent, the reliable "
                   "fix is a router with SQM (e.g. OpenWrt) behind the "
                   "ONT, or ask the ISP about line quality.",
        "unknown": "Look for QoS / SQM / Bandwidth Control in the router "
                   "admin pages and set the caps below.",
    }.get(family or "unknown",
          "Look for QoS / SQM / Bandwidth Control in the router admin "
          "pages and set the caps below.")
    return ("Set bandwidth caps to about 90%% of your measured speed so "
            "the queue stays short: download %d kbps, upload %d kbps. %s"
            % (download_kbps, upload_kbps, where))


def enable_5ghz(session):
    found = find_wireless_form(session, "5")
    if not found:
        return {"ok": False, "supported": False,
                "message": "No 5 GHz settings found — this router may be "
                           "2.4 GHz only, or 5 GHz is already managed "
                           "elsewhere."}
    form = found["form"]
    hit = _find_field([form], lambda n: any(w in n for w in
                                            ("enable", "radio", "wireless", "wlan", "ap")))
    if not hit:
        return {"ok": True, "supported": True, "before": "on", "after": "on",
                "message": "5 GHz settings exist and no off-switch was found — "
                           "treating 5 GHz as already enabled."}
    _f, name, field = hit
    if field["type"] in ("checkbox", "radio"):
        before = "on" if field.get("checked") else "off"
        if before == "on":
            return {"ok": True, "supported": True, "before": "on", "after": "on",
                    "message": "5 GHz is already enabled."}
        if DRY_RUN:
            return {"ok": True, "supported": True, "before": "off", "after": "on",
                    "dry_run": True, "message": "Dry run: would enable 5 GHz."}
        action = urllib.parse.urljoin(found["url"], form["action"] or found["page"])
        try:
            session.post(action, form_submit_data(form, {name: field["value"]}))
        except RouterTimeoutError:
            return {"ok": False, "supported": True, "before": "off",
                    "after": None, "reason": "submit_timeout",
                    "message": "Found the 5 GHz switch, but the router "
                               "didn't answer in time when saving — it "
                               "may still be off. Re-scan to check."}
        time.sleep(2)
        return {"ok": True, "supported": True, "before": "off", "after": "on",
                "message": "5 GHz enable submitted. Re-scan to confirm the "
                           "5 GHz network appears."}
    return {"ok": False, "supported": False,
            "message": "Found 5 GHz settings but no clear enable switch."}


# -- restart: control finding, verification, progress -------------------

_REBOOT_WORDS = ("reboot", "restart", "re-start", "重新启动", "重启")
_FACTORY_WORDS = ("factory", "restore default", "default settings",
                  "restore defaults", "恢复出厂", "erase all",
                  "format")


def _has_factory_words(text):
    low = (text or "").lower()
    return any(w in low for w in _FACTORY_WORDS)


def _has_reboot_words(text):
    low = (text or "").lower()
    return any(w in low for w in _REBOOT_WORDS)


def _restart_candidate_pages(family):
    """Reboot-page candidates: family list first, then ONT + generic
    sets (an "unknown" family still tries everything)."""
    pages = []
    for table_key in (family or "unknown", "isp_ont", "unknown"):
        for p in REBOOT_PAGES.get(table_key, []):
            if p not in pages:
                pages.append(p)
    return pages


def _onclick_url(onclick):
    """Extract a navigation URL from an onclick handler, or None."""
    if not onclick:
        return None
    m = re.search(r"(?:location(?:\.href)?\s*=\s*|window\.open\(\s*)"
                  r"['\"]([^'\"]+)['\"]", onclick)
    if m:
        return m.group(1)
    m = re.search(r"['\"]([^'\"]*(?:reboot|restart)[^'\"]*)['\"]",
                  onclick, re.IGNORECASE)
    return m.group(1) if m else None


def find_reboot_control(text, url, page=""):
    """Find a safe reboot control on an admin page, or None.

    Returns {"kind": "form", "form":..., "button":...|None,
    "action":...} or {"kind": "get", "url":...}. Safety rules:
    a control counts only with an explicit reboot signal (button
    name/value/text, form action, field names, link/onclick target);
    anything mentioning factory reset is excluded outright; a bare
    "reset" counts only on a known reboot page (Huawei's reset.asp
    IS its restart page) and never with factory words present.
    """
    controls = parse_page_controls(text)
    known_reboot_page = any(
        page.split("?")[0].endswith(p.split("?")[0])
        for pages in REBOOT_PAGES.values() for p in pages)
    candidates = []  # (score, control)

    def reset_ok(blob):
        return ("reset" in blob and known_reboot_page
                and not _has_factory_words(blob))

    for form in controls["forms"]:
        buttons = form.get("buttons", [])
        blob = " ".join([form.get("action", "")]
                        + list(form["fields"].keys())
                        + ["%s %s %s" % (b.get("name", ""), b.get("value", ""),
                                         b.get("text", ""))
                           for b in buttons]).lower()
        if _has_factory_words(blob):
            continue  # never touch a factory-reset form
        for btn in buttons:
            bblob = "%s %s %s %s" % (btn.get("name", ""), btn.get("value", ""),
                                     btn.get("text", ""),
                                     btn.get("onclick", ""))
            if _has_factory_words(bblob):
                continue
            if _has_reboot_words(bblob) or reset_ok(bblob.lower()):
                candidates.append((3, {"kind": "form", "form": form,
                                       "button": btn}))
        if _has_reboot_words(blob) or reset_ok(blob):
            candidates.append((2, {"kind": "form", "form": form,
                                   "button": buttons[0] if buttons else None}))
    for link in controls["links"]:
        blob = "%s %s %s" % (link.get("href", ""), link.get("text", ""),
                             link.get("onclick", ""))
        if _has_factory_words(blob):
            continue
        if _has_reboot_words(blob) or reset_ok(blob.lower()):
            target = link.get("href") or _onclick_url(link.get("onclick", ""))
            if target and not target.startswith("#"):
                candidates.append((1, {"kind": "get",
                                       "url": urllib.parse.urljoin(url, target)}))
    for btn in controls["buttons"]:
        blob = "%s %s %s %s" % (btn.get("name", ""), btn.get("value", ""),
                                btn.get("text", ""), btn.get("onclick", ""))
        if _has_factory_words(blob):
            continue
        if _has_reboot_words(blob) or reset_ok(blob.lower()):
            target = _onclick_url(btn.get("onclick", ""))
            if target:
                candidates.append((1, {"kind": "get",
                                       "url": urllib.parse.urljoin(url, target)}))
    if not candidates:
        return None
    candidates.sort(key=lambda c: -c[0])
    return candidates[0][1]


def _fresh_login_works(gateway, username, password, family=None,
                       timeout=RESTART_REQUEST_TIMEOUT, budget=30.0):
    """After a restart, prove a fresh admin login works."""
    try:
        s = RouterSession(gateway, username, password,
                          request_timeout=timeout)
        s.family = family
        s.deadline = time.monotonic() + budget
        ok, _msg = s.login()
        return bool(ok)
    except Exception:
        return False


def _verify_restart(gateway, submitted_at, progress=None,
                    reachable_fn=None, login_check_fn=None,
                    poll_interval=RESTART_POLL_INTERVAL,
                    down_wait=RESTART_DOWN_WAIT,
                    return_window=RESTART_RETURN_WINDOW,
                    down_min_s=RESTART_DOWN_MIN_S,
                    sleep_fn=time.sleep, clock=time.monotonic):
    """Judge a restart ONLY by down-and-return: unreachable for at
    least down_min_s, then answering again, then a fresh login.

    Returns a timings dict; "verified" True only on full success.
    """
    reachable_fn = reachable_fn or (
        lambda: gateway_reachable(gateway, timeout=1.0))
    out = {"went_down": False, "verified": False, "login_ok": None,
           "down_after_s": None, "back_after_s": None,
           "down_duration_s": None}
    first_down = None
    consecutive_down = 0
    deadline = submitted_at + return_window
    while clock() < deadline:
        elapsed = clock() - submitted_at
        if reachable_fn():
            if first_down is not None:
                duration = clock() - first_down
                if duration >= down_min_s or consecutive_down >= 3:
                    out["went_down"] = True
                    out["down_duration_s"] = round(duration, 1)
                    out["back_after_s"] = round(elapsed, 1)
                    if progress:
                        progress("waiting_return",
                                 "Router is back — checking a fresh "
                                 "login works…", elapsed)
                    if login_check_fn is not None:
                        out["login_ok"] = bool(login_check_fn())
                    out["verified"] = out["login_ok"] is not False
                    return out
                # A brief blip, not a reboot: keep watching.
                first_down = None
                consecutive_down = 0
            if first_down is None and elapsed > down_wait:
                return out  # never went down
        else:
            if first_down is None:
                first_down = clock()
                out["down_after_s"] = round(elapsed, 1)
            consecutive_down += 1
            out["went_down"] = True
        if progress:
            stage = "waiting_return" if first_down is not None else "waiting_down"
            msg = ("Restart sent — waiting for router to come back "
                   "(%ds)" % int(elapsed)) if first_down is not None else (
                   "Restart sent — waiting for the router to go "
                   "offline (%ds)" % int(elapsed))
            progress(stage, msg, elapsed)
        sleep_fn(poll_interval)
    if first_down is not None:
        out["down_duration_s"] = round(clock() - first_down, 1)
    return out


RESTART_PROGRESS = {"active": False, "stage": "", "message": "",
                    "elapsed_s": 0, "updated_at": 0.0}
_RESTART_PROGRESS_LOCK = threading.Lock()


def _set_restart_progress(stage, message, elapsed=0, active=True):
    with _RESTART_PROGRESS_LOCK:
        RESTART_PROGRESS.update({
            "active": bool(active), "stage": stage, "message": message,
            "elapsed_s": round(float(elapsed), 1),
            "updated_at": time.time()})


def _restart_progress_snapshot():
    with _RESTART_PROGRESS_LOCK:
        return dict(RESTART_PROGRESS)


def _physical_restart_result(reason, message, searched=None,
                             timed_out_pages=None, extra=None):
    result = {"ok": False, "supported": True, "reason": reason,
              "physical_restart": {
                  "countdown_s": PHYSICAL_COUNTDOWN_S,
                  "return_window_s": int(RESTART_RETURN_WINDOW),
                  "searched_pages": searched or [],
                  "timed_out_pages": timed_out_pages or []},
              "message": message}
    if extra:
        result.update(extra)
    return result


def restart_router(session, session_factory=None, progress=None,
                   search_budget=RESTART_SEARCH_BUDGET,
                   retry_at=RESTART_RETRY_AT,
                   request_timeout=RESTART_REQUEST_TIMEOUT,
                   poll_interval=RESTART_POLL_INTERVAL,
                   down_wait=RESTART_DOWN_WAIT,
                   return_window=RESTART_RETURN_WINDOW,
                   down_min_s=RESTART_DOWN_MIN_S,
                   reachable_fn=None, login_check_fn=None,
                   sleep_fn=time.sleep, clock=time.monotonic):
    """Restart via the router's own reboot control, verified by
    down-and-return. Slow pages never abort the search (a timeout
    moves to the next candidate); halfway through the budget the
    search retries once on a fresh session. If no admin restart can
    be reached, returns a guided physical-restart outcome instead of
    an error — the restart still happens, with the same verification.
    """
    gateway = session.gateway
    username = getattr(session, "username", "")
    password = getattr(session, "password", "")
    if login_check_fn is None:
        login_check_fn = lambda: _fresh_login_works(
            gateway, username, password, getattr(session, "family", None),
            timeout=request_timeout)
    pages = _restart_candidate_pages(getattr(session, "family", None))
    start = clock()
    deadline = start + search_budget
    searched, timed_out_pages = [], []
    submitted_no_down = False
    retried = False
    if progress:
        progress("searching", "Looking for the restart control…", 0)
    for page in pages:
        now = clock()
        if now >= deadline:
            break
        if (not retried and session_factory is not None
                and now - start >= retry_at):
            retried = True
            try:
                session = session_factory()
                if progress:
                    progress("searching",
                             "Still looking — reconnected with a fresh "
                             "session…", now - start)
            except RouterTimeoutError:
                break
            except RouterError:
                break
        searched.append(page)
        session.request_timeout = request_timeout
        session.deadline = deadline
        if progress:
            progress("searching",
                     "Looking for the restart control… (%s)" % page,
                     clock() - start)
        try:
            status, url, text = session.get(page, timeout=request_timeout)
        except RouterTimeoutError:
            timed_out_pages.append(page)
            continue  # a slow page never kills the search
        except (urllib.error.URLError, OSError) as exc:
            if _is_timeout_exc(exc):
                timed_out_pages.append(page)
            continue
        if status != 200:
            continue
        control = find_reboot_control(text, url, page)
        if not control:
            continue
        if progress:
            progress("found", "Restart control found — sending restart…",
                     clock() - start)
        if DRY_RUN:
            return {"ok": True, "supported": True, "dry_run": True,
                    "message": "Dry run: would restart the router via %s."
                               % page}
        submitted_at = clock()
        submit_rejected = False
        try:
            if control["kind"] == "get":
                s_status, _u, _t = session.get(control["url"],
                                               timeout=request_timeout)
            else:
                form = control["form"]
                action = urllib.parse.urljoin(url, form["action"] or page)
                s_status, _u, _t = session.post(
                    action,
                    form_submit_data(form, button=control.get("button")),
                    timeout=request_timeout)
            if s_status is not None and s_status >= 400:
                submit_rejected = True
        except (RouterTimeoutError, urllib.error.URLError, OSError):
            pass  # hang/disconnect mid-submit = likely going down;
            # down-and-return verification below decides
        if submit_rejected:
            continue  # control refused; try the next candidate
        verify = _verify_restart(
            gateway, submitted_at, progress=progress,
            reachable_fn=reachable_fn, login_check_fn=login_check_fn,
            poll_interval=poll_interval, down_wait=down_wait,
            return_window=return_window, down_min_s=down_min_s,
            sleep_fn=sleep_fn, clock=clock)
        if verify["verified"]:
            return {"ok": True, "supported": True,
                    "restart": verify, "page": page,
                    "message": "Router restarted and is back online "
                               "(offline after %ss, back after %ss, "
                               "fresh login verified)."
                               % (verify["down_after_s"],
                                  verify["back_after_s"])}
        if verify["went_down"]:
            return {"ok": False, "supported": True,
                    "reason": "return_timeout", "restart": verify,
                    "page": page,
                    "message": "The router restarted (it went offline "
                               "after %ss) but has not answered again "
                               "within %d seconds. Give it another "
                               "minute and check its lights — if the "
                               "internet light stays off, unplug it "
                               "for 30 seconds and plug it back in."
                               % (verify["down_after_s"],
                                  int(return_window))}
        submitted_no_down = True  # submitted, router stayed up: keep looking
    # No admin restart could be completed → guided physical restart.
    if submitted_no_down:
        why = ("The agent found a restart control and sent it, but the "
               "router never went offline, so the restart did not take "
               "effect.")
    elif timed_out_pages:
        why = ("Your router's admin pages answered too slowly to reach "
               "its restart control (%d of %d pages timed out)."
               % (len(timed_out_pages), len(searched)))
    else:
        why = ("No restart control was found on this router's admin "
               "pages.")
    return _physical_restart_result(
        "physical_restart",
        why + " No problem — a physical restart does the same job: "
        "unplug the router's power cable, wait 30 seconds, plug it "
        "back in. Use the guided countdown below; the agent watches "
        "for the router to return and re-tests your speed "
        "automatically.",
        searched=searched, timed_out_pages=timed_out_pages)


def security_report(session, scan, config, session_note=None):
    """Per-check security report that ALWAYS completes.

    Each router-reading check gets its own small time budget inside a
    total budget; a check the router answers too slowly for resolves
    to "couldn't read" instead of failing the whole report. Checks
    that need no router page (encryption from the OS scan, admin
    password) always resolve.
    """
    report = {"checks": [], "partial": False}
    total_deadline = time.monotonic() + SECURITY_TOTAL_BUDGET

    def add(name, status, detail, fix_id=None, source=None):
        entry = {"name": name, "status": status,
                 "detail": detail, "fix_id": fix_id}
        if source:
            entry["source"] = source
        report["checks"].append(entry)

    def unread(name, what):
        report["partial"] = True
        add(name, "unknown",
            "Couldn't read %s — the router answered too slowly. "
            "The rest of this report is unaffected; re-run the check "
            "when the router is less busy." % what)

    def arm_check_budget():
        if session is not None:
            session.deadline = min(
                total_deadline, time.monotonic() + SECURITY_CHECK_BUDGET)

    # WPS state (router page, own budget)
    wps = None
    wps_timed_out = False
    if session:
        arm_check_budget()
        try:
            wps = read_wps(session)
        except RouterTimeoutError:
            wps_timed_out = True
        except (urllib.error.URLError, OSError):
            wps = None
    if wps == "on":
        add("WPS", "warn", "WPS is ON. WPS PIN mode has known weaknesses; "
            "turning it off is safer and does not affect normal Wi-Fi use.",
            "disable_wps", source="router page")
    elif wps == "off":
        add("WPS", "ok", "WPS is off. Good.", source="router page")
    elif wps_timed_out:
        unread("WPS", "the WPS setting")
    elif session_note:
        report["partial"] = True
        add("WPS", "unknown",
            "Couldn't read the WPS setting — %s" % session_note)
    else:
        add("WPS", "unknown", "Could not read the WPS setting on this router.")

    # Encryption: from the OS scan (no router page needed). Prefer the
    # connected network's auth; fall back to the scan's per-BSSID
    # authentication/encryption for the same SSID, labelled by source.
    current = (scan or {}).get("current", {}) or {}
    auth_raw = current.get("auth") or ""
    enc_source = "your PC's Wi-Fi scan (connected network)"
    if not auth_raw:
        ssid = current.get("ssid")
        for net in (scan or {}).get("networks", []) or []:
            if ssid and net.get("ssid") == ssid and (net.get("auth") or net.get("encryption")):
                auth_raw = " ".join(x for x in (net.get("auth"), net.get("encryption")) if x)
                enc_source = "your PC's Wi-Fi scan (network list)"
                break
    auth = auth_raw.upper()
    if auth:
        weak = (any(w in auth for w in ("WEP", "TKIP"))
                or ("WPA" in auth and "WPA2" not in auth and "WPA3" not in auth))
        if weak:
            add("Wi-Fi encryption", "bad",
                "Your network uses %s, which is outdated and crackable. "
                "Switch the router to WPA2 or WPA3 in its wireless "
                "security settings." % auth_raw, source=enc_source)
        elif "WPA3" in auth:
            add("Wi-Fi encryption", "ok", "WPA3 — the strongest current option.",
                source=enc_source)
        elif "WPA2" in auth:
            add("Wi-Fi encryption", "ok", "WPA2 — fine for home use.",
                source=enc_source)
        else:
            add("Wi-Fi encryption", "unknown", "Reported as %s." % auth_raw,
                source=enc_source)
    else:
        add("Wi-Fi encryption", "unknown", "Run a scan to check encryption.")

    # Admin password still factory default? (checks only the password the
    # user themselves typed — never guesses.)
    pw = (config or {}).get("router_password", "")
    if pw and pw.lower() in KNOWN_DEFAULT_PASSWORDS:
        add("Router admin password", "bad",
            "The admin password you entered is a factory default. Anyone "
            "on your network could open the router settings. Change it "
            "in the router's administration page.")
    elif config and config.get("password_changed_confirmed"):
        add("Router admin password", "ok", "You confirmed the admin password was changed.")
    else:
        add("Router admin password", "unknown",
            "If you never changed the router admin password, change it — "
            "defaults are printed in every manual.")

    # Remote management + firmware: status pages, own budget, partial OK.
    remote = "unknown"
    firmware = None
    status_timed_out = False
    if session:
        arm_check_budget()
        for page in _pages_for(STATUS_PAGES, session.family or "unknown"):
            try:
                _check_deadline(session)
                status, _u, text = session.get(page)
            except RouterTimeoutError:
                status_timed_out = True
                break
            except (urllib.error.URLError, OSError) as exc:
                if _is_timeout_exc(exc):
                    status_timed_out = True
                    break
                continue
            if status != 200:
                continue
            low = text.lower()
            m = re.search(r"(firmware|software version|version)[^<]{0,40}?([0-9][0-9A-Za-z.\-_]{2,})", low)
            if m and not firmware:
                firmware = m.group(2)
            if "remote management" in low or "remote access" in low:
                remote = "mentioned"
            if firmware and remote == "mentioned":
                break
    if remote == "mentioned":
        add("Remote management", "warn",
            "The router pages mention remote management. Make sure it is "
            "OFF unless you truly need it — it exposes the admin page "
            "beyond your home network.", source="router page")
    elif status_timed_out:
        unread("Remote management", "the remote-management setting")
    elif session_note:
        report["partial"] = True
        add("Remote management", "unknown",
            "Couldn't read the remote-management setting — %s If your "
            "router has it, keep it off." % session_note)
    else:
        add("Remote management", "unknown",
            "Could not confirm the remote-management setting from inside "
            "the network. If your router has it, keep it off.")
    if firmware:
        add("Firmware", "ok",
            "Router reports version %s. Check the maker's site "
            "occasionally for updates." % firmware, source="router page")
    elif status_timed_out:
        unread("Firmware", "the firmware version")
    else:
        add("Firmware", "unknown",
            "Firmware version not readable here. Routers rarely "
            "auto-update — check the maker's support page a few times "
            "a year.")
    report["firmware"] = firmware
    if session is not None:
        session.deadline = None
    return report


# ----------------------------------------------------------------------
# Fixes: registry, plan, execution, undo
# ----------------------------------------------------------------------

def _check_deadline(session):
    """Raise RouterTimeoutError if the session's time budget is spent."""
    deadline = getattr(session, "deadline", None)
    if deadline is not None and deadline - time.monotonic() <= 0:
        raise RouterTimeoutError(
            "Router didn't answer in time (time budget used up).")


def get_session(config, budget=ROUTER_OP_BUDGET, retry_on_timeout=True,
                detect_budget=FAMILY_DETECT_BUDGET,
                login_budget=LOGIN_BUDGET,
                request_timeout=ROUTER_REQUEST_TIMEOUT,
                family_hint=None):
    """Logged-in router session — shared login resilience for every fix.

    Detection and login each get their OWN budget: previously one
    shared 25 s pool let slow detection pages starve the login (and
    detection raised on its first slow page), so fixes on slow ISP
    ONTs died before they started. A state-cached family skips
    detection entirely; a family found on attempt 1 is carried into
    the retry. Timeouts raise RouterTimeoutError; login failures
    raise RouterError with a plain message. On success the session
    gets a fresh op budget (`budget`) for the fix that follows.
    """
    gateway = detect_gateway()
    if not gateway:
        raise RouterError("No local gateway detected. Connect to your Wi-Fi first.")
    if not gateway_reachable(gateway):
        raise RouterError("Router at %s is not answering. Is it powered on?" % gateway)
    if family_hint is None:
        family_hint = _cached_family()
    attempts = 2 if retry_on_timeout else 1
    for attempt in range(attempts):
        session = RouterSession(gateway, config.get("router_username", ""),
                                config.get("router_password", ""),
                                request_timeout=request_timeout)
        try:
            if family_hint:
                session.family = family_hint
            else:
                session.deadline = time.monotonic() + detect_budget
                found = session.detect_family(budget=detect_budget)
                if found and found != "unknown":
                    family_hint = found
            session.deadline = time.monotonic() + login_budget
            ok, msg = session.login()
        except RouterTimeoutError:
            if attempt + 1 < attempts:
                continue  # one fresh-session retry, family carried over
            raise
        if not ok:
            raise RouterError(msg)
        # Fresh budget for the operation that follows login.
        session.deadline = time.monotonic() + (budget or ROUTER_OP_BUDGET)
        return session
    raise RouterTimeoutError("Router didn't answer in time during login.")


def _push_undo(entry):
    state = load_state()
    state.setdefault("undo_stack", []).append(entry)
    save_state(state)


# ----------------------------------------------------------------------
# Credential gating (v1.2.6): fixes that need the router login must
# say so immediately when no login is saved — never run into router
# timeouts first. The plan locks them; run_fix pre-checks them.
# ----------------------------------------------------------------------

CREDENTIALS_MISSING_MESSAGE = (
    "Router login not saved yet. Open the agent dashboard "
    "(127.0.0.1:8765) → Router login → enter your router admin "
    "username/password → Save on this PC. Then run this fix again.")

CREDENTIALS_LOCK_REASON = (
    "Router login not saved yet — save it in the agent dashboard "
    "(Router login → Save on this PC) to unlock this fix.")


def _credentials_saved(config):
    """True when a router admin password is saved on this PC."""
    return bool((config or {}).get("router_password"))


def _credentials_missing_result(fix_id=None):
    """Structured outcome for a login-dependent fix with no login."""
    result = {"ok": False, "supported": True,
              "reason": "credentials_missing",
              "message": CREDENTIALS_MISSING_MESSAGE}
    if fix_id == "dns_fastest":
        result["fallback_fix"] = "dns_pc"
        result["message"] += (
            " Or use the PC DNS fix instead — it sets the fastest "
            "resolver on this PC and needs no router login.")
    return result


def _login_gate(config, fix_id=None):
    """None when the login is saved, else the credentials_missing
    outcome. Checked before ANY router contact."""
    if _credentials_saved(config):
        return None
    return _credentials_missing_result(fix_id)


def _ensure_family_detected(config):
    """Detect + persist the router family when a login is saved.

    Runs on /plan and /scan so the status stops showing "unknown"
    once credentials exist. Detection reads login pages only (no
    login attempt); failures are silent — the cached family (or
    None) is returned either way."""
    cached = _cached_family()
    if cached:
        return cached
    if not _credentials_saved(config):
        return None
    gateway = detect_gateway()
    if not gateway or not gateway_reachable(gateway):
        return None
    try:
        session = RouterSession(gateway,
                                config.get("router_username", ""),
                                config.get("router_password", ""))
        session.deadline = time.monotonic() + FAMILY_DETECT_BUDGET
        session.detect_family()  # persists to state on success
    except RouterError:
        pass
    return _cached_family()


def fix_channel_24(config, params):
    gate = _login_gate(config, "channel_24")
    if gate:
        return gate
    scan = run_wifi_scan()
    if not scan["ok"]:
        return {"ok": False, "supported": False, "message": scan["message"]}
    rec = recommend_channel_24(scan["networks"])
    session = get_session(config)
    current = read_channel(session, "2.4")
    if current is not None and int(current) == rec["channel"]:
        return {"ok": True, "supported": True, "before": str(current),
                "after": str(current),
                "message": "2.4 GHz is already on the quietest channel (%s)."
                           % rec["channel"]}
    result = set_channel(session, "2.4", rec["channel"])
    if result.get("ok") and not DRY_RUN:
        _push_undo({"fix_id": "channel_24", "kind": "channel", "band": "2.4",
                    "before": result.get("before"), "after": result.get("after"),
                    "ts": datetime.now(timezone.utc).isoformat()})
    result["recommendation"] = rec
    return result


def fix_channel_5(config, params):
    gate = _login_gate(config, "channel_5")
    if gate:
        return gate
    scan = run_wifi_scan()
    if not scan["ok"]:
        return {"ok": False, "supported": False, "message": scan["message"]}
    rec = recommend_channel_5(scan["networks"])
    session = get_session(config)
    current = read_channel(session, "5")
    if current is not None and int(current) == rec["channel"]:
        return {"ok": True, "supported": True, "before": str(current),
                "after": str(current),
                "message": "5 GHz is already on the quietest channel (%s)."
                           % rec["channel"]}
    result = set_channel(session, "5", rec["channel"])
    if result.get("ok") and not DRY_RUN:
        _push_undo({"fix_id": "channel_5", "kind": "channel", "band": "5",
                    "before": result.get("before"), "after": result.get("after"),
                    "ts": datetime.now(timezone.utc).isoformat()})
    result["recommendation"] = rec
    return result


def fix_enable_5ghz(config, params):
    gate = _login_gate(config, "enable_5ghz")
    if gate:
        return gate
    session = get_session(config)
    result = enable_5ghz(session)
    if result.get("ok") and result.get("before") == "off" and not DRY_RUN:
        _push_undo({"fix_id": "enable_5ghz", "kind": "wps_like_5ghz",
                    "before": "off", "after": "on",
                    "ts": datetime.now(timezone.utc).isoformat()})
    return result


def fix_dns_fastest(config, params):
    gate = _login_gate(config, "dns_fastest")
    if gate:
        return gate
    chosen, dns = _choose_dns(params)
    secondary = chosen["secondary"]
    try:
        session = get_session(config, budget=DNS_FIX_BUDGET,
                              retry_on_timeout=True)
        result = set_dns(session, chosen["primary"], secondary)
    except RouterTimeoutError:
        # Expected router behavior (slow ONT), not an unexpected error:
        # treat router DNS as unavailable, remember it, offer PC DNS.
        _persist_dns_support(False, "timeout")
        return {"ok": False, "supported": False, "reason": "timeout",
                "fallback_fix": "dns_pc", "dns": dns, "chosen": chosen,
                "message": "Your router didn't answer in time, so the "
                           "agent is treating router DNS as unavailable "
                           "on this router. Use the PC DNS fix instead — "
                           "it sets the fastest resolver on this PC."}
    except RouterError as exc:
        _persist_dns_support(None, "login_failed")
        return {"ok": False, "supported": False, "reason": "login_failed",
                "fallback_fix": "dns_pc", "dns": dns, "chosen": chosen,
                "message": "The agent could not log in to the router to "
                           "change DNS (%s). Check the saved router "
                           "password, or use the PC DNS fix instead — "
                           "it needs no router login." % exc}
    if result.get("ok") and not DRY_RUN:
        _push_undo({"fix_id": "dns_fastest", "kind": "dns",
                    "before": result.get("before"), "after": result.get("after"),
                    "ts": datetime.now(timezone.utc).isoformat()})
    # Remember whether this router exposes DNS at all, so future plans
    # can offer the PC-side fix instead of retrying a locked setting.
    if result.get("supported") is False:
        _persist_dns_support(False, result.get("reason") or "no_form",
                             getattr(session, "family", None))
        result["fallback_fix"] = "dns_pc"
        result["message"] = (result.get("message", "") +
                             " Use the PC DNS fix instead — it sets the "
                             "fastest resolver on this PC.")
    elif result.get("supported"):
        # Form exists (even if this attempt's verify failed): router DNS
        # is supported; keep the reason for the plan/dashboard wording.
        _persist_dns_support(True, result.get("reason") or "form_found",
                             getattr(session, "family", None))
        if not result.get("ok"):
            result["fallback_fix"] = "dns_pc"
    result["dns"] = dns
    result["chosen"] = chosen
    return result


def fix_dns_pc(config, params):
    """Set the fastest DNS on this PC (fallback when the router locks DNS).
    Uses the site race winner when supplied, else agent measurement,
    else Cloudflare fallback."""
    chosen, dns = _choose_dns(params)
    result = set_pc_dns(chosen["primary"], chosen["secondary"])
    if (result.get("ok") and not DRY_RUN
            and result.get("before") != result.get("after")):
        _push_undo({"fix_id": "dns_pc", "kind": "dns_pc",
                    "before": result.get("before"), "after": result.get("after"),
                    "ts": datetime.now(timezone.utc).isoformat()})
    result["dns"] = dns
    result["chosen"] = chosen
    if result.get("ok"):
        result["message"] = (
            "DNS set on this PC (%s %s, backup %s — %s) and verified. "
            "Pages start loading sooner; raw download speed is unchanged."
            % (chosen["name"], chosen["primary"], chosen["secondary"],
               {"site_race": "fastest in your DNS race",
                "agent_measure": "fastest measured by the agent",
                "fallback": "Cloudflare fallback, no resolver answered"}
               .get(chosen.get("source"), "measured fastest")))
    return result


def fix_disable_wps(config, params):
    gate = _login_gate(config, "disable_wps")
    if gate:
        return gate
    session = get_session(config)
    result = set_wps(session, False)
    if result.get("ok") and not DRY_RUN:
        _push_undo({"fix_id": "disable_wps", "kind": "wps",
                    "before": result.get("before"), "after": result.get("after"),
                    "ts": datetime.now(timezone.utc).isoformat()})
    return result


def fix_restart_router(config, params):
    """Restart with patient budgets + live progress. Even when the
    admin pages are unreachable (timeout or login failure), the
    outcome is a guided physical restart — never a bare error."""
    gate = _login_gate(config, "restart_router")
    if gate:
        _set_restart_progress("done", CREDENTIALS_MISSING_MESSAGE, 0,
                              active=False)
        return gate
    started = time.monotonic()

    def progress(stage, message, elapsed=0):
        _set_restart_progress(stage, message,
                              elapsed or (time.monotonic() - started))

    _set_restart_progress("searching", "Connecting to your router…", 0)
    try:
        session = get_session(
            config, budget=RESTART_SEARCH_BUDGET,
            detect_budget=FAMILY_DETECT_BUDGET, login_budget=LOGIN_BUDGET,
            request_timeout=RESTART_REQUEST_TIMEOUT)
    except RouterTimeoutError:
        _set_restart_progress("physical",
                              "Router pages too slow — guided physical "
                              "restart ready.", time.monotonic() - started,
                              active=False)
        return _physical_restart_result(
            "physical_restart",
            "Your router's admin pages didn't answer in time even "
            "after a retry, so the agent couldn't send a restart "
            "command. A physical restart does the same job: unplug "
            "the router's power cable, wait 30 seconds, plug it back "
            "in. Use the guided countdown below; the agent watches "
            "for the router to return and re-tests your speed "
            "automatically.")
    except RouterError as exc:
        _set_restart_progress("physical",
                              "Admin login unavailable — guided physical "
                              "restart ready.", time.monotonic() - started,
                              active=False)
        return _physical_restart_result(
            "physical_restart",
            "The agent couldn't log in to the router (%s), so it "
            "can't send a restart command. A physical restart needs "
            "no login: unplug the router's power cable, wait 30 "
            "seconds, plug it back in. Use the guided countdown "
            "below; the agent watches for the router to return and "
            "re-tests your speed automatically." % exc)

    def fresh_session():
        return get_session(
            config, budget=RESTART_SEARCH_BUDGET,
            detect_budget=FAMILY_DETECT_BUDGET, login_budget=LOGIN_BUDGET,
            request_timeout=RESTART_REQUEST_TIMEOUT,
            family_hint=getattr(session, "family", None))

    try:
        return restart_router(session, session_factory=fresh_session,
                              progress=progress)
    finally:
        _set_restart_progress("done", "Restart attempt finished.",
                              time.monotonic() - started, active=False)


def fix_bufferbloat_qos(config, params):
    """Tame bufferbloat: SQM caps at ~90% of measured speed.

    OpenWrt LuCI SQM is set directly (verified); other families get
    guidance with the exact values to enter — never blind-submit.
    """
    gate = _login_gate(config, "bufferbloat_qos")
    if gate:
        return gate
    state = load_state()
    last = state.get("last_speed") or {}
    down_mbps = (last.get("download") or {}).get("mbps")
    up_mbps = (last.get("upload") or {}).get("mbps")
    if not down_mbps or not up_mbps:
        last = run_speed_test()
        down_mbps = (last.get("download") or {}).get("mbps")
        up_mbps = (last.get("upload") or {}).get("mbps")
    if not down_mbps or not up_mbps:
        return {"ok": False, "supported": True,
                "message": "Could not measure speed to compute SQM caps."}
    cap_down = int(down_mbps * 0.9 * 1000)
    cap_up = int(up_mbps * 0.9 * 1000)
    session = get_session(config)
    family = session.family or "unknown"
    if family == "openwrt":
        result = set_sqm(session, cap_down, cap_up)
        if result.get("ok") and not DRY_RUN:
            _push_undo({"fix_id": "bufferbloat_qos", "kind": "sqm",
                        "before": result.get("before"),
                        "after": result.get("after"),
                        "ts": datetime.now(timezone.utc).isoformat()})
        result["caps_kbps"] = {"download": cap_down, "upload": cap_up}
        result["bufferbloat"] = last.get("bufferbloat")
        return result
    return {"ok": False, "supported": False, "guidance_only": True,
            "caps_kbps": {"download": cap_down, "upload": cap_up},
            "bufferbloat": last.get("bufferbloat"),
            "message": "Your router family (%s) doesn't expose SQM the "
                       "agent can set safely, so here are the exact "
                       "values to enter yourself: %s"
                       % (family, sqm_guidance(family, cap_down, cap_up))}


def fix_stability_check(config, params):
    """Read-only: three quick speed runs → consistency verdict."""
    runs = []
    for _ in range(3):
        res = run_speed_test(quick=True)
        if (res.get("download") or {}).get("mbps"):
            runs.append(res["download"]["mbps"])
    state = load_state()
    hist = history_consistency(state.get("speed_history", []))
    return {"ok": bool(runs), "supported": True, "runs_mbps": runs,
            "history_consistency": hist,
            "message": hist.get("message", "Stability check complete.")}


def fix_security_report(config, params):
    scan = run_wifi_scan()
    session = None
    session_note = None
    if not _credentials_saved(config):
        # Partial report from scan-only checks; zero router contact.
        session_note = ("router login not saved yet, so router-page "
                        "checks (WPS, remote management, firmware) "
                        "were skipped. " + CREDENTIALS_MISSING_MESSAGE)
        report = security_report(None, scan, config,
                                 session_note=session_note)
        report["partial"] = True
        return {"ok": True, "supported": True,
                "reason": "credentials_missing", "report": report,
                "message": "Security report ready — partial: "
                           + CREDENTIALS_MISSING_MESSAGE
                           + " The checks that need no router login "
                             "(Wi-Fi encryption) are shown below."}
    try:
        session = get_session(config, budget=ROUTER_OP_BUDGET,
                              retry_on_timeout=True)
    except RouterTimeoutError:
        session_note = ("the router didn't answer in time to log in, "
                        "so router-page checks were skipped.")
    except RouterError as exc:
        session_note = "router login was not available (%s)." % exc
    report = security_report(session, scan, config,
                             session_note=session_note)
    message = "Security report ready."
    if report.get("partial"):
        message = ("Security report ready — partial: some checks "
                   "couldn't be read because the router answered too "
                   "slowly. Everything readable is shown.")
    return {"ok": True, "supported": True, "report": report,
            "message": message}


FIXES = {
    "channel_24": {
        "title": "Move 2.4 GHz to the quietest channel",
        "description": "Scans nearby networks, picks the least crowded of "
                       "channels 1/6/11, sets it on your router, and verifies.",
        "run": fix_channel_24, "changes_router": True,
        "requires_login": True},
    "channel_5": {
        "title": "Move 5 GHz to the quietest channel",
        "description": "Same idea for the faster 5 GHz band.",
        "run": fix_channel_5, "changes_router": True,
        "requires_login": True},
    "enable_5ghz": {
        "title": "Turn on the 5 GHz band",
        "description": "5 GHz is much faster at close range. Enables it if "
                       "your router has it switched off.",
        "run": fix_enable_5ghz, "changes_router": True,
        "requires_login": True},
    "dns_fastest": {
        "title": "Use the fastest DNS resolver",
        "description": "Times Cloudflare, Google and Quad9 from your "
                       "connection and sets the fastest as your router DNS. "
                       "Pages start loading sooner.",
        "run": fix_dns_fastest, "changes_router": True,
        "requires_login": True},
    "dns_pc": {
        "title": "Set fastest DNS on this PC (router locks DNS)",
        "description": "Your router does not allow DNS changes, so this "
                       "sets the fastest measured resolver on this PC's "
                       "network adapter instead. Pages start loading "
                       "sooner; it does not change raw download speed. "
                       "Needs the agent run as administrator.",
        "run": fix_dns_pc, "changes_router": False, "changes_pc": True,
        "requires_login": False, "verify_speed": True},
    "disable_wps": {
        "title": "Turn off WPS (safer)",
        "description": "WPS PIN mode has known weaknesses. Turning it off "
                       "does not affect normal Wi-Fi use.",
        "run": fix_disable_wps, "changes_router": True,
        "requires_login": True},
    "restart_router": {
        "title": "Restart the router",
        "description": "A clean restart clears stuck states. Takes about "
                       "1–2 minutes; Wi-Fi drops briefly. The agent "
                       "finds the router's own restart control, verifies "
                       "the router went offline and came back, and "
                       "re-tests speed. If the admin pages are too slow "
                       "to reach, it switches to a guided physical "
                       "restart (unplug countdown + automatic re-test).",
        "run": fix_restart_router, "changes_router": True,
        "requires_login": True},
    "security_report": {
        "title": "Security check (read-only)",
        "description": "Checks WPS, encryption strength, admin password "
                       "and firmware. Changes nothing.",
        "run": fix_security_report, "changes_router": False,
        "requires_login": True, "partial_without_login": True},
    "bufferbloat_qos": {
        "title": "Fix bufferbloat (SQM / QoS caps)",
        "description": "If ping explodes while downloading, calls and "
                       "games lag. SQM caps bandwidth at ~90% of your "
                       "measured speed so the queue stays short. Set "
                       "directly on OpenWrt; other routers get the exact "
                       "values to enter.",
        "run": fix_bufferbloat_qos, "changes_router": True,
        "requires_login": True},
    "stability_check": {
        "title": "Line stability check (read-only)",
        "description": "Runs three quick speed tests and reports whether "
                       "your line speed is steady or swinging. Changes "
                       "nothing.",
        "run": fix_stability_check, "changes_router": False,
        "requires_login": False},
}


def run_fix(fix_id, config, params=None, verify_speed=True):
    params = params or {}
    fix = FIXES.get(fix_id)
    if not fix:
        return {"ok": False, "message": "Unknown fix id: %s" % fix_id}
    started = time.monotonic()
    # Credential pre-check (v1.2.6): a login-dependent fix with no
    # saved login returns immediately — no speed test, no router
    # contact, no timeouts. security_report is exempt: it runs its
    # scan-only checks and labels itself partial.
    if (fix.get("requires_login") and not _credentials_saved(config)
            and not fix.get("partial_without_login")):
        result = _credentials_missing_result(fix_id)
        _set_restart_progress("done", CREDENTIALS_MISSING_MESSAGE,
                              time.monotonic() - started, active=False)
        log_action(fix_id, False, message=result["message"])
        return {"fix_id": fix_id, "title": fix["title"],
                "result": result, "speed_before": None,
                "speed_after": None, "delta": None, "dry_run": DRY_RUN}
    do_speed = (verify_speed and fix.get("verify_speed", fix["changes_router"])
                and not DRY_RUN)
    before_speed = None
    if do_speed:
        before_speed = run_speed_test(quick=True)
    try:
        result = fix["run"](config, params)
    except RouterTimeoutError:
        # Expected on slow routers — plain outcome, never a bare error.
        result = {"ok": False, "supported": False, "reason": "timeout",
                  "message": "Your router didn't answer in time, so "
                             "this fix was not applied. Nothing was "
                             "changed. Try again when the router is "
                             "less busy, or restart it first."}
        if fix_id == "dns_fastest":
            _persist_dns_support(False, "timeout")
            result["fallback_fix"] = "dns_pc"
            result["message"] = ("Your router didn't answer in time, so "
                                 "the agent is treating router DNS as "
                                 "unavailable on this router. Use the PC "
                                 "DNS fix instead — it sets the fastest "
                                 "resolver on this PC.")
    except RouterError as exc:
        result = {"ok": False, "supported": False, "message": str(exc)}
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        if _is_timeout_exc(exc):
            result = {"ok": False, "supported": False, "reason": "timeout",
                      "message": "Your router didn't answer in time, so "
                                 "this fix was not applied. Nothing was "
                                 "changed."}
        else:
            result = {"ok": False, "supported": False,
                      "message": "Could not reach the router (%s). "
                                 "Nothing was changed." % exc}
    except Exception as exc:  # fail safe, never crash the agent
        result = {"ok": False, "supported": False,
                  "message": "Unexpected error: %s" % exc}
        log_action(fix_id + ":exception", False,
                   message="Unexpected exception detail: %r" % (exc,))
    finally:
        # Progress hygiene: /fix-progress must reach a terminal state
        # (active=False) after EVERY fix run — never stuck "working".
        if _restart_progress_snapshot().get("active"):
            _res = locals().get("result") or {}
            _set_restart_progress(
                "done" if _res.get("ok") else "error",
                _res.get("message", "Fix finished."),
                time.monotonic() - started, active=False)
    after_speed = None
    if do_speed and result.get("ok"):
        if fix_id == "restart_router":
            time.sleep(5)  # let the link settle after a restart
        # Re-test TWICE and take the median so one latency spike
        # (e.g. 1089 ms spread on MAYUR's line) cannot fake a crash.
        samples = []
        for _ in range(2):
            one = run_speed_test(quick=True)
            mbps = (one.get("download") or {}).get("mbps")
            if mbps:
                samples.append(mbps)
            after_speed = one
        if samples and after_speed is not None:
            median_after = round(statistics.median(samples), 2)
            after_speed = dict(after_speed)
            after_speed["download"] = dict(after_speed.get("download") or {})
            after_speed["download"]["mbps"] = median_after
            after_speed["download_samples_mbps"] = samples
            after_speed["download_median_of"] = len(samples)
    delta = None
    if before_speed and after_speed:
        b = (before_speed.get("download") or {}).get("mbps")
        a = (after_speed.get("download") or {}).get("mbps")
        if b and a:
            pct = round((a - b) / b * 100, 1)
            delta = {"download_before_mbps": b, "download_after_mbps": a,
                     "download_change_pct": pct,
                     "after_samples_mbps":
                         after_speed.get("download_samples_mbps"),
                     "speed_drop_warning": pct < -50}
            if pct < -50:
                result["speed_drop_warning"] = True
                result["message"] = (
                    (result.get("message") or "") +
                    " Warning: speed re-test (median of 2) dropped "
                    "more than 50%% (%s -> %s Mbps). This can be a "
                    "line spike, but if pages feel slower, tap Undo "
                    "to restore the previous setting." % (b, a)).strip()
    log_action(fix_id, result.get("ok"), before=result.get("before"),
               after=result.get("after"), message=result.get("message", ""))
    out = {"fix_id": fix_id, "title": fix["title"], "result": result,
           "speed_before": before_speed, "speed_after": after_speed,
           "delta": delta, "dry_run": DRY_RUN}
    return out


def build_plan(config, dns_race=None):
    """Read-only diagnostics → an approval-ready fix plan."""
    creds_saved = _credentials_saved(config)
    # With a saved login, identify the router family now (persisted)
    # so the plan and status stop showing "unknown".
    family = _ensure_family_detected(config) if creds_saved else None
    gateway = detect_gateway()
    scan = run_wifi_scan()
    report = scan_report(scan)
    state = load_state()
    state["last_scan"] = {"ts": datetime.now(timezone.utc).isoformat(),
                          "current": report["current"],
                          "verdict": report["verdict"]}
    save_state(state)
    plan = []
    current = report["current"]
    if scan["ok"]:
        rec24 = report["recommend_24"]
        if current.get("band") == "2.4" and current.get("channel") is not None:
            cur_score = rec24["scores"].get(str(current["channel"]), 0)
            best_score = rec24["scores"].get(str(rec24["channel"]), 0)
            if current["channel"] != rec24["channel"] and cur_score > best_score + 0.5:
                plan.append({"fix_id": "channel_24",
                             "reason": "Channel %s is crowded (score %.1f); "
                                       "channel %s is quieter (%.1f)."
                                       % (current["channel"], cur_score,
                                          rec24["channel"], best_score)})
        if current.get("band") == "2.4":
            plan.append({"fix_id": "enable_5ghz",
                         "reason": "You are connected on 2.4 GHz. If your "
                                   "router supports 5 GHz, it is faster "
                                   "nearby — the agent will check and enable it."})
    # DNS: prefer the router setting; whenever router DNS is unavailable
    # for ANY verified reason (no form, timeout, login unavailable, or a
    # legacy not-supported record), offer the PC-side fix instead so the
    # plan never retries a locked or hanging setting.
    dns_supported = state.get("router_dns_supported")
    dns_reason = state.get("router_dns_reason")
    if dns_supported is False and not dns_reason:
        dns_reason = "no_form"
    if state.get("dns_router_not_supported"):  # legacy migration
        dns_supported = False
        dns_reason = dns_reason or "no_form"
    offer_pc_dns = False
    if _is_windows():
        if dns_supported is False or dns_reason in (
                "timeout", "login_failed", "login_unsupported"):
            offer_pc_dns = True
        elif (state.get("router_family") == "isp_ont"
              and dns_supported is not True
              and config.get("router_password")):
            try:
                if probe_router_dns(config) is False:
                    offer_pc_dns = True
                    dns_reason = load_state().get("router_dns_reason")
            except (RouterTimeoutError, RouterError,
                    urllib.error.URLError, OSError):
                # Probe must never hang or crash the plan.
                _persist_dns_support(False, "timeout")
                offer_pc_dns = True
                dns_reason = "timeout"
    if offer_pc_dns:
        why = {
            "timeout": "Your router didn't answer in time when the agent "
                       "checked its DNS setting, so router DNS is "
                       "treated as unavailable here",
            "login_failed": "The agent couldn't log in to the router to "
                            "change DNS (check the saved password to "
                            "retry the router setting)",
            "login_unsupported": "This router's login isn't one the agent "
                                 "can use to change DNS",
        }.get(dns_reason,
              "Your router locks its DNS setting (verified)")
        plan.append({"fix_id": "dns_pc",
                     "reason": why + ", so the agent sets the fastest "
                               "measured resolver on this PC instead. "
                               "Pages start loading sooner; raw download "
                               "speed does not change."})
    else:
        plan.append({"fix_id": "dns_fastest",
                     "reason": "Faster DNS makes pages start loading sooner. "
                               "The agent measures first, then sets the winner."})
    # Show exactly which DNS will be set when the site race is known,
    # so plan and applied fix can never disagree (2026-12-18 bug).
    site_choice = _validate_site_dns_race(dns_race)
    for item in plan:
        if item["fix_id"] in ("dns_pc", "dns_fastest"):
            if site_choice:
                item["dns_choice"] = site_choice
                item["reason"] += (
                    " Your DNS race winner: %s %s (backup %s)%s — "
                    "that exact pair will be set."
                    % (site_choice["name"], site_choice["primary"],
                       site_choice["secondary"],
                       (" at %s ms" % round(site_choice["ms"]))
                       if site_choice.get("ms") else ""))
            else:
                item["dns_choice"] = None
                item["reason"] += (
                    " Run the DNS race above and the winner is used; "
                    "otherwise the agent measures itself, with "
                    "Cloudflare 1.1.1.1 as fallback.")
    plan.append({"fix_id": "security_report",
                 "reason": "Read-only safety check (WPS, encryption, "
                           "admin password, firmware)."})
    plan.append({"fix_id": "restart_router",
                 "reason": "Optional: a restart clears stuck router states. "
                           "Wi-Fi drops for 1–2 minutes."})
    # Advanced diagnostics from the last speed test (if any).
    last_speed = state.get("last_speed") or {}
    bb = last_speed.get("bufferbloat") or {}
    flags = []
    if bb.get("grade") in ("D", "F"):
        plan.append({"fix_id": "bufferbloat_qos",
                     "reason": "Bufferbloat grade %s: ping rises %s ms "
                               "while downloading, so your connection "
                               "chokes when busy — calls lag while "
                               "downloads run. SQM caps fix this."
                               % (bb.get("grade"), bb.get("delta_ms"))})
        flags.append("bufferbloat_%s" % bb.get("grade"))
    hist = history_consistency(state.get("speed_history", []))
    if hist.get("unstable"):
        flags.append("unstable_line")
        plan.append({"fix_id": "stability_check",
                     "reason": hist.get("message", "") +
                               " Run the stability check to confirm, and "
                               "keep the numbers as provider evidence."})
    for item in plan:
        item["title"] = FIXES[item["fix_id"]]["title"]
        item["description"] = FIXES[item["fix_id"]]["description"]
        item["changes_router"] = FIXES[item["fix_id"]]["changes_router"]
        item["changes_pc"] = FIXES[item["fix_id"]].get("changes_pc", False)
        # Credential locking (v1.2.6): login-dependent fixes are
        # marked locked while no router login is saved, so clients
        # show the reason instead of running them into a failure.
        # security_report stays runnable (partial_without_login).
        item["requires_login"] = bool(
            FIXES[item["fix_id"]].get("requires_login"))
        item["partial_without_login"] = bool(
            FIXES[item["fix_id"]].get("partial_without_login"))
        item["locked"] = bool(item["requires_login"] and not creds_saved
                              and not item["partial_without_login"])
        item["lock_reason"] = (CREDENTIALS_LOCK_REASON
                               if item["locked"] else None)
        if item["locked"] and item["fix_id"] == "dns_fastest" \
                and _is_windows():
            item["fallback_fix"] = "dns_pc"
    return {"gateway": gateway, "gateway_reachable": gateway_reachable(gateway),
            "credentials_saved": creds_saved,
            "router_family": family or _cached_family(),
            "scan": report, "plan": plan, "flags": flags,
            "bufferbloat": bb or None,
            "readiness": last_speed.get("readiness"),
            "consistency": last_speed.get("consistency"),
            "history_consistency": hist,
            "note": "Nothing changes until you approve a fix. "
                    "Each fix is logged and can be undone."}


def undo_last(config):
    state = load_state()
    stack = state.get("undo_stack", [])
    if not stack:
        return {"ok": False, "message": "Nothing to undo."}
    entry = stack[-1]
    kind = entry.get("kind")
    result = {"ok": False, "message": "Undo not supported for this change."}
    if kind == "dns_pc":
        # PC-side change: no router login needed to undo.
        result = restore_pc_dns(entry.get("before") or {})
    elif not _credentials_saved(config):
        return {"ok": False, "reason": "credentials_missing",
                "message": CREDENTIALS_MISSING_MESSAGE}
    else:
        try:
            session = get_session(config)
        except RouterError as exc:
            return {"ok": False, "message": str(exc)}
        if kind == "channel" and entry.get("before") is not None:
            result = set_channel(session, entry["band"], int(entry["before"]))
        elif kind == "dns":
            before = entry.get("before") or {}
            if before.get("dns1"):
                result = set_dns(session, before["dns1"], before.get("dns2"))
        elif kind == "wps":
            result = set_wps(session, entry.get("before") == "on")
        elif kind == "sqm":
            before = entry.get("before") or {}
            if before.get("download_kbps") and before.get("upload_kbps"):
                result = set_sqm(session, int(before["download_kbps"]),
                                 int(before["upload_kbps"]))
    if result.get("ok"):
        stack.pop()
        save_state(state)
    log_action("undo:" + str(entry.get("fix_id")), result.get("ok"),
               before=entry.get("after"), after=entry.get("before"),
               message=result.get("message", ""))
    return {"ok": result.get("ok"), "undone": entry, "result": result,
            "message": result.get("message", "")}


# ----------------------------------------------------------------------
# HTTP API + dashboard
# ----------------------------------------------------------------------

def token_ok(handler, config):
    """Back-compat boolean check (v1.3.0 direct mode): True when the
    request is authorized under the origin rules. The old
    X-Pair-Token header is ignored — pairing codes were removed."""
    return bool(_direct_authorize(handler, config).get("ok"))


STATUS_FIELDS = ("ok", "agent", "version", "gateway", "gateway_reachable",
                 "paired", "credentials_saved", "router_family", "dry_run",
                 "undo_available", "last_speed", "pc_dns", "computing",
                 "errors", "direct_mode", "allowed_origins",
                 "origin_allowed", "request_origin")

# /status fast path: slow reads (gateway detection via ipconfig, router
# socket probes, PC-DNS via netsh) run in a background thread and are
# served from this cache, so /status itself always answers in <2 s —
# even if a subprocess or probe hangs on a particular Windows/ONT.
_STATUS_CACHE = {"gateway": None, "gateway_reachable": False,
                 "pc_dns": None, "errors": [], "updated_at": 0.0,
                 "computing": False}
_STATUS_CACHE_LOCK = threading.Lock()
_STATUS_TTL_S = 15.0


def _reset_status_cache():
    with _STATUS_CACHE_LOCK:
        _STATUS_CACHE.update({"gateway": None, "gateway_reachable": False,
                              "pc_dns": None, "errors": [],
                              "updated_at": 0.0, "computing": False})


def _refresh_status_cache():
    """Background refresh of the slow status fields. Every read is
    isolated and time-bounded; failures land in the cache's errors."""
    errors = []

    def safe(field, fn, default=None):
        try:
            return fn()
        except Exception as exc:
            errors.append({"field": field, "message": str(exc)[:200]})
            return default

    gateway = safe("gateway", detect_gateway)
    reachable = safe("gateway_reachable",
                     lambda: gateway_reachable(gateway, timeout=1.0), False)
    pc_dns = safe("pc_dns", pc_dns_status)
    if pc_dns is not None:
        pc_dns = {"adapter": pc_dns.get("adapter") or "",
                  "mode": pc_dns.get("mode") or "dhcp",
                  "servers": pc_dns.get("servers") or []}
    with _STATUS_CACHE_LOCK:
        _STATUS_CACHE.update({"gateway": gateway,
                              "gateway_reachable": bool(reachable),
                              "pc_dns": pc_dns, "errors": errors,
                              "updated_at": time.time(), "computing": False})


def _status_cache_snapshot():
    """Return (cache copy, computing flag); kicks off a background
    refresh when the cache is stale. Never blocks on slow reads."""
    with _STATUS_CACHE_LOCK:
        stale = (time.time() - _STATUS_CACHE["updated_at"]) > _STATUS_TTL_S
        computing = _STATUS_CACHE["computing"]
        if stale and not computing:
            _STATUS_CACHE["computing"] = True
            computing = True
            threading.Thread(target=_refresh_status_cache,
                             daemon=True).start()
        return dict(_STATUS_CACHE), computing


def build_status_payload(cfg, handler=None):
    """Complete /status shape, always, in <2 s. Slow fields come from
    the background-refreshed cache (last-known or null + computing
    flag); a failing read yields nulls plus an "errors" note instead
    of a 500 or a hang, so the dashboard can always render.
    Direct-mode fields describe this request's Origin against the
    allowed-websites list (origin_allowed is True when the request
    carried no Origin header)."""
    cache, computing = _status_cache_snapshot()
    errors = list(cache.get("errors") or [])
    try:
        state = load_state() or {}
    except Exception as exc:
        state = {}
        errors.append({"field": "state", "message": str(exc)[:200]})
    payload = {
        "ok": True, "agent": "wifi-autofix-agent", "version": VERSION,
        "gateway": cache.get("gateway"),
        "gateway_reachable": bool(cache.get("gateway_reachable")),
        "paired": bool(cfg.get("router_password") or cfg.get("router_username")),
        "credentials_saved": bool(cfg.get("router_password")),
        "router_family": state.get("router_family"),
        "dry_run": DRY_RUN,
        "undo_available": bool(state.get("undo_stack")),
        "last_speed": state.get("last_speed"),
        "pc_dns": cache.get("pc_dns"),
        "computing": bool(computing),
        "errors": errors,
        # Direct mode (v1.3.0): no pairing codes — the agent runs
        # directly for allowed website origins on this PC.
        "direct_mode": True,
        "allowed_origins": (sorted(_all_website_origins(cfg)) if _origin_allowed(handler, cfg) else []),
        "origin_allowed": _origin_allowed(handler, cfg),
        "request_origin": _request_origin(handler),
    }
    return payload


def probe_existing_agent(port, timeout=3.0):
    """Ask whatever listens on 127.0.0.1:port whether it is our agent.

    Returns ("agent", payload) if /status answers as wifi-autofix-agent,
    ("other", None) if something answers but is not our agent (or answers
    with non-JSON), ("none", None) if nothing answers.
    """
    url = "http://%s:%d/status" % (HOST, port)
    try:
        req = urllib.request.Request(
            url, headers={"User-Agent": "wifi-autofix-agent/" + VERSION})
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read(65536)
    except urllib.error.HTTPError:
        return ("other", None)
    except (urllib.error.URLError, OSError, ValueError):
        # Nothing HTTP answered; check whether the port is held at all.
        try:
            with socket.create_connection((HOST, port), timeout=1.0):
                return ("other", None)
        except OSError:
            return ("none", None)
    try:
        payload = json.loads(raw.decode("utf-8", "replace"))
    except ValueError:
        return ("other", None)
    if isinstance(payload, dict) and payload.get("agent") == "wifi-autofix-agent":
        return ("agent", payload)
    return ("other", None)


def start_server(port):
    """Bind the agent server, handling the already-running case cleanly.

    Returns (server, outcome) where outcome["action"] is one of:
    "started" (server ready), "already_running" (our agent answers on
    the port; outcome["version"] says which), "port_busy" (something
    else holds the port). Never raises for a bind conflict.
    """
    try:
        server = ThreadingHTTPServer((HOST, port), AgentHandler)
        return server, {"action": "started"}
    except OSError:
        kind, payload = probe_existing_agent(port)
        if kind == "agent":
            return None, {"action": "already_running",
                          "version": (payload or {}).get("version", "?")}
        return None, {"action": "port_busy"}


def startup_self_check(port):
    """Request our own /status on loopback; return (ok, detail)."""
    kind, payload = probe_existing_agent(port, timeout=5.0)
    if kind == "agent" and payload:
        missing = [f for f in STATUS_FIELDS if f not in payload]
        if missing:
            return False, "status answered but is missing fields: %s" % (
                ", ".join(missing))
        return True, "agent v%s answering on http://%s:%d/" % (
            payload.get("version", VERSION), HOST, port)
    return False, "no agent answered /status on port %d (probe: %s)" % (
        port, kind)


# CORS: the Wi-Fi Check & Fix website runs on a different origin
# (http://localhost:8080, or a deployed https site) than the agent
# (http://127.0.0.1:8765), so its fetches are cross-origin and
# trigger a preflight OPTIONS. Loopback origins on any port and
# exact allowlisted origins may READ responses — that only lets a
# local page read /status and /origins; data endpoints still refuse
# (403) any Origin that is not allowlisted. Echoing arbitrary
# origins would let any website read agent responses, so other
# origins get no Access-Control-Allow-Origin at all. Chrome also sends
# a Private-Network-Access preflight (Access-Control-Request-Private-
# Network) for loopback targets; without an
# Access-Control-Allow-Private-Network answer it reports the fetch as
# "Failed to fetch" even when plain CORS would pass.
_LOCAL_ORIGIN_RE = re.compile(r"^https?://(localhost|127\.0\.0\.1)(:\d+)?$")
_CORS_ALLOW_METHODS = "GET, POST, OPTIONS"
_CORS_ALLOW_HEADERS = "Content-Type, X-Pair-Token, X-Dashboard-Nonce"
_CORS_MAX_AGE = "600"


def _validate_website_origin(value):
    """Normalize an exact website origin, or raise ValueError.

    An origin is scheme + host + optional port — nothing else.
    Rules (v1.3.0, for Netlify-style deploys):
      * no wildcards, no path/query/fragment, no credentials;
      * https is required for non-loopback hosts (http is allowed
        only for localhost / 127.0.0.1 / ::1);
      * default ports (80/443) are folded away so the stored form
        matches the Origin header browsers actually send.
    Returns the normalized origin string."""
    if not isinstance(value, str):
        raise ValueError("Website origin must be text like "
                         "https://mywifi.netlify.app")
    text = value.strip()
    if not text or any(ch.isspace() for ch in text) or "*" in text:
        raise ValueError("Enter one exact origin like "
                         "https://mywifi.netlify.app (no wildcards).")
    parsed = urllib.parse.urlparse(text)
    scheme = (parsed.scheme or "").lower()
    if scheme not in ("http", "https"):
        raise ValueError("Origin must start with https:// "
                         "(http:// is allowed only for localhost).")
    if parsed.username or parsed.password:
        raise ValueError("Origin must not contain a username or "
                         "password.")
    if parsed.path not in ("", "/") or parsed.query or parsed.fragment:
        raise ValueError("Origin is only scheme + host + port — "
                         "remove any path, ?query or #fragment.")
    host = parsed.hostname
    if not host:
        raise ValueError("Origin needs a host, like "
                         "https://mywifi.netlify.app")
    host = host.lower()
    try:
        port = parsed.port
    except ValueError:
        raise ValueError("Origin port is not valid.")
    if port is not None and not (1 <= port <= 65535):
        raise ValueError("Origin port must be between 1 and 65535.")
    loopback = host in ("localhost", "127.0.0.1", "::1")
    if not loopback:
        try:
            ipaddress.ip_address(host)
        except ValueError:
            if not re.fullmatch(
                    r"[a-z0-9]([a-z0-9-]*[a-z0-9])?"
                    r"(\.[a-z0-9]([a-z0-9-]*[a-z0-9])?)+", host):
                raise ValueError("Origin host does not look like a "
                                 "valid domain name.")
        if scheme != "https":
            raise ValueError("Non-local website origins must use "
                             "https:// — http:// is allowed only "
                             "for localhost.")
    host_part = "[%s]" % host if ":" in host else host
    default_port = 443 if scheme == "https" else 80
    if port is None or port == default_port:
        return "%s://%s" % (scheme, host_part)
    return "%s://%s:%d" % (scheme, host_part, port)


def _config_website_origins(cfg):
    """Validated user-added website origins from the config."""
    raw = (cfg or {}).get("website_origins") if isinstance(cfg, dict)         else None
    out = []
    if isinstance(raw, list):
        for item in raw:
            try:
                origin = _validate_website_origin(item)
            except ValueError:
                continue
            if origin not in out:
                out.append(origin)
    return out


def _all_website_origins(cfg=None):
    """Built-in website origins plus user-added config origins."""
    return frozenset(_WEBSITE_ORIGINS) | frozenset(
        _config_website_origins(cfg))


def _website_origins_payload(cfg):
    custom = _config_website_origins(cfg)
    return {"ok": True,
            "builtin": sorted(_WEBSITE_ORIGINS),
            "custom": custom,
            "all": sorted(_all_website_origins(cfg))}


def _allowed_cors_origin(handler, cfg=None):
    """The request's Origin if it may read responses, else None.

    Local (loopback) origins on any port, the hosted Wi-Fi website
    origin https://muse.ai exactly, and any exact website
    origin the PC owner added in the config (v1.3.0, e.g. their
    Netlify site). CORS readability is not authorization: data
    endpoints still require the Origin to be allowlisted (or the
    dashboard session, or no Origin from a local tool)."""
    if cfg is None:
        cfg = getattr(handler, "config", None)
    origin = handler.headers.get("Origin")
    if origin and (_LOCAL_ORIGIN_RE.match(origin)
                   or origin in _all_website_origins(cfg)):
        return origin
    return None


# Direct mode (v1.3.0): no pairing codes. The agent runs directly
# for exact website origins: built-ins below plus user-configured
# exact origins (config key "website_origins", set from this
# agent's dashboard under "Allowed websites") so the website can be
# deployed on Netlify or any https host the owner chooses. Only
# the dashboard session or a built-in origin may change the list —
# a config-added origin can never authorize another origin.
_WEBSITE_ORIGINS = frozenset((
    "http://localhost:8080",
    "http://127.0.0.1:8080",
    "https://muse.ai",
    "https://mayursamak.github.io",
    "https://wifi-fix-dns.netlify.app",
))
_BUILTIN_WEBSITE_ORIGINS = _WEBSITE_ORIGINS
_WEBSITE_GENERATE_LIMIT = 5          # generations per minute per origin
_WEBSITE_GENERATE_WINDOW_S = 60.0
_website_generate_hits = {}
_website_generate_lock = threading.Lock()


def _host_is_loopback(handler):
    host = (handler.headers.get("Host") or "").strip().lower()
    if host.startswith("["):
        name = host[1:].split("]", 1)[0]
    else:
        name = host.rsplit(":", 1)[0] if ":" in host else host
    return name in ("127.0.0.1", "localhost", "::1")


def _website_origin(handler, cfg=None):
    """The allowlisted website Origin for this request, else None.

    Requires an exact Origin match (built-in or user-configured),
    a loopback Host header, and a loopback client — the agent only
    ever serves this PC."""
    if cfg is None:
        cfg = getattr(handler, "config", None)
    origin = handler.headers.get("Origin")
    if origin not in _all_website_origins(cfg):
        return None
    client = (handler.client_address or ("",))[0]
    if client not in ("127.0.0.1", "::1", ""):
        return None
    if not _host_is_loopback(handler):
        return None
    return origin


def _website_generate_rate_ok(origin, now_ts=None):
    """Sliding-window rate limit for website-origin minting."""
    now_ts = time.time() if now_ts is None else now_ts
    with _website_generate_lock:
        hits = [t for t in _website_generate_hits.get(origin, [])
                if now_ts - t < _WEBSITE_GENERATE_WINDOW_S]
        if len(hits) >= _WEBSITE_GENERATE_LIMIT:
            _website_generate_hits[origin] = hits
            return False
        hits.append(now_ts)
        _website_generate_hits[origin] = hits
        return True


# ----------------------------------------------------------------------
# Direct mode (v1.3.0): origin authorization replaces pairing codes
# ----------------------------------------------------------------------

PAIRING_REMOVED_MESSAGE = (
    "Pairing codes were removed in agent v1.3.0. The agent now runs "
    "directly for allowed websites — add your website address in "
    "the agent dashboard under Allowed websites.")

# Sensitive (state-changing) endpoints get a sliding-window rate
# limit: 60 calls/minute per Origin (or per local-tool/dashboard
# bucket). Reads are not rate-limited.
_SENSITIVE_PATHS = frozenset(("/fix", "/undo", "/credentials",
                              "/physical-restart/result", "/monitor"))
_SENSITIVE_LIMIT = 60
_SENSITIVE_WINDOW_S = 60.0
_sensitive_hits = {}
_sensitive_lock = threading.Lock()


def _request_origin(handler):
    """The request's Origin header value, or None when absent."""
    if handler is None:
        return None
    origin = handler.headers.get("Origin")
    if origin is None:
        return None
    origin = origin.strip()
    return origin or None


def _origin_allowed(handler, cfg=None):
    """True when this request's Origin may use the agent directly:
    no Origin header (local tool), or an exact allowlisted origin
    (built-in or owner-added in the config)."""
    origin = _request_origin(handler)
    if origin is None:
        return True
    if cfg is None:
        cfg = getattr(handler, "config", None)
    return origin in _all_website_origins(cfg)


def _client_is_loopback(handler):
    client = (handler.client_address or ("",))[0]
    return client in ("127.0.0.1", "::1", "")


def _direct_authorize(handler, cfg=None):
    """Direct-mode authorization (v1.3.0).

    Authorized iff: loopback client AND loopback Host AND
    (dashboard session nonce ok OR Origin in the allowlist OR no
    Origin header). The X-Pair-Token header is ignored — pairing
    codes no longer exist. Returns {"ok": True, "method": ...} or
    a 403-ready {"ok": False, "error": "origin_forbidden", ...}."""
    if cfg is None:
        cfg = getattr(handler, "config", None)
    origin = _request_origin(handler)
    if not _client_is_loopback(handler) or not _host_is_loopback(handler):
        return {"ok": False, "error": "origin_forbidden",
                "message": "This agent only answers requests from "
                           "this PC (loopback)."}
    if handler._dashboard_session_ok():
        return {"ok": True, "method": "dashboard", "origin": origin}
    if origin is None:
        return {"ok": True, "method": "local_no_origin",
                "origin": None}
    if origin in _all_website_origins(cfg):
        return {"ok": True, "method": "origin", "origin": origin}
    return {"ok": False, "error": "origin_forbidden",
            "message": "This website address is not allowed to use "
                       "the agent. Open the agent dashboard on this "
                       "PC → Allowed websites → add " + origin + "."}


def _sensitive_rate_ok(key, now_ts=None):
    """Sliding-window rate limit for sensitive endpoints."""
    now_ts = time.time() if now_ts is None else now_ts
    with _sensitive_lock:
        hits = [t for t in _sensitive_hits.get(key, [])
                if now_ts - t < _SENSITIVE_WINDOW_S]
        if len(hits) >= _SENSITIVE_LIMIT:
            _sensitive_hits[key] = hits
            return False
        hits.append(now_ts)
        _sensitive_hits[key] = hits
        return True


def _rate_key(auth):
    if (auth or {}).get("method") == "dashboard":
        return "dashboard"
    return (auth or {}).get("origin") or "local_no_origin"


class AgentHandler(BaseHTTPRequestHandler):
    server_version = "WifiAutoFix/" + VERSION
    config = {}

    def log_message(self, fmt, *args):  # keep console quiet
        pass

    def _log_api_request(self, method, path):
        """One console line per API request (method, path, origin) so
        an origin/connection problem is diagnosable from the
        console window."""
        if path in ("/", "/index.html"):
            return
        origin = self.headers.get("Origin") or "-"
        print("[%s] API %s %s origin=%s"
              % (datetime.now().strftime("%H:%M:%S"), method, path, origin),
              flush=True)

    def _send_cors_headers(self, force_origin=None):
        """Echo the Origin back when it is allowlisted (local).

        Also carries the Private-Network-Access opt-in on actual
        responses: Chrome's PNA check is decided at preflight, but
        some versions re-check the actual response for loopback
        targets, and the header is harmless for allowlisted local
        origins."""
        origin = force_origin or _allowed_cors_origin(self, self.config)
        if origin:
            self.send_header("Access-Control-Allow-Origin", origin)
            self.send_header("Access-Control-Allow-Private-Network",
                             "true")
            self.send_header("Vary", "Origin")
        return origin

    # -- helpers ---------------------------------------------------------
    def _send_json(self, payload, status=200, cors_any=False,
                   cors_origin=None):
        # cors_any kept for call-site compatibility; the wildcard is
        # gone — every response echoes an allowlisted local origin, so
        # error responses (401/404) are readable by the website too.
        body = json.dumps(payload).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self._send_cors_headers(force_origin=cors_origin)
        self.end_headers()
        self.wfile.write(body)

    def _read_json(self):
        length = int(self.headers.get("Content-Length") or 0)
        if length <= 0:
            return {}
        raw = self.rfile.read(length)
        try:
            return json.loads(raw.decode("utf-8", "replace"))
        except ValueError:
            return {}

    # -- auth ------------------------------------------------------------
    def _dashboard_session_ok(self):
        """True for requests from this agent's own dashboard page.

        The dashboard HTML (served on loopback only) embeds a
        per-process nonce; requests carrying it from the dashboard's
        own origin — or with no Origin, e.g. a local tool — count as
        the PC owner at the dashboard. In direct mode this session
        authorizes the dashboard's own calls and is one of only two
        ways (with built-in origins) to change Allowed websites."""
        given = self.headers.get("X-Dashboard-Nonce", "") or ""
        if not given or not hmac.compare_digest(given, _DASHBOARD_NONCE):
            return False
        client = (self.client_address or ("",))[0]
        if client not in ("127.0.0.1", "::1", ""):
            return False
        origin = self.headers.get("Origin")
        if not origin:
            return True
        try:
            port = self.server.server_address[1]
        except Exception:
            port = DEFAULT_PORT
        return origin in ("http://127.0.0.1:%d" % port,
                          "http://localhost:%d" % port,
                          "https://127.0.0.1:%d" % port,
                          "https://localhost:%d" % port)

    def _send_origin_forbidden(self, auth=None):
        payload = {"ok": False, "error": "origin_forbidden",
                   "message": (auth or {}).get(
                       "message",
                       "This website address is not allowed to use "
                       "the agent.")}
        self._send_json(payload, status=403)

    def _require_direct(self, cfg):
        """Direct-mode gate for API data endpoints. Returns the auth
        dict, or None after sending a 403 the website can act on
        (it names the exact Origin to add in the dashboard)."""
        auth = _direct_authorize(self, cfg)
        if not auth.get("ok"):
            self._send_origin_forbidden(auth)
            return None
        return auth

    def _require_origins_admin(self, cfg):
        """Gate for changing the allowed-websites list: ONLY the
        dashboard session or a built-in origin. Config-added origins
        and no-Origin local tools get 403 — no self-authorization."""
        origin = _request_origin(self)
        if _client_is_loopback(self) and _host_is_loopback(self):
            if self._dashboard_session_ok():
                return {"ok": True, "method": "dashboard",
                        "origin": origin}
            if origin in _BUILTIN_WEBSITE_ORIGINS:
                return {"ok": True, "method": "origin",
                        "origin": origin}
        self._send_origin_forbidden(
            {"message": "Only the agent dashboard on this PC (or a "
                        "built-in website) can change allowed "
                        "websites. Open the agent dashboard on this "
                        "PC → Allowed websites."})
        return None

    def _require_origins_remove(self, cfg):
        """Gate for REMOVING an allowed website (v1.3.1).

        Removing only ever shrinks access, so any origin that is
        already allowed (built-in or owner-added, e.g. the Netlify
        all-in-one site) may remove a user-added origin — that is
        what makes the Remove button work on the hosted site.
        Adding stays admin-only (dashboard/built-in): an added
        origin still cannot authorize itself or any other site.
        Evil/unlisted origins and no-Origin tools get 403."""
        origin = _request_origin(self)
        if _client_is_loopback(self) and _host_is_loopback(self):
            if self._dashboard_session_ok():
                return {"ok": True, "method": "dashboard",
                        "origin": origin}
            if origin in _all_website_origins(cfg):
                return {"ok": True, "method": "origin",
                        "origin": origin}
        self._send_origin_forbidden(
            {"message": "Only an already-allowed website (or the "
                        "agent dashboard on this PC) can remove "
                        "allowed websites."})
        return None

    def _send_pairing_removed(self):
        self._send_json({"ok": False, "error": "pairing_removed",
                         "message": PAIRING_REMOVED_MESSAGE},
                        status=410)

    def _is_pairing_path(self, path):
        return (path.startswith("/pairing")
                or path.startswith("/dashboard/pairing"))

    def _handle_website_origins_change(self, cfg, action=None):
        """Add/remove a user website origin (direct mode).

        Built-in origins cannot be removed. Changes save to the
        config immediately and apply without an agent restart.
        `action` comes from the /origins/add|remove path when given,
        else from the body's "action" field (dashboard alias)."""
        body = self._read_json()
        if action is None:
            action = str(body.get("action") or "").strip().lower()
        # If the caller removes its own origin, it stops being
        # allowlisted mid-request; echo its Origin on this one
        # reply anyway so the browser can read the success.
        req_origin = _request_origin(self)
        reply_cors = (req_origin if req_origin in
                      _all_website_origins(cfg) else None)
        raw = body.get("origin")
        try:
            origin = _validate_website_origin(raw)
        except ValueError as exc:
            self._send_json({"ok": False, "error": "invalid_origin",
                             "message": str(exc)}, status=400, cors_origin=reply_cors)
            return
        custom = _config_website_origins(cfg)
        if action == "add":
            if origin in _WEBSITE_ORIGINS:
                self._send_json({**_website_origins_payload(cfg),
                                 "message": origin + " is already a "
                                            "built-in website origin."})
                return
            if origin in custom:
                self._send_json({**_website_origins_payload(cfg),
                                 "message": origin + " is already "
                                            "allowed."})
                return
            custom.append(origin)
            cfg["website_origins"] = custom
            save_config(cfg)
            log_action("website_origin_added", True, after=origin,
                       message="Website origin allowed to use the "
                               "agent directly: " + origin)
            self._send_json({**_website_origins_payload(cfg),
                             "message": origin + " can now use this "
                                        "agent directly — no code "
                                        "needed."})
            return
        if action == "remove":
            if origin in _WEBSITE_ORIGINS:
                self._send_json(
                    {"ok": False, "error": "builtin_origin",
                     "message": origin + " is built in and cannot be "
                                "removed."}, status=400, cors_origin=reply_cors)
                return
            if origin not in custom:
                self._send_json(
                    {"ok": False, "error": "origin_not_found",
                     "message": origin + " is not in the allowed "
                                "list."}, status=404, cors_origin=reply_cors)
                return
            custom.remove(origin)
            cfg["website_origins"] = custom
            save_config(cfg)
            log_action("website_origin_removed", True, before=origin,
                       message="Website origin removed: " + origin)
            self._send_json({**_website_origins_payload(cfg),
                             "message": origin + " can no longer "
                                        "use this agent."},
                            cors_origin=reply_cors)
            return
        self._send_json({"ok": False, "error": "invalid_action",
                         "message": "Use action add or remove."},
                        status=400, cors_origin=reply_cors)

    def do_OPTIONS(self):
        path = urllib.parse.urlparse(self.path).path
        self._log_api_request("OPTIONS", path)
        self.send_response(204)
        origin = _allowed_cors_origin(self, self.config)
        if origin:
            self.send_header("Access-Control-Allow-Origin", origin)
            self.send_header("Access-Control-Allow-Methods",
                             _CORS_ALLOW_METHODS)
            requested = self.headers.get("Access-Control-Request-Headers")
            self.send_header("Access-Control-Allow-Headers",
                             requested or _CORS_ALLOW_HEADERS)
            self.send_header("Access-Control-Max-Age", _CORS_MAX_AGE)
            # Chrome Private-Network-Access preflight: loopback targets
            # must opt in explicitly or the fetch fails outright.
            self.send_header("Access-Control-Allow-Private-Network", "true")
            self.send_header(
                "Vary",
                "Origin, Access-Control-Request-Headers, "
                "Access-Control-Request-Private-Network")
        self.end_headers()

    # -- GET -------------------------------------------------------------
    def _handle_api_read(self, path, cfg, auth=None, body=None):
        """Read-only API routes. Returns True when the path was handled.
        Shared by GET and the POST aliases (the website and other local
        clients may use either verb for reads)."""
        if path == "/scan":
            family = _ensure_family_detected(cfg)
            report = scan_report(run_wifi_scan())
            report["router_family"] = family or _cached_family()
            report["credentials_saved"] = _credentials_saved(cfg)
            self._send_json(report)
        elif path == "/speed":
            self._send_json(run_speed_test())
        elif path == "/dns":
            self._send_json(measure_dns())
        elif path == "/plan":
            # build_plan runs family detection itself when a router
            # login is saved (persisted to state for /status).
            self._send_json(build_plan(
                cfg, dns_race=(body or {}).get("dns_race")))
        elif path == "/fix-progress":
            self._send_json({"ok": True,
                             "progress": _restart_progress_snapshot()})
        elif path == "/gateway-check":
            gw = detect_gateway()
            self._send_json({"ok": True, "gateway": gw,
                             "reachable": bool(gw) and gateway_reachable(
                                 gw, timeout=1.0)})
        elif path == "/log":
            self._send_json({"ok": True, "entries": read_log()})
        elif path == "/fixes":
            self._send_json({"ok": True, "fixes": [
                {"fix_id": fid, "title": f["title"],
                 "description": f["description"],
                 "changes_router": f["changes_router"],
                 "changes_pc": f.get("changes_pc", False),
                 "requires_login": bool(f.get("requires_login")),
                 "partial_without_login": bool(
                     f.get("partial_without_login")),
                 "locked": bool(f.get("requires_login")
                                and not _credentials_saved(cfg)
                                and not f.get("partial_without_login")),
                 "lock_reason": (CREDENTIALS_LOCK_REASON
                                 if f.get("requires_login")
                                 and not _credentials_saved(cfg)
                                 and not f.get("partial_without_login")
                                 else None)}
                for fid, f in FIXES.items()]})
        elif path == "/monitor":
            self._send_json(MONITOR.snapshot())
        else:
            return False
        return True

    def do_GET(self):
        path = urllib.parse.urlparse(self.path).path
        cfg = self.config
        self._log_api_request("GET", path)
        if path == "/" or path == "/index.html":
            body = DASHBOARD_HTML.replace(
                "__DASHBOARD_NONCE__", _DASHBOARD_NONCE).encode()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            # Never let the browser cache an old dashboard: stale JS
            # against a newer agent is how "Loading…" hangs happen.
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)
            return
        if self._is_pairing_path(path):
            self._send_pairing_removed()
            return
        if path == "/status":
            self._send_json(build_status_payload(cfg, self),
                            cors_any=True)
            return
        if path == "/origins":
            self._send_json({**_website_origins_payload(cfg),
                             "origin_allowed": _origin_allowed(
                                 self, cfg),
                             "request_origin": _request_origin(self)})
            return
        if path == "/dashboard/website-origins":
            if self._require_origins_admin(cfg) is None:
                return
            self._send_json(_website_origins_payload(cfg))
            return
        auth = self._require_direct(cfg)
        if auth is None:
            return
        if not self._handle_api_read(path, cfg, auth):
            self._send_json({"ok": False, "message": "Not found."}, status=404)

    # -- POST ------------------------------------------------------------
    def do_POST(self):
        path = urllib.parse.urlparse(self.path).path
        cfg = self.config
        self._log_api_request("POST", path)
        if self._is_pairing_path(path):
            self._send_pairing_removed()
            return
        if path == "/status":
            self._send_json(build_status_payload(cfg, self),
                            cors_any=True)
            return
        if path == "/origins":
            self._send_json({**_website_origins_payload(cfg),
                             "origin_allowed": _origin_allowed(
                                 self, cfg),
                             "request_origin": _request_origin(self)})
            return
        # Allowed-websites changes: ADD is dashboard/built-in only
        # (no self-authorization by added origins). REMOVE only
        # shrinks access, so any already-allowed origin may do it
        # (v1.3.1 — Remove works from the hosted all-in-one site).
        if path == "/origins/add":
            if self._require_origins_admin(cfg) is None:
                return
            self._handle_website_origins_change(cfg, action="add")
            return
        if path == "/origins/remove":
            if self._require_origins_remove(cfg) is None:
                return
            self._handle_website_origins_change(cfg, action="remove")
            return
        if path == "/dashboard/website-origins":
            if self._require_origins_admin(cfg) is None:
                return
            self._handle_website_origins_change(cfg)
            return
        auth = self._require_direct(cfg)
        if auth is None:
            return
        if path in _SENSITIVE_PATHS:
            if not _sensitive_rate_ok(_rate_key(auth)):
                self._send_json(
                    {"ok": False, "error": "rate_limited",
                     "message": "Too many requests — wait a minute "
                                "and try again."}, status=429)
                return
            if _request_origin(self) is None:
                log_action(
                    "direct_local_access", True,
                    message="State-changing request with no Origin "
                            "header (local tool on this PC): POST "
                            + path)
        body = self._read_json()
        # Read-only routes accept POST as an alias for GET (local
        # clients differ; /monitor POST keeps its start/stop meaning).
        if path != "/monitor" and self._handle_api_read(path, cfg, auth, body):
            return
        if path == "/credentials":
            cfg["router_username"] = str(body.get("username", "")).strip()
            cfg["router_password"] = str(body.get("password", ""))
            if body.get("password_changed_confirmed") is not None:
                cfg["password_changed_confirmed"] = bool(body["password_changed_confirmed"])
            save_config(cfg)
            # Fresh credentials → forget the cached router-DNS verdict
            # so the next plan re-probes with the new login.
            _st = load_state()
            for _k in ("router_dns_supported", "router_dns_reason",
                       "dns_router_not_supported"):
                _st.pop(_k, None)
            save_state(_st)
            log_action("credentials_saved", True,
                       message="Router credentials saved locally (never sent anywhere except your router).")
            self._send_json({"ok": True,
                             "message": "Saved on this PC only. The password is "
                                        "sent only to your router when you run a fix."})
        elif path == "/fix":
            fix_id = str(body.get("fix_id", ""))
            if fix_id not in FIXES:
                self._send_json({"ok": False, "message": "Unknown fix id."}, status=400)
                return
            self._send_json(run_fix(fix_id, cfg, body.get("params") or {},
                                    verify_speed=bool(body.get("verify_speed", True))))
        elif path == "/undo":
            self._send_json(undo_last(cfg))
        elif path == "/physical-restart/result":
            # Guided physical restart completed in the dashboard: the
            # router is back — prove it, re-test speed, log before/after.
            gw = detect_gateway()
            reachable = bool(gw) and gateway_reachable(gw, timeout=2.0)
            if not reachable:
                self._send_json({"ok": False,
                                 "message": "The router still isn't "
                                            "answering. Check its power "
                                            "and lights, then try again."})
                return
            before = body.get("download_before_mbps")
            after_speed = run_speed_test(quick=True)
            after = (after_speed.get("download") or {}).get("mbps")
            delta = None
            if before and after:
                delta = {"download_before_mbps": before,
                         "download_after_mbps": after,
                         "download_change_pct": round(
                             (after - before) / before * 100, 1)}
            log_action("restart_router:physical", True,
                       before={"download_mbps": before},
                       after={"download_mbps": after},
                       message="Physical restart completed (guided "
                               "countdown); router back online and "
                               "speed re-tested.")
            self._send_json({"ok": True, "gateway": gw,
                             "speed_after": after_speed, "delta": delta,
                             "message": "Router is back online after "
                                        "the physical restart."})
        elif path == "/monitor":
            if body.get("on"):
                self._send_json(MONITOR.start())
            else:
                self._send_json(MONITOR.stop())
        else:
            self._send_json({"ok": False, "message": "Not found."}, status=404)


DASHBOARD_HTML = """<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Wi-Fi Auto-Fix Agent</title>
<style>
 body{font-family:system-ui,Segoe UI,Arial,sans-serif;background:#f4f7f5;color:#1d2b24;margin:0;padding:20px}
 .wrap{max-width:860px;margin:0 auto}
 h1{font-size:26px;margin:4px 0} .sub{color:#4c6157;margin-bottom:18px}
 .card{background:#fff;border:1px solid #dfe8e2;border-radius:14px;padding:16px 18px;margin:14px 0;box-shadow:0 1px 3px rgba(0,0,0,.05)}
 button{background:#2e7d5b;color:#fff;border:0;border-radius:10px;padding:10px 16px;font-size:15px;cursor:pointer}
 button.secondary{background:#e7efe9;color:#1d2b24}
 button:disabled{opacity:.5;cursor:wait}
 input,select{padding:9px;border:1px solid #c9d6cd;border-radius:8px;font-size:15px;width:100%;box-sizing:border-box;margin:4px 0 10px;background:#fff}
 .codebox{font-size:30px;font-weight:700;letter-spacing:3px;background:#0f1f18;color:#cfe8d8;padding:14px;border-radius:12px;text-align:center;margin:10px 0}
 table{width:100%;border-collapse:collapse;font-size:14px} td,th{padding:6px 8px;border-bottom:1px solid #edf2ee;text-align:left}
 .ok{color:#2e7d5b}.warn{color:#b7791f}.bad{color:#b03a2e}.muted{color:#6b7f74;font-size:13px}
 code{background:#eef4f0;padding:2px 6px;border-radius:6px;word-break:break-all}
 pre{background:#0f1f18;color:#cfe8d8;padding:12px;border-radius:10px;overflow:auto;font-size:12.5px;max-height:300px}
 .fix{border:1px solid #e3ece5;border-radius:12px;padding:12px;margin:10px 0}
 .row{display:flex;gap:10px;flex-wrap:wrap;align-items:center}
 .big{font-size:20px;font-weight:600}
</style></head><body><div class="wrap">
<h1>📶 Wi-Fi Auto-Fix Agent</h1>
<div class="sub">Fixes Wi-Fi on <b>your own router only</b>. Everything runs on this PC —
your router password never leaves it. Every change is logged and can be undone.</div>

<div class="card"><div class="big">1 · Status</div><div id="status">Loading…</div></div>

<div class="card"><div class="big">2 · Allowed websites</div>
<div class="muted">Direct mode: there are <b>no pairing codes</b> —
the agent runs directly for the exact website addresses listed
here, from this PC only. The local website and the hosted Muse
site are built in. <b>Using Netlify?</b> Deploy the website, copy
its address (like <code>https://mywifi.netlify.app</code>), add it
below, then open that site — every function runs directly, no
code to type. Non-local addresses must use https. Adding an
address lets only that one site use this agent; it does not share
your router password with anyone. Any other website is refused.</div>
<div id="origins-list">Loading…</div>
<label>Website address to allow</label>
<input id="origin-input" placeholder="https://mywifi.netlify.app">
<div class="row"><button onclick="addOrigin()">Add website</button>
<button class="secondary" onclick="loadOrigins()">Refresh list</button>
<span id="originmsg" class="muted"></span></div></div>

<div class="card"><div class="big">3 · Router login (stored only on this PC)</div>
<label>Admin username</label><input id="user" placeholder="often: admin">
<label>Admin password</label><input id="pass" type="password" placeholder="the password for your router settings page">
<label class="muted"><input type="checkbox" id="changed" style="width:auto"> I have changed the admin password from the factory default</label><br>
<button onclick="saveCreds()">Save on this PC</button> <span id="credmsg" class="muted"></span></div>

<div class="card"><div class="big">4 · Check &amp; fix plan</div>
<div class="row"><button onclick="loadPlan()">Scan &amp; build my fix plan</button>
<button class="secondary" onclick="speed()">Run speed test</button>
<button class="secondary" onclick="dns()">Compare DNS</button>
<button class="secondary" onclick="undo()">Undo last fix</button></div>
<div id="plan"></div><div id="extra"></div></div>

<div class="card"><div class="big">5 · Live monitor (advanced)</div>
<div class="muted">Watches latency every 2 seconds: your router vs the internet
(TCP connect timing — an honest stand-in for ping). Spikes are marked.
Auto-stops after 30 minutes.</div>
<div class="row"><button onclick="monToggle(true)">Start monitor</button>
<button class="secondary" onclick="monToggle(false)">Stop</button>
<span id="monmsg" class="muted"></span></div>
<canvas id="monchart" width="820" height="220" style="width:100%;background:#fbfdfc;border:1px solid #e3ece5;border-radius:10px"></canvas>
<div class="muted"><span style="color:#2e7d5b">— router</span> · <span style="color:#b7791f">— internet (1.1.1.1)</span> · red dots = spikes</div></div>

<div class="card"><div class="big">6 · Activity log</div>
<button class="secondary" onclick="loadLog()">Refresh log</button><pre id="log">…</pre></div>

<div class="card muted">Honest limits: some ISP-locked routers refuse setting changes.
When that happens this agent says so plainly instead of forcing anything —
for DNS it can set the fastest resolver on this PC instead (that fix needs
the agent run as administrator, and only affects this PC).
It never guesses passwords, never attacks other networks, and only ever
talks to your router, Cloudflare speed-test servers, and public DNS resolvers.</div>
</div>
<script>
const DASHBOARD_NONCE="__DASHBOARD_NONCE__";
const EXPECTED_VERSION="1.3.2";
const H={"X-Dashboard-Nonce":DASHBOARD_NONCE,"Content-Type":"application/json"};
/*PURE-BEGIN*/
function normalizeStatus(s){
 s=(s&&typeof s==="object")?s:{};
 const pd=(s.pc_dns&&typeof s.pc_dns==="object")?s.pc_dns:null;
 return {
  version:(typeof s.version==="string"&&s.version)?s.version:"unknown",
  gateway:(typeof s.gateway==="string"&&s.gateway)?s.gateway:null,
  gateway_reachable:!!s.gateway_reachable,
  credentials_saved:!!s.credentials_saved,
  dry_run:!!s.dry_run,
  router_family:(typeof s.router_family==="string"&&s.router_family)?s.router_family:null,
  pc_dns:pd?{adapter:pd.adapter||"",mode:pd.mode||"dhcp",
   servers:Array.isArray(pd.servers)?pd.servers:[]}:null,
  computing:!!s.computing,
  errors:Array.isArray(s.errors)?s.errors:[]
 };
}
function versionMismatch(s,expected){
 return !!(s&&s.version&&s.version!=="unknown"&&expected&&s.version!==expected);
}
async function fetchWithTimeout(fetchFn,url,opts,timeoutMs){
 const ctrl=(typeof AbortController!=="undefined")?new AbortController():null;
 const o=Object.assign({},opts||{});
 if(ctrl)o.signal=ctrl.signal;
 const timer=ctrl?setTimeout(()=>ctrl.abort(),timeoutMs):null;
 try{return await fetchFn(url,o)}
 finally{if(timer)clearTimeout(timer)}
}
async function fetchJson(fetchFn,url,opts,timeoutMs,retries,sleepFn){
 let lastErr=null;
 for(let attempt=0;attempt<=retries;attempt++){
  try{
   const r=await fetchWithTimeout(fetchFn,url,opts,timeoutMs);
   let data=null;
   try{data=await r.json()}catch(e){data=null}
   if(r&&r.ok===false&&!(data&&data.message))throw new Error("HTTP "+(r.status||"?"));
   if(data===null)throw new Error("The agent sent an unreadable reply.");
   return data;
  }catch(e){
   lastErr=e;
   if(attempt<retries&&sleepFn)await sleepFn(500*Math.pow(2,attempt));
  }
 }
 throw lastErr||new Error("Request failed.");
}
/*PURE-END*/
const sleep=ms=>new Promise(res=>setTimeout(res,ms));
const doFetch=(u,o)=>fetch(u,o);
async function jget(p,timeoutMs,retries){
 return fetchJson(doFetch,p,{headers:H},timeoutMs||5000,
  retries===undefined?2:retries,sleep);
}
async function jpost(p,b,timeoutMs){
 return fetchJson(doFetch,p,{method:"POST",headers:H,
  body:JSON.stringify(b||{})},timeoutMs||180000,0,sleep);
}
function esc(x){return String(x==null?"":x).replace(/[&<>"]/g,
 c=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;"}[c]))}
function errCard(msg,retryFn){
 return "<div class='fix'><span class='bad'><b>The agent isn't answering.</b></span><br>"+
  esc(msg)+"<br><span class='muted'>Is the black console window still open? "+
  "If not, close it, run run-agent.bat again, then tap Retry.</span><br>"+
  '<button onclick="'+retryFn+'()">Retry</button></div>';
}
async function loadOrigins(){
 const el=document.getElementById("origins-list");
 try{
  const p=await jget("/dashboard/website-origins",5000,1);
  const builtin=Array.isArray(p&&p.builtin)?p.builtin:[];
  const custom=Array.isArray(p&&p.custom)?p.custom:[];
  let h="<table><tr><th>Allowed website origin</th><th>Type</th><th></th></tr>";
  for(const o of builtin)h+="<tr><td><code>"+esc(o)+"</code></td><td class='muted'>built-in</td><td></td></tr>";
  for(const o of custom)h+="<tr><td><code>"+esc(o)+"</code></td><td class='muted'>added by you</td>"+
   "<td><button class='secondary' onclick='removeOrigin(\\'"+esc(o)+"\\')'>Remove</button></td></tr>";
  h+="</table>";
  if(!custom.length)h+="<p class='muted'>No added websites yet — deploy on Netlify, then add its address above.</p>";
  el.innerHTML=h;
 }catch(e){
  el.innerHTML=errCard("Website origins couldn't be loaded ("+((e&&e.message)||"network error")+").","loadOrigins");
 }
}
async function addOrigin(){
 const msg=document.getElementById("originmsg");
 const value=document.getElementById("origin-input").value;
 msg.textContent="Adding…";
 try{
  const r=await jpost("/dashboard/website-origins",{action:"add",origin:value},15000);
  msg.textContent=(r&&r.message)||"Added.";
  document.getElementById("origin-input").value="";
  loadOrigins();loadLog();
 }catch(e){msg.textContent="Couldn't add ("+((e&&e.message)||"agent not answering")+"). Use an exact https origin like https://mywifi.netlify.app";}
}
async function removeOrigin(origin){
 if(!confirm("Remove "+origin+"? That website will no longer be able to use this agent."))return;
 const msg=document.getElementById("originmsg");
 try{
  const r=await jpost("/dashboard/website-origins",{action:"remove",origin:origin},15000);
  msg.textContent=(r&&r.message)||"Removed.";
  loadOrigins();loadLog();
 }catch(e){msg.textContent="Couldn't remove ("+((e&&e.message)||"agent not answering")+")."}
}
async function loadStatus(){
 const el=document.getElementById("status");
 try{
  const raw=await jget("/status",5000,2);
  const s=normalizeStatus(raw);
  let h="";
  if(versionMismatch(s,EXPECTED_VERSION)){
   h+="<div class='fix'><span class='warn'><b>An older agent (v"+esc(s.version)+
    ") is still running.</b></span><br>Close its black console window, then run "+
    "run-agent.bat again so v"+EXPECTED_VERSION+" takes over. "+
    "Showing the older agent's status below meanwhile.</div>";
  }
  h+="Agent v"+esc(s.version)+" · Router (gateway): <b>"+esc(s.gateway||"not found")+"</b> · "+
   (s.gateway_reachable?'<span class="ok">reachable</span>':'<span class="bad">not answering</span>')+
   " · Credentials saved: "+(s.credentials_saved?"yes":"no")+
   (s.dry_run?' · <span class="warn">DRY-RUN mode</span>':"")+
   (s.router_family?" · Router family: "+esc(s.router_family):"")+
   (s.pc_dns?" · PC DNS: "+esc(s.pc_dns.servers.join(", ")||"automatic (DHCP)")+
    " ("+esc(s.pc_dns.mode)+") on "+esc(s.pc_dns.adapter):"");
  if(s.computing)h+="<br><span class='muted'>Still checking router details in the background — this line will refresh itself.</span>";
  if(s.errors.length)h+="<br><span class='warn'>Some status details couldn't be read ("+
   esc(s.errors.map(e=>e&&e.field?e.field:"detail").join(", "))+") — the agent is still usable.</span>";
  el.innerHTML=h;
  if(s.computing)setTimeout(loadStatus,2000);
 }catch(e){
  el.innerHTML=errCard("Status couldn't be loaded ("+((e&&e.message)||"network error")+").","loadStatus");
 }
}
async function saveCreds(){
 const msg=document.getElementById("credmsg");
 try{
  const r=await jpost("/credentials",{username:document.getElementById("user").value,
   password:document.getElementById("pass").value,
   password_changed_confirmed:document.getElementById("changed").checked},15000);
  msg.textContent=(r&&r.message)||"Saved.";
 }catch(e){msg.textContent="Couldn't save ("+((e&&e.message)||"agent not answering")+"). Is the console window still open?"}
 loadStatus();
}
async function loadPlan(){
 const el=document.getElementById("plan");el.innerHTML="Scanning…";
 try{
  const p=await jget("/plan",120000,0);let h="";
  const bb=(p&&p.bufferbloat)||{};
  if(bb.ok)h+="<p><b>Bufferbloat grade "+esc(bb.grade)+"</b> (+"+esc(bb.delta_ms)+" ms under load). "+esc(bb.message)+"</p>";
  const hc=(p&&p.history_consistency)||{};
  if(hc.ok)h+="<p>"+esc(hc.message)+"</p>";
  const rd=(p&&p.readiness)||null;
  if(rd){const names={online_gaming:"Gaming",video_calls_hd:"Video calls",streaming_4k:"4K streaming",large_downloads:"Downloads"};
   h+="<p>"+Object.keys(names).map(k=>rd[k]?names[k]+": <b>"+esc(rd[k].verdict)+"</b>":"").join(" · ")+"</p>"}
  const scan=(p&&p.scan)||{};
  if(Array.isArray(scan.verdict))h+="<p>"+scan.verdict.map(esc).join("<br>")+"</p>";
  if(Array.isArray(scan.networks)&&scan.networks.length){h+="<table><tr><th>Network</th><th>Band</th><th>Ch</th><th>Signal</th></tr>";
   for(const n of scan.networks){h+="<tr><td>"+esc(n.ssid||"(hidden)")+"</td><td>"+esc(n.band||"?")+"</td><td>"+esc(n.channel==null?"?":n.channel)+"</td><td>"+esc(n.signal_pct==null?"?":n.signal_pct)+"%</td></tr>"}h+="</table>"}
  h+="<h3>Your fix plan — approve each fix</h3>";
  const plan=Array.isArray(p&&p.plan)?p.plan:[];
  if(!plan.length)h+="<p class='muted'>No fixes proposed right now.</p>";
  for(const f of plan){
   if(f.locked){h+='<div class="fix"><b>'+esc(f.title)+'</b> <span class="warn">🔒 Locked</span><br>'+esc(f.description)+"<br><span class='muted'>Why: "+esc(f.reason)+"</span><br><span class='warn'>"+esc(f.lock_reason||"Router login not saved yet.")+"</span><br>"+
    '<button disabled>Approve &amp; run</button>'+
    (f.fallback_fix==="dns_pc"?' <button onclick="runFix(\\'dns_pc\\',this)">Use PC DNS instead</button> <span class="muted">Needs no router login.</span>':"")+"</div>";continue}
   h+='<div class="fix"><b>'+esc(f.title)+"</b><br>"+esc(f.description)+"<br><span class='muted'>Why: "+esc(f.reason)+"</span><br>"+
   '<button onclick="runFix(\\''+esc(f.fix_id)+'\\',this)">Approve &amp; run</button></div>'}
  el.innerHTML=h;
 }catch(e){el.innerHTML=errCard("The scan/plan couldn't be loaded ("+((e&&e.message)||"network error")+").","loadPlan")}
}
async function runFix(id,btn){
 btn.disabled=true;btn.textContent="Working…";
 const ex=document.getElementById("extra");
 let progTimer=null;
 if(id==="restart_router"){
  const pd=document.createElement("div");pd.className="fix";pd.id="restart-progress";
  pd.innerHTML="<b>Restart the router</b><br><span class='muted'>Connecting to your router…</span>";
  ex.prepend(pd);
  const poll=async()=>{
   try{const p=await jget("/fix-progress",4000,0);
    const pr=(p&&p.progress)||{};
    if(pr.message)pd.innerHTML="<b>Restart the router</b><br>"+esc(pr.message)+
     (pr.elapsed_s?" <span class='muted'>("+esc(Math.round(pr.elapsed_s))+"s)</span>":"");
   }catch(e){/* progress is best-effort; the fix result still arrives */}
  };
  poll();progTimer=setInterval(poll,2000);
 }
 try{
  const r=await jpost("/fix",{fix_id:id},id==="restart_router"?600000:300000);
  if(progTimer)clearInterval(progTimer);
  let h="<div class='fix'><b>"+esc((r&&r.title)||id)+"</b><br>";
  const res=(r&&r.result)||{};
  h+=(res.ok?'<span class="ok">✓ Done.</span> ':'<span class="bad">✗ Not done.</span> ')+esc(res.message||"");
  if(res.before!==undefined&&res.before!==null)h+="<br>Before: "+esc(JSON.stringify(res.before))+" → After: "+esc(JSON.stringify(res.after));
  const rt=res.restart||null;
  if(rt)h+="<br><span class='muted'>Offline after "+esc(rt.down_after_s==null?"—":rt.down_after_s)+"s · back after "+
   esc(rt.back_after_s==null?"—":rt.back_after_s)+"s · offline for "+esc(rt.down_duration_s==null?"—":rt.down_duration_s)+"s"+
   (rt.login_ok===true?" · fresh login verified":rt.login_ok===false?" · login check failed":"")+"</span>";
  const d=r&&r.delta;
  if(d)h+="<br>Speed: "+esc(d.download_before_mbps)+" → "+esc(d.download_after_mbps)+" Mbps ("+esc(d.download_change_pct)+"%)";
  if(res.physical_restart)h+="<div id='physical-restart'></div>";
  if(res.fallback_fix==="dns_pc")h+='<br><button onclick="runFix(\\'dns_pc\\',this)">Use PC DNS instead</button> <span class="muted">Sets the fastest resolver on this PC — no router login needed.</span>';
  const rep=res.report||null;
  if(rep){
   if(rep.partial)h+="<p class='muted'>Some checks couldn't be read because the router answered slowly — everything readable is below. This is not a failure of the check.</p>";
   h+="<table><tr><th>Check</th><th>Status</th><th>Detail</th></tr>";
   for(const c of (Array.isArray(rep.checks)?rep.checks:[])){h+="<tr><td>"+esc(c.name)+"</td><td class='"+esc(c.status)+"'>"+esc(c.status)+"</td><td>"+esc(c.detail)+(c.source?" <span class='muted'>(source: "+esc(c.source)+")</span>":"")+"</td></tr>"}
   h+="</table>";
  }
  h+="</div>";
  ex.innerHTML=h+ex.innerHTML;
  if(res.physical_restart)renderPhysicalRestart(res.physical_restart,
   (r&&r.speed_before&&r.speed_before.download)?r.speed_before.download.mbps:null);
 }catch(e){
  if(progTimer)clearInterval(progTimer);
  ex.innerHTML=errCard("That fix didn't finish ("+((e&&e.message)||"agent not answering")+"). Check the activity log below — if the agent stopped mid-fix, restart it and check the log before re-running.","loadLog")+ex.innerHTML;
 }
 btn.disabled=false;btn.textContent="Approve & run";loadLog();loadStatus();
}
function renderPhysicalRestart(pr,beforeMbps){
 const el=document.getElementById("physical-restart");if(!el)return;
 const cd=(pr&&pr.countdown_s)||30;
 el.innerHTML="<hr><b>Guided physical restart</b><br>"+
  "1. Unplug the router's power cable now.<br>"+
  "2. Tap the button — wait the full countdown.<br>"+
  "3. Plug it back in. The agent watches for it and re-tests speed automatically.<br>"+
  '<button id="pr-start">I unplugged it — start '+cd+'s countdown</button> '+
  '<span id="pr-msg" class="muted"></span>';
 document.getElementById("pr-start").onclick=()=>{
  let left=cd;const msg=document.getElementById("pr-msg");
  const btn=document.getElementById("pr-start");btn.disabled=true;
  msg.textContent="Counting down… "+left+"s";
  const t=setInterval(()=>{
   left--;
   if(left>0){msg.textContent="Counting down… "+left+"s";return}
   clearInterval(t);
   msg.innerHTML="<b>Plug the router back in now.</b> Watching for it to return…";
   watchRouterReturn(beforeMbps,msg,(pr&&pr.return_window_s)||180);
  },1000);
 };
}
async function watchRouterReturn(beforeMbps,msg,windowS){
 const t0=Date.now();
 const tick=async()=>{
  const el=Math.round((Date.now()-t0)/1000);
  let back=false;
  try{const g=await jget("/gateway-check",4000,0);back=!!(g&&g.reachable)}catch(e){back=false}
  if(back){
   msg.textContent="Router is back ("+el+"s) — running the after speed test…";
   try{
    const r=await jpost("/physical-restart/result",
     {download_before_mbps:beforeMbps},180000);
    let h="<span class='ok'><b>✓ Physical restart complete.</b></span> "+esc((r&&r.message)||"");
    const d=r&&r.delta;
    if(d)h+="<br>Speed: "+esc(d.download_before_mbps)+" → "+esc(d.download_after_mbps)+" Mbps ("+esc(d.download_change_pct)+"%)";
    else if(r&&r.speed_after&&r.speed_after.download)h+="<br>Speed now: "+esc(r.speed_after.download.mbps)+" Mbps";
    msg.innerHTML=h;loadLog();loadStatus();
   }catch(e){msg.textContent="Router is back, but the after-test couldn't run ("+((e&&e.message)||"agent not answering")+"). Use Run speed test above."}
   return;
  }
  if(el>=windowS){
   msg.innerHTML="<span class='warn'><b>Router hasn't answered yet.</b></span> Check its power and lights (internet light should settle), then "+
    '<button onclick="watchRouterReturn('+(beforeMbps==null?"null":beforeMbps)+',document.getElementById(\\'pr-msg\\'),'+windowS+')">Watch again</button>';
   return;
  }
  msg.textContent="Watching for the router… "+el+"s (it usually takes 1–3 minutes)";
  setTimeout(tick,3000);
 };
 tick();
}
async function speed(){
 const el=document.getElementById("extra");el.innerHTML="Testing speed (includes bufferbloat check)…";
 try{
  const s=await jget("/speed",180000,0);
  const dl=s.download||{},ul=s.upload||{},lat=s.latency||{};
  let h="<div class='fix'><b>Speed test</b><br>Download: "+
   esc(dl.mbps==null?"—":dl.mbps)+" Mbps · Upload: "+esc(ul.mbps==null?"—":ul.mbps)+
   " Mbps · Ping: "+esc(lat.ping_ms==null?"—":lat.ping_ms)+" ms · Jitter: "+
   esc(lat.jitter_ms==null?"—":lat.jitter_ms)+" ms";
  const bb=s.bufferbloat||{};
  if(bb.ok)h+="<br><b>Bufferbloat grade: "+esc(bb.grade)+"</b> — idle ping "+esc(bb.idle_ms)+" ms → loaded "+esc(bb.loaded_ms)+" ms (+"+esc(bb.delta_ms)+" ms). "+esc(bb.message);
  else h+="<br>Bufferbloat: "+esc(bb.message||"not measured");
  const c=s.consistency||{};
  if(c.ok)h+="<br>Consistency: min "+esc(c.min_mbps)+" / typical "+esc(c.median_mbps)+" / max "+esc(c.max_mbps)+" Mbps · stability "+esc(c.stability_pct)+"%";
  const hc=s.history_consistency||{};
  if(hc.ok)h+="<br>Across your last "+esc(hc.runs)+" runs: "+esc(hc.message);
  const r=s.readiness||{};const names={online_gaming:"Online gaming",video_calls_hd:"Video calls (HD)",streaming_4k:"4K streaming",large_downloads:"Large downloads"};
  h+="<table><tr><th>Ready for</th><th>Verdict</th><th>Decided by</th></tr>";
  for(const k in names){if(r[k])h+="<tr><td>"+names[k]+"</td><td><b>"+esc(r[k].verdict)+"</b></td><td>"+esc(r[k].deciding_number)+"</td></tr>"}
  h+="</table></div>";el.innerHTML=h;
 }catch(e){el.innerHTML=errCard("The speed test couldn't finish ("+((e&&e.message)||"network error")+").","speed")}
}
let monTimer=null;
async function monToggle(on){
 try{
  const r=await jpost("/monitor",{on:on},15000);
  document.getElementById("monmsg").textContent=(r&&r.message)||"";
  if(on){monDraw();clearInterval(monTimer);monTimer=setInterval(monDraw,2000)}
  else{clearInterval(monTimer);monDraw()}
 }catch(e){document.getElementById("monmsg").textContent="Monitor control failed ("+((e&&e.message)||"agent not answering")+")."}
}
async function monDraw(){
 let m;
 try{m=await jget("/monitor",5000,1)}
 catch(e){document.getElementById("monmsg").textContent="Monitor data unavailable — is the console window still open?";return}
 const cv=document.getElementById("monchart");const ctx=cv.getContext("2d");
 ctx.clearRect(0,0,cv.width,cv.height);
 const s=Array.isArray(m&&m.samples)?m.samples:[];
 document.getElementById("monmsg").textContent=(m&&m.monitoring)?("Monitoring… "+s.length+" samples"):("Stopped · "+s.length+" samples");
 if(!s.length)return;
 const vals=[];for(const x of s){if(x.gateway_ms)vals.push(x.gateway_ms);if(x.internet_ms)vals.push(x.internet_ms)}
 const max=Math.max.apply(null,vals.concat([50]))*1.15;
 const X=i=>20+i*(cv.width-40)/Math.max(s.length-1,1);
 const Y=v=>cv.height-20-(v/max)*(cv.height-40);
 ctx.strokeStyle="#e3ece5";ctx.beginPath();ctx.moveTo(20,Y(0));ctx.lineTo(cv.width-20,Y(0));ctx.stroke();
 ctx.fillStyle="#6b7f74";ctx.font="11px sans-serif";ctx.fillText(Math.round(max)+" ms",22,14);
 const line=(key,color)=>{ctx.strokeStyle=color;ctx.lineWidth=2;ctx.beginPath();let started=false;
  s.forEach((x,i)=>{if(x[key]==null){started=false;return}const px=X(i),py=Y(x[key]);started?ctx.lineTo(px,py):ctx.moveTo(px,py);started=true});ctx.stroke()};
 line("gateway_ms","#2e7d5b");line("internet_ms","#b7791f");
 ctx.fillStyle="#b03a2e";
 for(const i of ((m&&m.spike_indexes)||[])){if(s[i]&&s[i].internet_ms){ctx.beginPath();ctx.arc(X(i),Y(s[i].internet_ms),4,0,7);ctx.fill()}}
}
async function dns(){
 const el=document.getElementById("extra");el.innerHTML="Timing DNS resolvers…";
 try{
  const d=await jget("/dns",60000,0);
  let h="<div class='fix'><b>DNS comparison</b><table><tr><th>Resolver</th><th>UDP ms</th><th>DoH ms</th></tr>";
  for(const r of (Array.isArray(d&&d.resolvers)?d.resolvers:[])){h+="<tr><td>"+esc(r.name)+" ("+esc(r.ip)+")</td><td>"+esc(r.udp_ms==null?"—":r.udp_ms)+"</td><td>"+esc(r.doh_ms==null?"—":r.doh_ms)+"</td></tr>"}
  h+="</table>"+(d&&d.fastest?"Fastest: <b>"+esc(d.fastest.name)+"</b> — run the DNS fix to apply it.":"")+"</div>";
  el.innerHTML=h;
 }catch(e){el.innerHTML=errCard("DNS comparison couldn't finish ("+((e&&e.message)||"network error")+").","dns")}
}
async function undo(){
 try{
  const r=await jpost("/undo",{},120000);
  document.getElementById("extra").innerHTML=
   "<div class='fix'>"+((r&&r.ok)?"✓ Undone. ":"✗ ")+esc((r&&r.message)||"")+"</div>";
 }catch(e){
  document.getElementById("extra").innerHTML=errCard("Undo didn't finish ("+((e&&e.message)||"agent not answering")+").","undo");
 }
 loadLog();loadStatus();
}
async function loadLog(){
 const el=document.getElementById("log");
 try{
  const l=await jget("/log",5000,1);
  const entries=Array.isArray(l&&l.entries)?l.entries:[];
  el.textContent=entries.map(e=>e.ts+"  "+(e.ok?"OK  ":"FAIL")+"  "+e.action+"  "+(e.message||"")).join("\\n")||"No actions yet.";
 }catch(e){el.textContent="Log unavailable — the agent isn't answering. Is the black console window still open?"}
}
loadStatus();loadOrigins();loadLog();
</script></body></html>
"""


def direct_mode_banner_lines(cfg):
    """Console banner lines for direct mode at agent start."""
    lines = ["Direct mode: no pairing codes — the agent runs "
             "directly for allowed websites on this PC.",
             "Allowed websites:"]
    for origin in sorted(_all_website_origins(cfg)):
        tag = (" (built-in)" if origin in _BUILTIN_WEBSITE_ORIGINS
               else " (added by you)")
        lines.append("  - " + origin + tag)
    lines.append("Add another website (e.g. your Netlify address) "
                 "in the dashboard under Allowed websites.")
    return lines


def main(argv=None):
    global DRY_RUN
    parser = argparse.ArgumentParser(description="Wi-Fi Auto-Fix Agent (local, own-router only)")
    parser.add_argument("--port", type=int, default=DEFAULT_PORT)
    parser.add_argument("--dry-run", action="store_true",
                        help="Report what fixes would do, change nothing")
    parser.add_argument("--no-browser", action="store_true",
                        help="Do not open the dashboard automatically")
    args = parser.parse_args(argv)
    DRY_RUN = args.dry_run

    def step(msg):
        print("[%s] %s" % (datetime.now().strftime("%H:%M:%S"), msg),
              flush=True)

    step("Wi-Fi Auto-Fix Agent v%s starting…" % VERSION)
    config = load_config()
    step("Config loaded (direct mode — no pairing codes).")
    AgentHandler.config = config
    _t0 = time.time()
    gateway = detect_gateway()
    step("Gateway detected: %s (%d ms)."
         % (gateway or "not detected yet", int((time.time() - _t0) * 1000)))
    server, outcome = start_server(args.port)
    if outcome["action"] == "started":
        step("Server bound on http://%s:%d/." % (HOST, args.port))
    url = "http://%s:%d/" % (HOST, args.port)
    if outcome["action"] == "already_running":
        print("=" * 62)
        print(" Wi-Fi Auto-Fix Agent is already running (v%s) on port %d."
              % (outcome.get("version", "?"), args.port))
        print(" Opening its dashboard: %s" % url)
        print(" Direct mode: it runs for its allowed websites;")
        print(" manage them in its dashboard (Allowed websites).")
        print(" To switch to v%s: close the OLD agent's console window,"
              % VERSION)
        print(" then run run-agent.bat again.")
        print("=" * 62)
        if not args.no_browser:
            try:
                webbrowser.open(url)
            except Exception:
                pass
        return 0
    if outcome["action"] == "port_busy":
        print("=" * 62)
        print(" Port %d is busy, but whatever holds it is not this agent."
              % args.port)
        print(" Close any old agent console windows (and any program using")
        print(" port %d), then run run-agent.bat again." % args.port)
        print("=" * 62)
        return 2
    print("=" * 62)
    print(" Wi-Fi Auto-Fix Agent v%s" % VERSION)
    print(" Dashboard : %s" % url)
    print(" Router    : %s" % (gateway or "not detected yet (connect to Wi-Fi)"))
    for _line in direct_mode_banner_lines(config):
        print(" " + _line)
    print(" API requests from the website are logged below as they")
    print(" arrive (method, path, origin) — if the website says the")
    print(" agent is not answering, check that this window is still open")
    print(" and that request lines appear here when you use the site.")
    if DRY_RUN:
        print(" Mode      : DRY-RUN — fixes will only report, never change")
    print(" Safety    : own router only · credentials stay on this PC ·")
    print("             every change logged · undo available")
    print(" Press Ctrl+C to stop.")
    print("=" * 62)
    log_action("agent_started", True, message="Agent started on %s" % url)
    serve_thread = threading.Thread(target=server.serve_forever, daemon=True)
    serve_thread.start()
    _t0 = time.time()
    ok, detail = startup_self_check(args.port)
    _ms = int((time.time() - _t0) * 1000)
    if ok:
        step("Self-check /status OK in %d ms — %s" % (_ms, detail))
    else:
        print(" Self-check FAILED: %s" % detail)
        print(" The dashboard may not load. Close this window and run")
        print(" run-agent.bat again; if it keeps failing, check that no")
        print(" other program is using port %d." % args.port)
    print("=" * 62)
    if not args.no_browser:
        try:
            webbrowser.open(url)
        except Exception:
            pass
    try:
        while serve_thread.is_alive():
            serve_thread.join(timeout=1.0)
    except KeyboardInterrupt:
        print("\nStopped. Your router settings were left as they are.")
        server.shutdown()
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
