#!/usr/bin/env python3
"""
Bismillah Chicken Center — Digital Stamp Card
Standalone, dependency-free Python app (stdlib only).

Customer: opens public URL / QR -> name + phone -> Get Stamp -> request to owner.
Owner:    /owner -> password login (OWNER_PASSWORD env var, server-side only)
          -> sees pending requests live -> Approve (one tap) -> stamp 1/10, 2/10...
Customer card polls and updates live. 10 stamps = 200 grams chicken FREE.
Owner redeems/resets. Customers can never add stamps or see other customers.

Env vars:
  OWNER_PASSWORD  (required for owner login; never sent to the browser)
  SESSION_SECRET  (recommended; random long string for signing owner cookie)
  DB_PATH         (default: ./data.db ; point at a persistent disk in production)
  PORT            (default: 8000; hosting platforms set this)
  HOST            (default: 0.0.0.0)
"""
import hashlib
import hmac
import json
import os
import re
import sqlite3
import threading
import time
from http import cookies
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse, parse_qs

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.environ.get("DB_PATH") or os.path.join(BASE_DIR, "data.db")
OWNER_PASSWORD = os.environ.get("OWNER_PASSWORD", "")
SESSION_SECRET = os.environ.get("SESSION_SECRET") or (
    "dev-only-change-me" if not OWNER_PASSWORD else hashlib.sha256(
        ("bismillah:" + OWNER_PASSWORD).encode()).hexdigest()
)
PORT = int(os.environ.get("PORT", "8000"))
HOST = os.environ.get("HOST", "0.0.0.0")
MAX_STAMPS = 10
SESSION_TTL = 12 * 60 * 60  # 12 hours

_db_lock = threading.Lock()
_rate = {}  # (ip, bucket) -> [timestamps]
_rate_lock = threading.Lock()


def db():
    conn = sqlite3.connect(DB_PATH, timeout=10)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    return conn


def init_db():
    parent = os.path.dirname(os.path.abspath(DB_PATH))
    os.makedirs(parent, exist_ok=True)
    with _db_lock, db() as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS customers (
                phone TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                stamps INTEGER NOT NULL DEFAULT 0,
                pending INTEGER NOT NULL DEFAULT 0,
                requested_at REAL,
                total_redeemed INTEGER NOT NULL DEFAULT 0,
                created_at REAL NOT NULL,
                updated_at REAL NOT NULL
            )""")


def normalize_phone(raw):
    digits = re.sub(r"\D", "", str(raw or ""))
    if len(digits) == 12 and digits.startswith("91"):
        digits = digits[2:]
    if len(digits) == 11 and digits.startswith("0"):
        digits = digits[1:]
    return digits if re.fullmatch(r"[6-9]\d{9}", digits) else None


def clean_name(raw):
    name = re.sub(r"\s+", " ", str(raw or "")).strip()
    return name[:60] if len(name) >= 2 else None


def rate_limited(ip, bucket, limit, window=60):
    now = time.time()
    with _rate_lock:
        hits = [t for t in _rate.get((ip, bucket), []) if now - t < window]
        if len(hits) >= limit:
            _rate[(ip, bucket)] = hits
            return True
        hits.append(now)
        _rate[(ip, bucket)] = hits
        return False


def make_session():
    exp = str(int(time.time()) + SESSION_TTL)
    sig = hmac.new(SESSION_SECRET.encode(), exp.encode(), hashlib.sha256).hexdigest()
    return f"{exp}.{sig}"


def valid_session(value):
    if not value or "." not in value:
        return False
    exp, sig = value.rsplit(".", 1)
    if not exp.isdigit() or int(exp) < time.time():
        return False
    expected = hmac.new(SESSION_SECRET.encode(), exp.encode(), hashlib.sha256).hexdigest()
    return hmac.compare_digest(sig, expected)


def customer_dict(row):
    return {
        "name": row["name"],
        "phone": row["phone"],
        "stamps": row["stamps"],
        "maxStamps": MAX_STAMPS,
        "pending": bool(row["pending"]),
        "rewardReady": row["stamps"] >= MAX_STAMPS,
        "totalRedeemed": row["total_redeemed"],
    }


CUSTOMER_HTML = r"""<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Bismillah Chicken Center — Stamp Card</title>
<style>
*{box-sizing:border-box}body{margin:0;font-family:system-ui,-apple-system,Segoe UI,Roboto,sans-serif;
background:radial-gradient(900px 500px at 50% -10%,#3a0d0d,#0b0b0b 60%);color:#f5ead2;min-height:100vh}
.wrap{max-width:480px;margin:0 auto;padding:28px 18px 40px}
.eyebrow{text-align:center;letter-spacing:.35em;color:#d4af37;font-size:12px;font-weight:700}
h1{text-align:center;font-family:Georgia,serif;font-size:52px;margin:8px 0 0;color:#e8c766}
.sub{text-align:center;letter-spacing:.45em;font-size:13px;color:#e8ddc4;margin:4px 0 18px}
.offer{background:linear-gradient(90deg,#8f0f0f,#d81f1f,#8f0f0f);border-radius:999px;text-align:center;
font-weight:900;padding:14px 10px;font-size:19px;color:#fff;box-shadow:0 10px 30px rgba(216,31,31,.35)}
.card{background:linear-gradient(180deg,#1c1710,#120f0a);border:1px solid #6b5320;border-radius:22px;
padding:20px;margin-top:20px;box-shadow:0 20px 50px rgba(0,0,0,.5)}
label{display:block;font-size:13px;color:#d8c79a;margin:14px 0 6px;font-weight:700}
input{width:100%;padding:15px;border-radius:14px;border:1px solid #6b5320;background:#0d0b08;
color:#fff;font-size:17px;outline:none}input:focus{border-color:#d4af37}
button{width:100%;margin-top:18px;padding:16px;border:0;border-radius:14px;font-size:18px;font-weight:900;
background:linear-gradient(90deg,#b8860b,#e8c766);color:#1a1200;cursor:pointer}
button:disabled{opacity:.55}
.steps{display:grid;grid-template-columns:1fr 1fr 1fr;gap:10px;margin-top:18px}
.step{background:#171208;border:1px solid #4a3a16;border-radius:16px;padding:12px 8px;text-align:center;font-size:13px}
.step b{display:block;color:#e8c766;margin-bottom:4px}
.stamps{display:grid;grid-template-columns:repeat(5,1fr);gap:10px;margin:18px 0}
.stamp{aspect-ratio:1;border-radius:50%;border:2px dashed #6b5320;display:flex;align-items:center;
justify-content:center;font-weight:900;color:#8a7648;background:#0d0b08}
.stamp.on{background:radial-gradient(circle at 35% 30%,#ff6b5e,#b30f0f);border:2px solid #e8c766;color:#fff;
transform:rotate(-8deg)}
.big{text-align:center;font-size:30px;font-weight:900;color:#e8c766}
.msg{text-align:center;min-height:24px;margin-top:14px;color:#ffe9a8;font-weight:700}
.err{color:#ff9a8a}.hidden{display:none}
.foot{text-align:center;color:#9c8a5f;font-size:12px;margin-top:22px}
</style></head><body><div class="wrap">
<div class="eyebrow">✦ FRESH CHICKEN DAILY ✦</div>
<h1>Bismillah</h1><div class="sub">CHICKEN CENTER</div>
<div class="offer">10 STAMPS = 200 GRAMS CHICKEN FREE</div>

<div class="steps">
  <div class="step"><b>Name + Number</b>QR scan chesi enter chey</div>
  <div class="step"><b>Get Stamp</b>Request owner ki velutundi</div>
  <div class="step"><b>Owner Approves</b>Stamp 1/10, 2/10…</div>
</div>

<div class="card" id="formCard">
  <label>Meeru peru / Your name</label>
  <input id="name" autocomplete="name" placeholder="e.g. Ravi">
  <label>Phone number</label>
  <input id="phone" inputmode="numeric" autocomplete="tel" placeholder="10-digit mobile number">
  <button id="getBtn">Get Stamp</button>
  <div class="msg" id="msg"></div>
</div>

<div class="card hidden" id="myCard">
  <div class="big" id="count">0/10</div>
  <div style="text-align:center" id="who"></div>
  <div class="stamps" id="stamps"></div>
  <div class="msg" id="cardMsg"></div>
  <button id="againBtn">Get Stamp</button>
</div>
<div class="foot">Fresh Chicken • Clean Cutting • 10 stamps = 200 grams chicken FREE</div>
</div>
<script>
const $=id=>document.getElementById(id);
let me=JSON.parse(localStorage.getItem('bismillah_me')||'null');
if(me){$('name').value=me.name||'';$('phone').value=me.phone||'';}
function render(c){
  $('formCard').classList.add('hidden');$('myCard').classList.remove('hidden');
  $('count').textContent=c.stamps+'/10';
  $('who').textContent=c.name+' • '+c.phone;
  $('stamps').innerHTML='';
  for(let i=1;i<=10;i++){const d=document.createElement('div');
    d.className='stamp'+(i<=c.stamps?' on':'');d.textContent=i<=c.stamps?'✓':i;$('stamps').appendChild(d);}
  $('cardMsg').textContent=c.rewardReady?'🎉 200 grams chicken FREE ready! Owner ki chupinchandi.':
    c.pending?'Request owner ki vellindi. Waiting for owner approval…':
    c.stamps>0?('Stamp '+c.stamps+'/10 register ayindi. Next time malli Get Stamp tap cheyandi.'):'';
  $('againBtn').disabled=c.pending||c.rewardReady;
  $('againBtn').textContent=c.rewardReady?'Reward Ready 🎉':c.pending?'Waiting for owner…':'Get Stamp';
}
async function poll(){
  if(!me)return;
  try{const r=await fetch('/api/card?phone='+encodeURIComponent(me.phone)+'&name='+encodeURIComponent(me.name));
    if(r.ok)render(await r.json());}catch(e){}
}
async function getStamp(){
  const name=$('name').value.trim(),phone=$('phone').value.trim();
  $('msg').className='msg';$('msg').textContent='Sending…';
  try{
    const r=await fetch('/api/request',{method:'POST',headers:{'Content-Type':'application/json'},
      body:JSON.stringify({name,phone})});
    const data=await r.json();
    if(!r.ok){$('msg').className='msg err';$('msg').textContent=data.error||'Try again';return;}
    me={name:data.name,phone:data.phone};localStorage.setItem('bismillah_me',JSON.stringify(me));
    render(data);
  }catch(e){$('msg').className='msg err';$('msg').textContent='Internet problem. Malli try cheyandi.';}
}
$('getBtn').onclick=getStamp;
$('againBtn').onclick=()=>{$('name').value=me.name;$('phone').value=me.phone;getStamp();};
if(me)poll();
setInterval(poll,3000);
</script></body></html>"""

OWNER_HTML = r"""<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Owner — Bismillah Stamp Card</title>
<style>
*{box-sizing:border-box}body{margin:0;font-family:system-ui,-apple-system,Segoe UI,Roboto,sans-serif;
background:radial-gradient(900px 500px at 50% -10%,#3a0d0d,#0b0b0b 60%);color:#f5ead2;min-height:100vh}
.wrap{max-width:560px;margin:0 auto;padding:28px 18px 40px}
h1{font-family:Georgia,serif;color:#e8c766;text-align:center;margin:6px 0}
.sub{text-align:center;letter-spacing:.3em;font-size:12px;color:#d8c79a}
.card{background:linear-gradient(180deg,#1c1710,#120f0a);border:1px solid #6b5320;border-radius:22px;
padding:20px;margin-top:20px}
input{width:100%;padding:15px;border-radius:14px;border:1px solid #6b5320;background:#0d0b08;color:#fff;font-size:17px}
button{padding:13px 16px;border:0;border-radius:12px;font-weight:900;cursor:pointer;font-size:15px}
.primary{width:100%;margin-top:16px;background:linear-gradient(90deg,#b8860b,#e8c766);color:#1a1200;font-size:17px}
.approve{background:#1e9e4a;color:#fff}.reject{background:#3a3a3a;color:#fff}
.redeem{background:linear-gradient(90deg,#8f0f0f,#d81f1f);color:#fff}
.row{display:flex;justify-content:space-between;align-items:center;gap:10px;padding:14px 0;border-bottom:1px solid #3a2f16}
.row:last-child{border-bottom:0}.name{font-weight:900;font-size:17px}.meta{color:#cbbd93;font-size:13px}
.pill{background:#d81f1f;color:#fff;border-radius:999px;padding:4px 10px;font-weight:900;font-size:13px}
.msg{text-align:center;min-height:22px;margin-top:12px;color:#ffe9a8;font-weight:700}.err{color:#ff9a8a}
.hidden{display:none}h2{color:#e8c766;margin:4px 0 8px}
.stats{display:grid;grid-template-columns:1fr 1fr 1fr;gap:10px;text-align:center}
.stat{background:#171208;border:1px solid #4a3a16;border-radius:16px;padding:14px 6px}
.stat b{display:block;font-size:24px;color:#e8c766}
</style></head><body><div class="wrap">
<div class="sub">BISMILLAH CHICKEN CENTER</div><h1>Owner Mode</h1>
<div class="card" id="loginCard">
  <p>Owner password enter cheyandi.</p>
  <input id="pw" type="password" autocomplete="current-password" placeholder="Owner password">
  <button class="primary" id="loginBtn">Login</button>
  <div class="msg" id="loginMsg"></div>
</div>
<div id="panel" class="hidden">
  <div class="card"><div class="stats">
    <div class="stat"><b id="sCustomers">0</b>Customers</div>
    <div class="stat"><b id="sPending">0</b>Waiting</div>
    <div class="stat"><b id="sFree">0</b>Free 200 grams given</div>
  </div></div>
  <div class="card"><h2>⏳ Stamp requests</h2><div id="pending"></div></div>
  <div class="card"><h2>Customers</h2><div id="customers"></div></div>
  <button class="primary" id="logoutBtn">Logout</button>
</div>
</div>
<script>
const $=id=>document.getElementById(id);
function esc(s){const d=document.createElement('div');d.textContent=s;return d.innerHTML;}
async function api(path,opts){const r=await fetch(path,opts);const d=await r.json().catch(()=>({}));
  if(!r.ok)throw new Error(d.error||'Error');return d;}
async function refresh(){
  try{
    const s=await api('/api/owner/state');
    $('loginCard').classList.add('hidden');$('panel').classList.remove('hidden');
    $('sCustomers').textContent=s.customers.length;
    $('sPending').textContent=s.pending.length;
    $('sFree').textContent=s.customers.reduce((a,c)=>a+c.totalRedeemed,0);
    $('pending').innerHTML=s.pending.length?s.pending.map(c=>
      `<div class="row"><div><div class="name">${esc(c.name)}</div>
       <div class="meta">${esc(c.phone)} • ${c.stamps}/10 → ${c.stamps+1}/10</div></div>
       <div><button class="approve" onclick="act('approve','${c.phone}')">Approve Stamp</button>
       <button class="reject" onclick="act('reject','${c.phone}')">Reject</button></div></div>`).join('')
      :'<p>No requests. Customer Get Stamp tap cheste ikkada kanipistundi.</p>';
    $('customers').innerHTML=s.customers.length?s.customers.map(c=>
      `<div class="row"><div><div class="name">${esc(c.name)} <span class="pill">${c.stamps}/10</span></div>
       <div class="meta">${esc(c.phone)}${c.pending?' • waiting':''}</div></div>
       ${c.rewardReady?`<button class="redeem" onclick="act('redeem','${c.phone}')">Give 200 grams FREE</button>`:''}
       </div>`).join(''):'<p>No customers yet.</p>';
  }catch(e){
    $('panel').classList.add('hidden');$('loginCard').classList.remove('hidden');
  }
}
async function act(action,phone){
  if(action==='redeem'&&!confirm('200 grams chicken FREE ichara? Card reset avtundi.'))return;
  try{await api('/api/owner/'+action,{method:'POST',headers:{'Content-Type':'application/json'},
    body:JSON.stringify({phone})});refresh();}catch(e){alert(e.message);}
}
$('loginBtn').onclick=async()=>{
  $('loginMsg').className='msg';$('loginMsg').textContent='Checking…';
  try{await api('/api/owner/login',{method:'POST',headers:{'Content-Type':'application/json'},
    body:JSON.stringify({password:$('pw').value})});$('pw').value='';refresh();}
  catch(e){$('loginMsg').className='msg err';$('loginMsg').textContent=e.message;}
};
$('pw').addEventListener('keydown',e=>{if(e.key==='Enter')$('loginBtn').click();});
$('logoutBtn').onclick=async()=>{await fetch('/api/owner/logout',{method:'POST'});refresh();};
refresh();setInterval(refresh,3000);
</script></body></html>"""


class Handler(BaseHTTPRequestHandler):
    server_version = "BismillahStamp/1.0"

    def log_message(self, fmt, *args):
        pass

    # ---------- helpers ----------
    def send_json(self, code, obj, extra_headers=None):
        body = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Cache-Control", "no-store")
        for k, v in (extra_headers or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def send_html(self, html):
        body = html.encode()
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def read_json(self):
        length = int(self.headers.get("Content-Length") or 0)
        if length > 10000:
            return {}
        try:
            return json.loads(self.rfile.read(length) or b"{}")
        except Exception:
            return {}

    def client_ip(self):
        fwd = self.headers.get("X-Forwarded-For", "")
        return fwd.split(",")[0].strip() or self.client_address[0]

    def is_owner(self):
        raw = self.headers.get("Cookie", "")
        jar = cookies.SimpleCookie()
        try:
            jar.load(raw)
        except Exception:
            return False
        morsel = jar.get("owner_session")
        return bool(morsel and valid_session(morsel.value))

    def require_owner(self):
        if self.is_owner():
            return True
        self.send_json(401, {"error": "Owner login required"})
        return False

    # ---------- routes ----------
    def do_GET(self):
        parsed = urlparse(self.path)
        path = parsed.path.rstrip("/") or "/"
        if path == "/":
            return self.send_html(CUSTOMER_HTML)
        if path == "/owner":
            return self.send_html(OWNER_HTML)
        if path == "/health":
            return self.send_json(200, {"ok": True})
        if path == "/api/card":
            qs = parse_qs(parsed.query)
            phone = normalize_phone((qs.get("phone") or [""])[0])
            name = clean_name((qs.get("name") or [""])[0])
            if not phone or not name:
                return self.send_json(400, {"error": "Name and valid phone number kavali"})
            with _db_lock, db() as conn:
                row = conn.execute(
                    "SELECT * FROM customers WHERE phone=?", (phone,)).fetchone()
            # Only the matching name+phone can see a card; nobody can list others.
            if not row or row["name"].strip().lower() != name.lower():
                return self.send_json(404, {"error": "Card not found"})
            return self.send_json(200, customer_dict(row))
        if path == "/api/owner/state":
            if not self.require_owner():
                return
            with _db_lock, db() as conn:
                rows = conn.execute(
                    "SELECT * FROM customers ORDER BY pending DESC, updated_at DESC").fetchall()
            customers = [customer_dict(r) for r in rows]
            return self.send_json(200, {
                "customers": customers,
                "pending": [c for c in customers if c["pending"]],
            })
        return self.send_json(404, {"error": "Not found"})

    def do_POST(self):
        path = urlparse(self.path).path.rstrip("/") or "/"
        data = self.read_json()
        now = time.time()

        if path == "/api/request":
            if rate_limited(self.client_ip(), "request", 20):
                return self.send_json(429, {"error": "Too many tries. Konchem wait cheyandi."})
            name = clean_name(data.get("name"))
            phone = normalize_phone(data.get("phone"))
            if not name:
                return self.send_json(400, {"error": "Meeru peru enter cheyandi"})
            if not phone:
                return self.send_json(400, {"error": "Correct 10-digit phone number enter cheyandi"})
            with _db_lock, db() as conn:
                row = conn.execute(
                    "SELECT * FROM customers WHERE phone=?", (phone,)).fetchone()
                if row is None:
                    conn.execute(
                        "INSERT INTO customers(phone,name,stamps,pending,requested_at,"
                        "created_at,updated_at) VALUES(?,?,0,1,?,?,?)",
                        (phone, name, now, now, now))
                elif row["stamps"] >= MAX_STAMPS:
                    pass  # reward ready; no new request until owner redeems
                elif not row["pending"]:
                    # Keep the registered name for an existing number.
                    conn.execute(
                        "UPDATE customers SET pending=1, requested_at=?, updated_at=? "
                        "WHERE phone=?", (now, now, phone))
                row = conn.execute(
                    "SELECT * FROM customers WHERE phone=?", (phone,)).fetchone()
            result = customer_dict(row)
            result["alreadyPending"] = bool(row["pending"])
            return self.send_json(200, result)

        if path == "/api/owner/login":
            if rate_limited(self.client_ip(), "login", 10):
                return self.send_json(429, {"error": "Too many tries. Konchem wait cheyandi."})
            if not OWNER_PASSWORD:
                return self.send_json(503, {
                    "error": "Owner password not set on server (OWNER_PASSWORD env var)"})
            supplied = str(data.get("password") or "")
            if not hmac.compare_digest(supplied, OWNER_PASSWORD):
                return self.send_json(401, {"error": "Wrong password"})
            secure = "; Secure" if self.headers.get("X-Forwarded-Proto") == "https" else ""
            cookie = (f"owner_session={make_session()}; Path=/; HttpOnly; "
                      f"SameSite=Lax; Max-Age={SESSION_TTL}{secure}")
            return self.send_json(200, {"ok": True}, {"Set-Cookie": cookie})

        if path == "/api/owner/logout":
            return self.send_json(200, {"ok": True}, {
                "Set-Cookie": "owner_session=; Path=/; HttpOnly; SameSite=Lax; Max-Age=0"})

        if path in ("/api/owner/approve", "/api/owner/reject", "/api/owner/redeem"):
            if not self.require_owner():
                return
            phone = normalize_phone(data.get("phone"))
            if not phone:
                return self.send_json(400, {"error": "Invalid phone"})
            with _db_lock, db() as conn:
                row = conn.execute(
                    "SELECT * FROM customers WHERE phone=?", (phone,)).fetchone()
                if row is None:
                    return self.send_json(404, {"error": "Customer not found"})
                if path.endswith("/approve"):
                    if not row["pending"]:
                        return self.send_json(409, {"error": "No pending request for this customer"})
                    if row["stamps"] >= MAX_STAMPS:
                        return self.send_json(409, {"error": "Reward already ready. Redeem first."})
                    conn.execute(
                        "UPDATE customers SET stamps=stamps+1, pending=0, "
                        "requested_at=NULL, updated_at=? WHERE phone=?", (now, phone))
                elif path.endswith("/reject"):
                    conn.execute(
                        "UPDATE customers SET pending=0, requested_at=NULL, updated_at=? "
                        "WHERE phone=?", (now, phone))
                else:  # redeem
                    if row["stamps"] < MAX_STAMPS:
                        return self.send_json(409, {"error": "10 stamps inka complete kaledu"})
                    conn.execute(
                        "UPDATE customers SET stamps=0, pending=0, requested_at=NULL, "
                        "total_redeemed=total_redeemed+1, updated_at=? WHERE phone=?",
                        (now, phone))
                row = conn.execute(
                    "SELECT * FROM customers WHERE phone=?", (phone,)).fetchone()
            return self.send_json(200, customer_dict(row))

        return self.send_json(404, {"error": "Not found"})


def main():
    init_db()
    if not OWNER_PASSWORD:
        print("WARNING: OWNER_PASSWORD env var not set — owner login is disabled.")
    server = ThreadingHTTPServer((HOST, PORT), Handler)
    print(f"Bismillah Stamp Card running on http://{HOST}:{PORT}  (db: {DB_PATH})")
    server.serve_forever()


if __name__ == "__main__":
    main()
