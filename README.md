# Bismillah Chicken Center — Digital Stamp Card

Standalone web app. Works in **any phone browser** — no Muse, no app install.
Customer scans QR at the counter → enters name + phone → taps **Get Stamp** →
request goes to the owner → owner approves with one tap → stamp registers
**1/10, 2/10 …** under the customer's name → customer card updates live
(polls every 3 seconds). **10 stamps = 200 grams chicken FREE.** Owner taps
**Give 200 grams FREE** to redeem and reset the card.

- Customer page: `/`
- Owner page: `/owner` (password login; password lives only in the server
  environment variable `OWNER_PASSWORD` — never in browser code)
- Customers cannot add stamps, cannot approve, and cannot see other customers.
  A card is visible only with the matching name + phone number.
- Stack: Python 3 standard library only (no pip dependencies) + SQLite.

## Run locally

```bash
cd bismillah-stamp-card
OWNER_PASSWORD='choose-a-strong-password' SESSION_SECRET='long-random-string' python3 server.py
# Customer: http://localhost:8000/    Owner: http://localhost:8000/owner
```

## Test

```bash
python3 tests/test_flow.py
```

Covers: customer request → owner sees pending → approve → 1/10 → second
visit → 2/10 → … → 10/10 reward → redeem/reset, plus security checks
(customer cannot approve/list, wrong password rejected, another person
cannot view a card, double-approve without a request blocked).

## Deploy free (pick ONE)

You need **one free account** — Render is the easiest. No card payment is
needed for the free web service, but free services sleep when idle (first
open after sleep can take ~30–60 seconds) and their disk is **ephemeral**:
the SQLite file can be wiped on redeploy/restart. That is fine for a demo /
first shop trial. For real long-term customer data, add a persistent disk
(Render paid disk) or move storage to a free hosted Postgres/Supabase —
ask before going live with real customers.

### Option A — Render (recommended, free)

1. Create a free account at https://render.com (sign up with GitHub or email).
2. Put this folder in a GitHub repo (or use Render's manual deploy from repo).
3. Render dashboard → **New → Web Service** → connect the repo.
   - Runtime: Python 3 · Build command: *(leave empty)*
   - Start command: `python3 server.py` · Plan: **Free**
   - (Or use the included `render.yaml` Blueprint: New → Blueprint.)
4. Environment variables (Render → service → Environment):
   - `OWNER_PASSWORD` = strong password only the shop owner knows
   - `SESSION_SECRET` = any long random string
   - `DB_PATH` = `/tmp/bismillah-data.db`
   - `PORT` is set by Render automatically — do not set it.
5. Deploy. You get a public URL like `https://bismillah-stamp-card.onrender.com`.
   - Customer link: that URL · Owner link: that URL + `/owner`

### Option B — Railway

1. Free account at https://railway.app (GitHub login; free tier has usage limits).
2. New Project → Deploy from GitHub repo (this folder).
3. Start command: `python3 server.py` (the included `Procfile` also works).
4. Add the same environment variables as above; generate a public domain
   in Settings → Networking.

### Option C — Vercel

Not recommended for this app as-is: Vercel serverless functions don't keep a
long-running server or a writable SQLite file between requests, so stamps
would not persist reliably. Use Render/Railway, or ask for a Vercel +
hosted-database version.

## QR code for the counter

Once the public URL is known:

```bash
python3 -m pip install "qrcode[pil]"   # one time
python3 scripts/make_qr.py https://bismillah-stamp-card.onrender.com
```

This creates `qr.png`. Print it on the counter stand with the text
“Scan cheyandi — 10 stamps = 200 grams chicken FREE”. Customers scan → stamp card
opens in their phone browser. The owner keeps `/owner` open on his phone
(bookmark it; login lasts 12 hours).

## Environment variables

| Variable | Required | Meaning |
|---|---|---|
| `OWNER_PASSWORD` | Yes | Owner login password (server-side only) |
| `SESSION_SECRET` | Recommended | Signs the owner login cookie |
| `DB_PATH` | No | SQLite file path (default `./data.db`) |
| `PORT` / `HOST` | No | Defaults `8000` / `0.0.0.0`; hosts set `PORT` |

If `OWNER_PASSWORD` is not set, owner login is disabled (safe default).

## Notes / limits

- One shop, one owner password. Share the password only with the shop owner.
- Phone number is the customer identity; same number keeps its stamps.
- Requests are rate-limited; duplicate Get Stamp taps don't create extra stamps.
- Owner must approve every stamp — scanning at home gives no stamp.
