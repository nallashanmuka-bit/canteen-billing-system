"""College Canteen Billing System. Run:  python app.py  ->  http://localhost:8000
Only Python standard library (no pip install needed)."""
import html
import secrets
import sqlite3
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

DB = "canteen.db"
HOST, PORT = "127.0.0.1", 8000   # phones nunchi open cheyali ante HOST = "0.0.0.0"
STAFF_PIN = "1234"               # demo PIN - marchandi
SESSIONS = set()

MENU = [("Idli (2)", 30), ("Masala Dosa", 50), ("Vada (2)", 35), ("Samosa", 15),
        ("Veg Fried Rice", 70), ("Veg Meals", 80), ("Tea", 10), ("Coffee", 15)]


def query(sql, args=()):
    con = sqlite3.connect(DB)
    try:
        with con:
            return con.execute(sql, args).fetchall()
    finally:
        con.close()


def init_db():
    query("CREATE TABLE IF NOT EXISTS menu(id INTEGER PRIMARY KEY, name TEXT, price INTEGER, active INTEGER DEFAULT 1)")
    query("""CREATE TABLE IF NOT EXISTS orders(id INTEGER PRIMARY KEY, student TEXT, total INTEGER,
             status TEXT DEFAULT 'Pending', created TEXT DEFAULT (datetime('now','localtime')))""")
    query("CREATE TABLE IF NOT EXISTS items(order_id INTEGER, name TEXT, price INTEGER, qty INTEGER)")
    if not query("SELECT 1 FROM menu"):
        for name, price in MENU:
            query("INSERT INTO menu(name, price) VALUES(?,?)", (name, price))


def place_order(student, quantities):
    """Prices are always read from the database, never from the browser."""
    chosen = []
    for item_id, name, price in query("SELECT id, name, price FROM menu WHERE active=1"):
        qty = quantities.get(item_id, 0)
        if 0 < qty <= 20:
            chosen.append((name, price, qty))
    if not chosen:
        return None
    con = sqlite3.connect(DB)
    try:
        with con:
            total = sum(p * q for _, p, q in chosen)
            order_id = con.execute("INSERT INTO orders(student, total) VALUES(?,?)", (student, total)).lastrowid
            con.executemany("INSERT INTO items VALUES(?,?,?,?)", [(order_id, *c) for c in chosen])
        return order_id
    finally:
        con.close()


STYLE = """
body{font-family:system-ui,sans-serif;margin:0;background:#fff8f0;color:#222}
nav{background:#c2410c;padding:12px 16px}nav a{color:#fff;margin-right:18px;text-decoration:none;font-weight:600}
main{max-width:720px;margin:auto;padding:16px}
.card{background:#fff;border-radius:10px;padding:12px 16px;margin:10px 0;box-shadow:0 1px 4px #0002}
.row{display:flex;justify-content:space-between;align-items:center;gap:10px}
input{padding:8px;border:1px solid #bbb;border-radius:6px;font-size:16px}input[type=number]{width:64px}
button{background:#c2410c;color:#fff;border:0;border-radius:6px;padding:9px 16px;font-size:15px;cursor:pointer}
table{width:100%;border-collapse:collapse}td,th{padding:6px;border-bottom:1px solid #ddd;text-align:left}
.token{font-size:56px;font-weight:800;text-align:center;color:#c2410c}
@media print{nav,button{display:none}}
"""


def page(title, body, extra_head=""):
    return f"""<!doctype html><html><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">{extra_head}
<title>{title}</title><style>{STYLE}</style></head><body>
<nav><a href="/">Order</a><a href="/counter">Counter</a><a href="/admin">Admin</a></nav>
<main><h2>{title}</h2>{body}</main></body></html>"""


def home():
    rows = "".join(
        f'<div class="card row"><span><b>{html.escape(n)}</b><br>&#8377;{p}</span>'
        f'<input type="number" name="q{i}" min="0" max="20" value="0" data-price="{p}"></div>'
        for i, n, p in query("SELECT id, name, price FROM menu WHERE active=1"))
    return page("Canteen Menu", f"""<form method="post" action="/order">
<input name="student" placeholder="Name / Roll No" required maxlength="40">{rows}
<div class="card row"><b>Total: &#8377;<span id="t">0</span></b><button>Place Order</button></div></form>
<script>
const q=[...document.querySelectorAll('[data-price]')];
const calc=()=>t.textContent=q.reduce((s,e)=>s+e.dataset.price*(+e.value||0),0);
q.forEach(e=>e.oninput=calc);calc();
</script>""")


def bill(order_id):
    found = query("SELECT student, total, status, created FROM orders WHERE id=?", (order_id,))
    if not found:
        return None
    student, total, status, created = found[0]
    rows = "".join(f"<tr><td>{html.escape(n)}</td><td>{q}</td><td>&#8377;{p*q}</td></tr>"
                   for n, p, q in query("SELECT name, price, qty FROM items WHERE order_id=?", (order_id,)))
    refresh = '<meta http-equiv="refresh" content="10">' if status in ("Pending", "Paid") else ""
    return page("Your Bill", f"""<div class="card"><div class="token">Token {order_id}</div>
<p>{html.escape(student)} | {created}<br>Status: <b>{status}</b></p>
<table><tr><th>Item</th><th>Qty</th><th>Amount</th></tr>{rows}
<tr><th colspan="2">Total</th><th>&#8377;{total}</th></tr></table></div>
<button onclick="print()">Print Bill</button>""", refresh)


NEXT = {"Pending": ("Paid", "Mark Paid"), "Paid": ("Ready", "Food Ready"), "Ready": ("Delivered", "Delivered")}


def counter():
    cards = ""
    for oid, student, total, status in query(
            "SELECT id, student, total, status FROM orders WHERE status IN ('Pending','Paid','Ready') ORDER BY id"):
        items = ", ".join(f"{html.escape(n)} x{q}" for n, q in
                          query("SELECT name, qty FROM items WHERE order_id=?", (oid,)))
        new, label = NEXT[status]
        cancel = '<button name="status" value="Cancelled">Cancel</button>' if status == "Pending" else ""
        cards += f"""<div class="card"><b>Token {oid}</b> - {html.escape(student)} - &#8377;{total} - {status}
<p>{items}</p><form method="post" action="/status"><input type="hidden" name="id" value="{oid}">
<button name="status" value="{new}">{label}</button> {cancel}</form></div>"""
    return page("Counter / Kitchen", cards or "<p>No pending orders.</p>",
                '<meta http-equiv="refresh" content="10">')


def admin():
    paid = "status IN ('Paid','Ready','Delivered') AND date(created)=date('now','localtime')"
    count, sales = query(f"SELECT COUNT(*), COALESCE(SUM(total),0) FROM orders WHERE {paid}")[0]
    top = "".join(f"<tr><td>{html.escape(n)}</td><td>{q}</td></tr>" for n, q in query(
        f"SELECT name, SUM(qty) FROM items JOIN orders ON orders.id=order_id WHERE {paid} GROUP BY name ORDER BY 2 DESC"))
    menu = "".join(f"""<form method="post" action="/menu/remove" class="card row">
<span>{html.escape(n)} - &#8377;{p}</span><button name="id" value="{i}">Remove</button></form>"""
                   for i, n, p in query("SELECT id, name, price FROM menu WHERE active=1"))
    return page("Admin", f"""<div class="card"><b>Today:</b> {count} orders, &#8377;{sales} sales
<table><tr><th>Item</th><th>Sold</th></tr>{top}</table></div>
<form method="post" action="/menu/add" class="card"><input name="name" placeholder="Item name" required>
<input type="number" name="price" min="1" placeholder="Price" required> <button>Add Item</button></form>{menu}""")


def login(message=""):
    return page("Staff Login", f"""<p>{message}</p><form method="post" action="/login">
<input type="password" name="pin" placeholder="PIN" required> <button>Login</button></form>""")


class Handler(BaseHTTPRequestHandler):
    def send(self, body, code=200):
        data = body.encode()
        self.send_response(code)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def redirect(self, to, cookie=None):
        self.send_response(303)
        self.send_header("Location", to)
        if cookie:
            self.send_header("Set-Cookie", cookie)
        self.end_headers()

    def is_staff(self):
        c = SimpleCookie(self.headers.get("Cookie", ""))
        return "sid" in c and c["sid"].value in SESSIONS

    def do_GET(self):
        path = urlparse(self.path).path
        if path == "/":
            return self.send(home())
        if path in ("/counter", "/admin"):
            if not self.is_staff():
                return self.send(login())
            return self.send(counter() if path == "/counter" else admin())
        if path.startswith("/bill/") and path[6:].isdecimal():
            result = bill(int(path[6:]))
            if result:
                return self.send(result)
        self.send(page("Not found", ""), 404)

    def do_POST(self):
        try:
            length = int(self.headers.get("Content-Length", 0))
            if not 0 <= length <= 10000:
                raise ValueError
            form = {k: v[0] for k, v in parse_qs(self.rfile.read(length).decode()).items()}
            if self.path == "/order":
                qty = {int(k[1:]): int(v) for k, v in form.items() if k.startswith("q")}
                oid = place_order(form.get("student", "").strip()[:40] or "Guest", qty)
                if oid:
                    return self.redirect(f"/bill/{oid}")
                return self.send(page("No items", '<a href="/">Select at least one item</a>'), 400)
            if self.path == "/login":
                if secrets.compare_digest(form.get("pin", "").encode(), STAFF_PIN.encode()):
                    sid = secrets.token_hex(16)
                    SESSIONS.add(sid)
                    return self.redirect("/counter", f"sid={sid}; HttpOnly; SameSite=Strict; Path=/")
                return self.send(login("Wrong PIN"), 403)
            if not self.is_staff():
                return self.send(login(), 403)
            if self.path == "/status":
                new = form["status"]
                old = {"Paid": "Pending", "Ready": "Paid", "Delivered": "Ready", "Cancelled": "Pending"}[new]
                query("UPDATE orders SET status=? WHERE id=? AND status=?", (new, int(form["id"]), old))
                return self.redirect("/counter")
            if self.path == "/menu/add":
                name, price = form["name"].strip()[:40], int(form["price"])
                if not name or not 0 < price <= 10000:
                    raise ValueError
                query("INSERT INTO menu(name, price) VALUES(?,?)", (name, price))
                return self.redirect("/admin")
            if self.path == "/menu/remove":
                query("UPDATE menu SET active=0 WHERE id=?", (int(form["id"]),))
                return self.redirect("/admin")
            self.send(page("Not found", ""), 404)
        except (ValueError, KeyError, OverflowError):
            self.send(page("Invalid request", '<a href="/">Back</a>'), 400)


if __name__ == "__main__":
    init_db()
    print(f"Open http://localhost:{PORT}   (Staff PIN: {STAFF_PIN})")
    ThreadingHTTPServer((HOST, PORT), Handler).serve_forever()
