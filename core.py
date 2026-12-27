"""Business rules and CSV storage. The LLM never writes data without passing through here."""
import csv, io, os, re, time, uuid
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
import httpx

PKT = timezone(timedelta(hours=5))
KB = (Path(__file__).parent / "kb.md").read_text(encoding="utf-8")
MENU = {c: {"name": n.strip(), "price": int(p.replace(",", ""))} for c, n, p in
        re.findall(r"^\s*([SMBRDK]\d)\s+(.+?)\s{2,}([\d,]+)\b", KB, re.M)}
FEES = {"clifton": 100, "dha": 150, "saddar": 200, "pechs": 250}
TABLES = {1: 2, 2: 2, 3: 2, 4: 4, 5: 4, 6: 4, 7: 4, 8: 6, 9: 6, 10: 10}
FIELDS = {
    "orders": "order_id name email address items quantity total status created_at".split(),
    "reservations": "reservation_id name email date start_time party_size table_no status".split(),
    "complaints": "complaint_id order_id description status created_at".split(),
}
REDIS_URL = os.getenv("KV_REST_API_URL") or os.getenv("UPSTASH_REDIS_REST_URL")
REDIS_TOKEN = os.getenv("KV_REST_API_TOKEN") or os.getenv("UPSTASH_REDIS_REST_TOKEN")
DATA = Path(os.getenv("DATA_DIR") or ("/tmp" if os.getenv("VERCEL") else "data"))

def now():
    return datetime.now(PKT)

def redis(*cmd):
    r = httpx.post(REDIS_URL, json=cmd, headers={"Authorization": f"Bearer {REDIS_TOKEN}"}, timeout=10)
    r.raise_for_status()
    return r.json()["result"]

@contextmanager
def lock():
    """Stops two requests booking the same table at once (Redis only)."""
    if not REDIS_URL:
        yield
        return
    for _ in range(50):
        if redis("SET", "lock", "1", "NX", "EX", 10):
            break
        time.sleep(0.1)
    else:
        raise ValueError("System is busy, please try again.")
    try:
        yield
    finally:
        redis("DEL", "lock")

def load(name):
    path = DATA / f"{name}.csv"
    text = (redis("GET", name) if REDIS_URL else path.read_text("utf-8") if path.exists() else "") or ""
    return list(csv.DictReader(io.StringIO(text)))

def save(name, rows):
    out = io.StringIO()
    w = csv.DictWriter(out, FIELDS[name])
    w.writeheader()
    w.writerows(rows)
    if REDIS_URL:
        redis("SET", name, out.getvalue())
    else:
        DATA.mkdir(parents=True, exist_ok=True)
        (DATA / f"{name}.csv").write_text(out.getvalue(), "utf-8")

def clean(text):
    text = " ".join(str(text).split())
    if not text:
        raise ValueError("A required detail is missing.")
    return "'" + text if text[0] in "=+-@" else text  # CSV formula injection

def email_ok(email):
    if not re.fullmatch(r"[\w.+-]+@[\w-]+(\.[\w-]+)+", email.strip()):
        raise ValueError("Invalid email address.")
    return email.strip().lower()

def opening(day):
    return "14:00" if day.weekday() == 4 else "12:00"

def new_id(prefix):
    return f"{prefix}-{uuid.uuid4().hex[:8].upper()}"

def quote(name, email, address, area, items):
    """items: [{code, qty}]. Prices always come from the knowledge base."""
    t = now()
    if not opening(t) <= t.strftime("%H:%M") <= "22:15":
        raise ValueError(f"Delivery orders are accepted {opening(t)} to 22:15 today.")
    fee = FEES.get(area.strip().lower())
    if fee is None:
        raise ValueError("We deliver only to Clifton, DHA, Saddar and PECHS.")
    qty = {}
    for i in items:
        code, n = str(i["code"]).upper(), int(i["qty"])
        if code not in MENU:
            raise ValueError(f"{code} is not on the menu.")
        if n < 1:
            raise ValueError("Quantity must be at least 1.")
        qty[code] = qty.get(code, 0) + n
    if any(n > 20 for n in qty.values()):
        raise ValueError("Maximum 20 of one item. Ask the manager for larger orders.")
    subtotal = sum(MENU[c]["price"] * n for c, n in qty.items())
    if subtotal < 800:
        raise ValueError(f"Minimum order is Rs 800; current items are Rs {subtotal}.")
    return {"name": clean(name), "email": email_ok(email), "address": clean(address), "area": area.strip(),
            "items": [{"code": c, "qty": n, **MENU[c]} for c, n in qty.items()],
            "fee": fee, "total": subtotal + fee}

def place_order(d):
    q = quote(d["name"], d["email"], d["address"], d["area"], d["items"])
    row = {"order_id": new_id("ORD"), "name": q["name"], "email": q["email"],
           "address": f"{q['address']}, {q['area']}",
           "items": "; ".join(f"{i['name']} x{i['qty']}" for i in q["items"]),
           "quantity": sum(i["qty"] for i in q["items"]), "total": q["total"],
           "status": "confirmed", "created_at": now().isoformat(timespec="seconds")}
    with lock():
        save("orders", load("orders") + [row])
    return row

def book(name, email, date, start_time, party_size):
    try:
        start = datetime.strptime(f"{date} {start_time}", "%Y-%m-%d %H:%M").replace(tzinfo=PKT)
    except ValueError:
        raise ValueError("Use date YYYY-MM-DD and 24-hour time HH:MM.")
    if start <= now():
        raise ValueError("That time has already passed.")
    if (start.date() - now().date()).days > 30:
        raise ValueError("Bookings open up to 30 days ahead.")
    if not opening(start) <= start.strftime("%H:%M") <= "21:30":
        raise ValueError(f"On that day bookings start between {opening(start)} and 21:30.")
    if not 1 <= party_size <= 10:
        raise ValueError("Party size must be 1 to 10. Larger groups should contact the manager.")
    with lock():
        rows = load("reservations")
        def free(at):
            for table, seats in sorted(TABLES.items(), key=lambda x: (x[1], x[0])):
                if seats >= party_size and not any(
                        r["table_no"] == str(table) and r["date"] == date and r["status"] == "confirmed" and
                        abs((at - datetime.fromisoformat(f"{date}T{r['start_time']}+05:00")).total_seconds()) < 5400
                        for r in rows):
                    return table
        table = free(start)
        if table is None:
            slots = [start.replace(hour=h, minute=m) for h in range(12, 22) for m in (0, 30)]
            near = sorted((s for s in slots if now() < s and opening(s) <= s.strftime("%H:%M") <= "21:30" and free(s)),
                          key=lambda s: abs(s - start))[:3]
            raise ValueError("No table free then. Try: " + (", ".join(s.strftime("%H:%M") for s in near) or "another date"))
        row = {"reservation_id": new_id("RES"), "name": clean(name), "email": email_ok(email), "date": date,
               "start_time": start.strftime("%H:%M"), "party_size": party_size, "table_no": table, "status": "confirmed"}
        save("reservations", rows + [row])
    return row

def find_order(order_id, email=None):
    for r in load("orders"):
        if r["order_id"] == order_id.strip().upper() and (email is None or r["email"] == email.strip().lower()):
            return r
    raise ValueError("No matching order found. Please check the details.")

def complain(order_id, description):
    order = find_order(order_id)
    if now() - datetime.fromisoformat(order["created_at"]) > timedelta(hours=24):
        raise ValueError("Complaints are accepted within 24 hours. Please contact the manager.")
    row = {"complaint_id": new_id("CMP"), "order_id": order["order_id"], "description": clean(description),
           "status": "open", "created_at": now().isoformat(timespec="seconds")}
    with lock():
        save("complaints", load("complaints") + [row])
    return row

def cancel(order_id, email):
    with lock():
        rows, order = load("orders"), find_order(order_id, email)
        if order["status"] != "confirmed" or now() - datetime.fromisoformat(order["created_at"]) > timedelta(minutes=5):
            raise ValueError("Orders can be cancelled only within 5 minutes of confirmation.")
        for r in rows:
            if r["order_id"] == order["order_id"]:
                r["status"] = "cancelled"
        save("orders", rows)
    return {**order, "status": "cancelled"}
