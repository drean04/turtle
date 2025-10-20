#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
turtle_strict_address.py
Full fixed script — strict use of created address for all actions & withdrawals.
"""

import os
import sys
import time
import json
import re
import random
import string
import urllib.parse as up
from datetime import datetime
from typing import Optional, Dict, Any, List, Tuple

import requests
from requests.adapters import HTTPAdapter
from eth_account import Account
from colorama import init as Cinit, Fore, Style

# ============= CONFIG =============
SUPABASE_HOST = "zhchzkozkxfxhweljvds.supabase.co"
BASE = f"https://{SUPABASE_HOST}"

SUPABASE_ANON = "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJpc3MiOiJzdXBhYmFzZSIsInJlZiI6InpoY2h6a296a3hmeGh3ZWxqdmRzIiwicm9sZSI6ImFub24iLCJpYXQiOjE3NTkxNTcwOTQsImV4cCI6MjA3NDczMzA5NH0.chmE7L4kEeDNozPPtT4ED5Qyr7M3PV5de_4hQLoSJNU"

# NOTE: use sticky-session username template to get different exit IP per account
PROXY_TEMPLATE = "http://85166215-zone-custom-session-{SESSION}:vm6sQSqF@na.proxys5.net:6200"

DEFAULT_ORIGIN = "https://turtledrop.net"
WALLET_FILE = "wallet.txt"

ENDPOINTS = {
    "users": "/rest/v1/users",
    "create_user": "/rest/v1/users?select=*",
    "invites": "/rest/v1/invites?select=*",
    "get_tasks": "/rest/v1/tasks?select=*&status=eq.active&order=created_at.desc",
    "complete_task": "/rest/v1/task_completions?select=*",
    "withdraw": "/functions/v1/ethereum-withdrawal",
}

MAX_RETRIES = 3
RETRY_DELAY = 2
MAX_IP_TRIES = 8
IP_CHECKERS = [
    "https://api.ipify.org?format=json",
    "https://api.myip.com",
    "https://ipinfo.io/json",
    "https://ifconfig.me/all.json",
]
# ===================================

Cinit(autoreset=True)
Account.enable_unaudited_hdwallet_features()

# ---- Logging helpers ----
def ok(m: str): print(Fore.GREEN + "✅ " + m + Style.RESET_ALL)
def warn(m: str): print(Fore.YELLOW + "⚠ " + m + Style.RESET_ALL)
def err(m: str): print(Fore.RED + "✖ " + m + Style.RESET_ALL)
def info(m: str): print(Fore.CYAN + "• " + m + Style.RESET_ALL)

# ---- Proxy/session helpers ----
def _gen_session_id(n: int = 14) -> str:
    abc = string.ascii_letters + string.digits
    return "".join(random.choice(abc) for _ in range(n))

def build_proxy_for_account(i: int) -> str:
    sid = _gen_session_id()
    return PROXY_TEMPLATE.replace("{SESSION}", sid)

def make_fresh_session(proxy: Optional[str]) -> requests.Session:
    s = requests.Session()
    if proxy:
        s.proxies.update({"http": proxy, "https": proxy})
    s.headers.update({
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AutoWallet/1.0",
        "x-client-info": "supabase-js-web/2.57.4",
        "apikey": SUPABASE_ANON,
        "Authorization": f"Bearer {SUPABASE_ANON}",
        "Content-Type": "application/json",
        "Content-Profile": "public",
        "Accept-Profile": "public",
        "Origin": DEFAULT_ORIGIN,
        "Referer": DEFAULT_ORIGIN + "/",
        "Prefer": "return=representation",
        "Accept-Language": "id-ID,id;q=0.9,en-US;q=0.8,en;q=0.7",
        "Connection": "close",
        "Cache-Control": "no-cache",
        "Pragma": "no-cache",
    })
    adapter = HTTPAdapter(pool_connections=1, pool_maxsize=1, max_retries=0, pool_block=False)
    s.mount("http://", adapter)
    s.mount("https://", adapter)
    s.trust_env = False
    return s

def safe_req(func, *args, **kwargs):
    for i in range(1, MAX_RETRIES + 1):
        try:
            return func(*args, **kwargs)
        except Exception as e:
            warn(f"Attempt {i} failed: {e}")
            time.sleep(RETRY_DELAY)
    raise RuntimeError("request failed after retries")

# ---- JSON tolerant parsing & helpers ----
def parse_json_tolerant(r: requests.Response) -> Optional[dict]:
    ct = (r.headers.get("content-type") or "").lower()
    txt = r.text or ""
    if "json" in ct:
        try:
            return r.json()
        except Exception:
            pass
    if txt:
        try:
            return json.loads(txt)
        except Exception:
            pass
    return None

def extract_id_from_text(text: str) -> Optional[str]:
    if not text:
        return None
    m = re.search(r'"id"\s*:\s*"([0-9a-fA-F-]{36})"', text)
    if m:
        return m.group(1)
    return None

# ---- IP helpers ----
def get_public_ip(session: requests.Session) -> Optional[str]:
    url = random.choice(IP_CHECKERS)
    sep = "&" if "?" in url else "?"
    url = f"{url}{sep}ts={int(time.time()*1000)}"
    try:
        r = safe_req(session.get, url, timeout=15)
        if not r or not getattr(r, "ok", False):
            return None
        j = parse_json_tolerant(r) or {}
        if isinstance(j, dict):
            for k in ("ip", "query", "ip_addr", "ipaddress", "ipAddress"):
                if j.get(k):
                    return str(j.get(k))
        m = re.search(r'(\d{1,3}(?:\.\d{1,3}){3})', r.text or "")
        return m.group(1) if m else None
    except Exception:
        return None

def get_rotated_session_and_ip(i: int, used_ips: set) -> Tuple[requests.Session, Optional[str]]:
    for attempt in range(1, MAX_IP_TRIES + 1):
        proxy = build_proxy_for_account(i)
        s = make_fresh_session(proxy)
        ip = get_public_ip(s)
        info(f"[{i}] Try#{attempt} → IP: {ip or 'unknown'}")
        if ip and ip not in used_ips:
            return s, ip
        try: s.close()
        except: pass
        time.sleep(1.2)
    # fallback: last attempt session
    proxy = build_proxy_for_account(i)
    s = make_fresh_session(proxy)
    ip = get_public_ip(s)
    info(f"[{i}] Final try → IP: {ip or 'unknown'}")
    return s, ip

# ---- API / flow functions ----
def open_referral_landing(session: requests.Session, ref_code: str):
    try:
        session.get(f"{DEFAULT_ORIGIN}/?ref={ref_code}", timeout=15)
    except Exception:
        pass

def create_wallet() -> Tuple[str, str]:
    acct = Account.create()
    priv = acct.key.hex() if isinstance(acct.key, bytes) else acct.key
    return priv, acct.address

def save_wallet(addr: str, priv: str):
    ts = datetime.utcnow().isoformat() + "Z"
    try:
        with open(WALLET_FILE, "a", encoding="utf-8") as f:
            f.write(f"{addr},{priv},{ts}\n")
        ok(f"Wallet saved -> {WALLET_FILE}")
    except Exception as e:
        warn(f"Gagal simpan wallet: {e}")

def lookup_inviter_id_by_ref_code(session: requests.Session, ref_code: str) -> Optional[str]:
    r = safe_req(session.get, BASE + ENDPOINTS["users"], params={
        "select": "id",
        "referral_code": f"eq.{ref_code}",
        "limit": "1"
    }, timeout=30)
    rows = parse_json_tolerant(r)
    if isinstance(rows, list) and rows:
        return rows[0].get("id")
    if isinstance(rows, dict):
        return rows.get("id")
    return None

def create_user_like_curl(session: requests.Session, eth_address: str, ip_for_create: Optional[str]) -> Dict[str, Any]:
    headers = {"Accept": "application/vnd.pgrst.object+json", "Prefer": "return=representation"}
    fingerprint = json.dumps({
        "userAgent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/140.0.0.0 Safari/537.36",
        "screenWidth": 1920, "screenHeight": 1080,
        "timezone": "Asia/Bangkok", "language": "id-ID"
    })
    body = {
        "eth_address": eth_address,
        "lai_invite_balance": 0,
        "lai_task_balance": 0,
        "presale_balance": 0,
        "is_admin": False,
        "status": "active",
        "referral_code": None,
        "ip_address": ip_for_create or "0.0.0.0",
        "fingerprint": fingerprint,
        "last_login_at": datetime.utcnow().isoformat() + "Z",
    }
    r = safe_req(session.post, BASE + ENDPOINTS["create_user"], json=body, headers=headers, timeout=45)
    j = parse_json_tolerant(r)
    return {"status": r.status_code, "json": j, "text": r.text}

def insert_invite(session: requests.Session, inviter_id: str, invitee_eth: str, invitee_ip: str) -> Dict[str, Any]:
    headers = {"Accept": "application/vnd.pgrst.object+json", "Prefer": "return=representation"}
    fingerprint = json.dumps({
        "userAgent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/140.0.0.0 Safari/537.36",
        "screenWidth": 1920, "screenHeight": 1080,
        "timezone": "Asia/Bangkok", "language": "id-ID"
    })
    body = {
        "inviter_id": inviter_id,
        "invitee_eth": invitee_eth,
        "invitee_ip": invitee_ip,
        "invitee_fingerprint": fingerprint
    }
    r = safe_req(session.post, BASE + ENDPOINTS["invites"], json=body, headers=headers, timeout=45)
    j = parse_json_tolerant(r)
    return {"status": r.status_code, "json": j, "text": r.text}

def fetch_tasks(session: requests.Session) -> List[Dict[str, Any]]:
    r = safe_req(session.get, BASE + ENDPOINTS["get_tasks"], timeout=30)
    return parse_json_tolerant(r) or []

def perform_action_url(session: requests.Session, action_url: str) -> bool:
    if not action_url:
        return False
    # skip local "referrals:2" style action urls
    if ":" in action_url and action_url.startswith("http") is False:
        return False
    try:
        r = safe_req(session.get, action_url, timeout=20)
        return bool(r and getattr(r, "ok", False))
    except Exception:
        return False

def complete_task(session: requests.Session, user_id: str, task_id: str) -> bool:
    r = safe_req(session.post, BASE + ENDPOINTS["complete_task"], json={
        "user_id": user_id, "task_id": task_id, "status": "completed"
    }, timeout=45)
    return r.status_code in (200, 201)

def fetch_user_balances(session: requests.Session, user_id: str) -> Dict[str, float]:
    r = safe_req(session.get, BASE + ENDPOINTS["users"], params={
        "select": "lai_invite_balance,lai_task_balance,presale_balance",
        "id": f"eq.{user_id}"
    }, timeout=30)
    j = parse_json_tolerant(r)
    row = j[0] if isinstance(j, list) and j else (j if isinstance(j, dict) else {})
    return {
        "invite": float(row.get("lai_invite_balance") or 0),
        "task": float(row.get("lai_task_balance") or 0),
        "presale": float(row.get("presale_balance") or 0),
    }

def withdraw(session: requests.Session, user_id: str, amount: float, eth_address: str) -> Optional[Dict[str, Any]]:
    # IMPORTANT: withdraw call will be made only if eth_address equals the created addr (checked by caller)
    r = safe_req(session.post, BASE + ENDPOINTS["withdraw"], json={
        "user_id": user_id, "amount": amount, "eth_address": eth_address, "withdrawal_type": "normal"
    }, timeout=60)
    j = parse_json_tolerant(r)
    return j if (j and j.get("success") is True) else None

# ---- Per-account main logic (strict address enforcement) ----
def process_one(session: requests.Session, ref_code: str, idx: int, ip_for_create: Optional[str]):
    if idx == 1:
        open_referral_landing(session, ref_code)

    # create wallet (this is the authoritative address for subsequent actions)
    priv, addr = create_wallet()
    ok(f"[{idx}] Created wallet {addr}")
    # show addr to easily paste into UI for verification
    print(f"Paste di website untuk cek akun ini: {addr}")

    # inviter lookup
    inviter_id = lookup_inviter_id_by_ref_code(session, ref_code)
    if inviter_id:
        info(f"[{idx}] inviter_id={inviter_id}")
    else:
        warn(f"[{idx}] inviter_id tidak ditemukan untuk kode {ref_code}")

    # create user with the created address (ip_for_create used for ip_address field)
    info(f"[{idx}] Create user")
    cu = create_user_like_curl(session, addr, ip_for_create)
    user_id = None
    if cu["status"] in (200, 201):
        if cu["json"] and isinstance(cu["json"], dict):
            user_id = cu["json"].get("id")
            # sanity: if backend returns an eth_address in response, ensure it matches our addr
            returned_eth = cu["json"].get("eth_address")
            if returned_eth and returned_eth.lower() != addr.lower():
                warn(f"[{idx}] WARNING: backend returned different eth_address ({returned_eth}) than created addr ({addr}). Continuing using created addr.")
        if not user_id:
            user_id = extract_id_from_text(cu["text"])
    if not user_id:
        err(f"[{idx}] Create response tidak memberi 'id'. Potongan: {cu['text'][:200]}")
        return
    rc_auto = (cu["json"] or {}).get("referral_code", None)
    ok(f"[{idx}] user_id={user_id} (referral_code auto: {rc_auto})")

    # insert invites (invitee_eth = created addr)
    info(f"[{idx}] Insert invites")
    if inviter_id:
        ins = insert_invite(session, inviter_id, addr, ip_for_create or "0.0.0.0")
        if ins["status"] in (200, 201):
            try:
                status = (ins["json"] or {}).get("status")
                ok(f"[{idx}] Invite row created, status={status}")
            except Exception:
                ok(f"[{idx}] Invite row created")
        else:
            warn(f"[{idx}] Insert invites gagal: {ins['text'][:200]}")
    else:
        warn(f"[{idx}] Lewati insert invites (inviter_id tidak ditemukan)")

    # tasks: pick social tasks first, action_url GET then official completion
    tasks = fetch_tasks(session)
    info(f"[{idx}] Tasks ditemukan: {len(tasks)} (ambil 2)")
    social_tasks = [t for t in tasks if t.get("type") == "social"]
    chosen = social_tasks[:2] if social_tasks else (tasks[:2] if tasks else [])
    done = 0
    for j, t in enumerate(chosen, start=1):
        tid = t.get("id")
        action_url = t.get("action_url") or ""
        if action_url and action_url.startswith("http"):
            # do a GET to action_url to emulate "click"
            _clicked = perform_action_url(session, action_url)
            # we do not rely on _clicked to be True; completion endpoint is authoritative
        info(f"[{idx}] Completing task {j}")
        if tid and complete_task(session, user_id, tid):
            done += 1
            info("• Task complete")
    info(f"[{idx}] Completed {done}/{min(2, len(tasks or []))} tasks")

    # balances & withdraw: enforce withdraw goes to created addr
    bals = fetch_user_balances(session, user_id)
    info(f"[{idx}] Balances -> invite={bals['invite']}, task={bals['task']}, presale={bals['presale']}")

    # prefer to withdraw 5050 if available (5k + 50 social), else fallback rules
    target_amount = None
    if bals["task"] >= 5050:
        target_amount = 5050.0
    else:
        for label, amt in [("invite", bals["invite"]), ("task", bals["task"]), ("presale", bals["presale"])]:
            if (amt or 0) > 0:
                target_amount = float(amt)
                break

    if target_amount and target_amount > 0:
        # strict safety: withdraw only to the created addr
        withdraw_target = addr  # authoritative
        info(f"[{idx}] Withdraw (attempt) amount={target_amount} -> {withdraw_target}")
        res = withdraw(session, user_id, float(target_amount), withdraw_target)
        if res:
            info("• Withdraw Berhasil")
            ok(f"[{idx}] Amount: {target_amount}")
            save_wallet(addr, priv)
        else:
            warn(f"[{idx}] Withdraw gagal atau non-success response")
    else:
        info(f"[{idx}] Tidak ada saldo untuk withdraw")

# ---- Main entrypoint ----
def extract_ref(inp: str) -> str:
    if "ref=" in inp:
        try:
            q = up.parse_qs(up.urlparse(inp).query)
            if "ref" in q and q["ref"]:
                return q["ref"][0]
        except Exception:
            pass
    return inp.strip()

def main():
    info("Starting turtle_strict_address.py")
    ref_in = input("Referral code atau URL dengan ?ref=: ").strip()
    if not ref_in:
        err("Referral kosong."); sys.exit(1)
    ref_code = extract_ref(ref_in)
    info(f"Referral: {ref_code}")

    try:
        n = int(input("Jumlah akun yang mau dibuat/proses (angka): ").strip())
        if n <= 0:
            raise ValueError()
    except Exception:
        err("Input jumlah tidak valid."); sys.exit(1)

    used_ips = set()
    for i in range(1, n + 1):
        info(f"=== Proses akun ke-{i} ===")
        session, ip_used = get_rotated_session_and_ip(i, used_ips)
        print(f"IP: {ip_used or 'unknown'}")
        if ip_used:
            used_ips.add(ip_used)

        try:
            process_one(session, ref_code, i, ip_used)
        finally:
            try:
                session.close()
            except Exception:
                pass
        time.sleep(0.9)

    ok("Selesai.")

if __name__ == "__main__":
    main()
