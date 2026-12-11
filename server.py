"""Mann Ki Pasand Ka Khana - Restaurant Management System (backend).
Pure Python 3 (standard library only): http.server + sqlite3. Run: python server.py"""
import json, sqlite3, secrets, os, re, hmac,hashlib
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler
from urllib.parse import urlparse, parse_qs
from datetime import datetime, timedelta

BASE = os.path.dirname(os.path.abspath(__file__))
DB = os.path.join(BASE, 'restaurant.db')
 # Load this project's .env with the standard library (no extra dependency).
# Already-defined Windows environment variables take precedence.
_env_file = os.path.join(BASE, '.env')
try:
    with open(_env_file, 'r', encoding='utf-8-sig') as _env:
        for _line in _env:
            _line = _line.strip()
            if not _line or _line.startswith('#'):
                continue
            if _line.startswith('export '):
                _line = _line[7:].strip()
            if '=' not in _line:
                continue
            _key, _value = _line.split('=', 1)
            _key, _value = _key.strip(), _value.strip()
            if len(_value) >= 2 and _value[0] == _value[-1] and _value[0] in ('"', "'"):
                _value = _value[1:-1]
            if _key:
                os.environ.setdefault(_key, _value)
except FileNotFoundError:
    pass
ADMIN_USERNAME = os.environ.get('ADMIN_USERNAME', 'admin').strip()
ADMIN_PASSWORD_HASH = os.environ.get('ADMIN_PASSWORD_HASH', '').strip()
def verify_admin_password(password):
    try:
        scheme, iterations, salt, expected = ADMIN_PASSWORD_HASH.split('$', 3)
        if scheme != 'pbkdf2_sha256':
            return False

        actual = hashlib.pbkdf2_hmac(
            'sha256',
            password.encode(),
            salt.encode(),
            int(iterations)
        ).hex()

        return hmac.compare_digest(actual, expected)
    except (ValueError, TypeError):
        return False
RAZORPAY_KEY_ID = os.environ.get('RAZORPAY_KEY_ID', '').strip()
RAZORPAY_KEY_SECRET = os.environ.get('RAZORPAY_KEY_SECRET', '').strip()

def razorpay_client():
    if not RAZORPAY_KEY_ID or not RAZORPAY_KEY_SECRET:
        return None
    try:
        import razorpay
        return razorpay.Client(auth=(RAZORPAY_KEY_ID, RAZORPAY_KEY_SECRET))
    except ImportError:
        return None
TOKENS = set()
NOW = lambda: datetime.now().strftime('%Y-%m-%d %H:%M:%S')

def db():
    c = sqlite3.connect(DB); c.row_factory = sqlite3.Row; return c

def init():
    c = db()
    c.executescript('''
    CREATE TABLE IF NOT EXISTS foods(id INTEGER PRIMARY KEY AUTOINCREMENT,name TEXT,description TEXT,price REAL,category TEXT,emoji TEXT,image TEXT);
    CREATE TABLE IF NOT EXISTS customers(id INTEGER PRIMARY KEY AUTOINCREMENT,name TEXT,phone TEXT UNIQUE,address TEXT);
    CREATE TABLE IF NOT EXISTS orders(id INTEGER PRIMARY KEY AUTOINCREMENT,customer_id INTEGER,total REAL,status TEXT DEFAULT 'Pending',created_at TEXT, payment_method TEXT DEFAULT 'COD', payment_status TEXT DEFAULT 'Pending', razorpay_order_id TEXT, razorpay_payment_id TEXT);
    CREATE TABLE IF NOT EXISTS order_items(id INTEGER PRIMARY KEY AUTOINCREMENT,order_id INTEGER,food_name TEXT,price REAL,qty INTEGER);
    CREATE TABLE IF NOT EXISTS reviews(id INTEGER PRIMARY KEY AUTOINCREMENT,name TEXT,rating INTEGER,comment TEXT,created_at TEXT);''')
    # Safe schema upgrades for databases created by an earlier project version.
    cols = {r['name'] for r in c.execute('PRAGMA table_info(orders)')}
    for name, decl in [('payment_method', "TEXT DEFAULT 'COD'"), ('payment_status', "TEXT DEFAULT 'Pending'"), ('razorpay_order_id', 'TEXT'), ('razorpay_payment_id', 'TEXT')]:
        if name not in cols: c.execute(f'ALTER TABLE orders ADD COLUMN {name} {decl}')
    if not c.execute('SELECT 1 FROM foods').fetchone():
        foods = [
         ('Paneer Butter Masala','Soft paneer cubes in a rich, creamy tomato-butter gravy.',220,'Main Course','🍛'),
         ('Dal Bafla Thali','Madhya Pradesh special: baked bafla, ghee, dal and churma.',260,'Main Course','🍲'),
         ('Veg Biryani','Fragrant basmati rice cooked with vegetables and whole spices.',190,'Main Course','🍚'),
         ('Butter Naan','Fluffy tandoor-baked bread brushed with butter.',45,'Breads','🫓'),
         ('Masala Dosa','Crispy dosa stuffed with spiced potato, served with sambar.',120,'South Indian','🥞'),
         ('Samosa (2 pcs)','Golden crispy pastry filled with spicy potato and peas.',40,'Starters','🥟'),
         ('Paneer Tikka','Smoky grilled paneer marinated in yogurt and spices.',210,'Starters','🍢'),
         ('Chole Bhature','Spicy chickpea curry with two fluffy fried bhature.',140,'Main Course','🍽️'),
         ('Veg Burger','Crunchy veg patty, fresh veggies and cheese in a toasted bun.',99,'Fast Food','🍔'),
         ('Margherita Pizza','Thin crust, rich tomato sauce and melted mozzarella.',249,'Fast Food','🍕'),
         ('Gulab Jamun (2 pcs)','Warm milk-solid dumplings soaked in sugar syrup.',60,'Desserts','🍮'),
         ('Masala Chai','Freshly brewed Indian tea with ginger and cardamom.',25,'Beverages','☕'),
         ('Mango Lassi','Thick, chilled yogurt drink blended with sweet mango.',70,'Beverages','🥭')]
        c.executemany('INSERT INTO foods(name,description,price,category,emoji,image) VALUES(?,?,?,?,?,"")', foods)
        c.executemany('INSERT INTO reviews(name,rating,comment,created_at) VALUES(?,?,?,?)', [
         ('Riya Sharma',5,'Dal Bafla was authentic and delicious. Loved the ambience!',NOW()),
         ('Amit Verma',4,'Quick delivery and the paneer tikka was great.',NOW()),
         ('Neha Jain',5,'Best masala chai in town. Will order again!',NOW())])
    c.commit(); c.close()

def order_items(c, oid):
    return [dict(r) for r in c.execute('SELECT food_name,price,qty FROM order_items WHERE order_id=?', (oid,))]

def report(period):
    days = {'daily': 1, 'weekly': 7, 'monthly': 30}.get(period, 1)
    start = (datetime.now() - timedelta(days=days - 1)).strftime('%Y-%m-%d')
    c = db()
    rows = c.execute("""SELECT o.*,c.name cname,c.phone FROM orders o JOIN customers c ON c.id=o.customer_id
        WHERE substr(o.created_at,1,10)>=? AND o.status!='Cancelled' AND (o.payment_status='Paid' OR (o.payment_method='COD' AND o.status='Delivered')) ORDER BY o.id DESC""", (start,)).fetchall()
    orders = []
    per = {(datetime.now() - timedelta(days=days - 1 - i)).strftime('%Y-%m-%d'): 0 for i in range(days)}
    for r in rows:
        o = dict(r); o['items'] = order_items(c, o['id']); orders.append(o)
        per[o['created_at'][:10]] = per.get(o['created_at'][:10], 0) + o['total']
    c.close()
    rev = sum(o['total'] for o in orders)
    return {'period': period, 'revenue': rev, 'count': len(orders),
            'avg': round(rev / len(orders), 2) if orders else 0,
            'chart': [{'day': d, 'revenue': v} for d, v in per.items()], 'orders': orders}

def create_order_record(c, d, method):
    name = (d.get('name') or '').strip(); phone = (d.get('phone') or '').strip()
    addr = (d.get('address') or '').strip(); items = d.get('items') or []
    if not name or not re.fullmatch(r'\d{10}', phone) or not addr or not items:
        raise ValueError('Enter name, 10-digit phone, address and at least one item')
    lines, total = [], 0
    for it in items:
        f = c.execute('SELECT * FROM foods WHERE id=?', (it.get('id'),)).fetchone()
        qty = max(1, min(int(it.get('qty', 1)), 50))
        if f: lines.append((f['name'], f['price'], qty)); total += f['price'] * qty
    if not lines: raise ValueError('Invalid items')
    c.execute('INSERT INTO customers(name,phone,address) VALUES(?,?,?) ON CONFLICT(phone) DO UPDATE SET name=excluded.name,address=excluded.address', (name, phone, addr))
    cid = c.execute('SELECT id FROM customers WHERE phone=?', (phone,)).fetchone()['id']
    oid = c.execute('INSERT INTO orders(customer_id,total,status,created_at,payment_method,payment_status) VALUES(?,?,?,?,?,?)',
                    (cid, total, 'Pending', NOW(), method, 'Pending')).lastrowid
    c.executemany('INSERT INTO order_items(order_id,food_name,price,qty) VALUES(?,?,?,?)', [(oid,) + line for line in lines])
    return oid, round(total, 2)

class H(BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def send(self, data, code=200, ctype='application/json'):
        b = data if isinstance(data, bytes) else json.dumps(data).encode()
        self.send_response(code); self.send_header('Content-Type', ctype)
        self.send_header('Content-Length', str(len(b))); self.end_headers(); self.wfile.write(b)
    def body(self):
        n = int(self.headers.get('Content-Length', 0))
        return json.loads(self.rfile.read(n) or b'{}')
    def is_admin(self): return self.headers.get('X-Token') in TOKENS
    def do_GET(self): self.route('GET')
    def do_POST(self): self.route('POST')
    def do_PUT(self): self.route('PUT')
    def do_DELETE(self): self.route('DELETE')

    def route(self, m):
        u = urlparse(self.path); p = u.path; q = parse_qs(u.query)
        try:
            if p.startswith('/api/'): return self.api(m, p, q)
            if p == '/robots.txt':
                with open(os.path.join(BASE, 'static', 'robots.txt'), 'rb') as fh:
                    return self.send(fh.read(), 200, 'text/plain; charset=utf-8')
            f = {'/': 'index.html', '/admin': 'admin.html'}.get(p)
            if not f: return self.send({'error': 'Not found'}, 404)
            with open(os.path.join(BASE, 'static', f), 'rb') as fh:
                self.send(fh.read(), 200, 'text/html; charset=utf-8')
        except Exception as e:
            self.send({'error': str(e)}, 500)

    def api(self, m, p, q):
        c = db()
        try:
            # ---------- public ----------
            if p == '/api/foods' and m == 'GET':
                return self.send([dict(r) for r in c.execute('SELECT * FROM foods ORDER BY category,name')])
            if p == '/api/reviews' and m == 'GET':
                return self.send([dict(r) for r in c.execute('SELECT * FROM reviews ORDER BY id DESC')])
            if p == '/api/reviews' and m == 'POST':
                d = self.body(); name = (d.get('name') or '').strip()[:50]; rating = int(d.get('rating', 0))
                if not name or not 1 <= rating <= 5: return self.send({'error': 'Name and rating (1-5) required'}, 400)
                c.execute('INSERT INTO reviews(name,rating,comment,created_at) VALUES(?,?,?,?)',
                          (name, rating, (d.get('comment') or '').strip()[:500], NOW())); c.commit()
                return self.send({'ok': True})
            if p == '/api/orders' and m == 'POST':
                d = self.body(); method = (d.get('payment_method') or 'COD').upper()
                if method != 'COD': return self.send({'error': 'Use Razorpay checkout for online payments'}, 400)
                try: oid, total = create_order_record(c, d, 'COD')
                except (ValueError, TypeError) as e: return self.send({'error': str(e)}, 400)
                c.execute("UPDATE orders SET payment_status='Pay on delivery' WHERE id=?", (oid,)); c.commit()
                return self.send({'ok': True, 'order_id': oid, 'total': total, 'payment_method': 'COD'})
            if p == '/api/payments/create-order' and m == 'POST':
                client = razorpay_client()
                if not client:
                    return self.send({'error': 'Razorpay is not configured. Install requirements and set RAZORPAY_KEY_ID and RAZORPAY_KEY_SECRET.'}, 503)
                d = self.body()
                try: oid, total = create_order_record(c, d, 'RAZORPAY')
                except (ValueError, TypeError) as e: return self.send({'error': str(e)}, 400)
                try:
                    rz_order = client.order.create(data={'amount': int(round(total * 100)), 'currency': 'INR', 'receipt': f'mkp_{oid}'})
                    c.execute('UPDATE orders SET razorpay_order_id=? WHERE id=?', (rz_order['id'], oid)); c.commit()
                    return self.send({'ok': True, 'order_id': oid, 'razorpay_order_id': rz_order['id'], 'amount': rz_order['amount'], 'currency': 'INR', 'key_id': RAZORPAY_KEY_ID, 'name': d.get('name','')})
                except Exception as e:
                    c.execute("UPDATE orders SET payment_status='Gateway Error' WHERE id=?", (oid,)); c.commit()
                    return self.send({'error': 'Could not create Razorpay order. Check API keys and try again.'}, 502)
            if p == '/api/payments/verify' and m == 'POST':
                d = self.body(); local_id = d.get('order_id'); client = razorpay_client()
                if not client: return self.send({'error': 'Razorpay is not configured'}, 503)
                row = c.execute("SELECT * FROM orders WHERE id=? AND payment_method='RAZORPAY'", (local_id,)).fetchone()
                if not row or not row['razorpay_order_id']: return self.send({'error': 'Order not found'}, 404)
                params = {'razorpay_order_id': d.get('razorpay_order_id',''), 'razorpay_payment_id': d.get('razorpay_payment_id',''), 'razorpay_signature': d.get('razorpay_signature','')}
                if params['razorpay_order_id'] != row['razorpay_order_id']:
                    return self.send({'error': 'Payment order mismatch'}, 400)
                try:
                    client.utility.verify_payment_signature(params)
                    payment = client.payment.fetch(params['razorpay_payment_id'])
                    if payment.get('order_id') != row['razorpay_order_id'] or payment.get('status') != 'captured' or int(payment.get('amount', -1)) != int(round(float(row['total']) * 100)):
                        return self.send({'error': 'Payment is not captured yet. Please contact the restaurant if money was deducted.'}, 400)
                    c.execute("UPDATE orders SET payment_status='Paid',razorpay_payment_id=? WHERE id=?", (params['razorpay_payment_id'], local_id)); c.commit()
                    return self.send({'ok': True, 'order_id': int(local_id), 'payment_status': 'Paid'})
                except Exception:
                    return self.send({'error': 'Payment verification failed. Do not retry payment until you check your Razorpay dashboard.'}, 400)
            if p == '/api/admin/login' and m == 'POST':
                d = self.body()
                if d.get('username') == ADMIN_USERNAME and verify_admin_password(d.get('password', '')):
                    t = secrets.token_hex(16); TOKENS.add(t); return self.send({'token': t})
                return self.send({'error': 'Invalid username or password'}, 401)
            # ---------- admin ----------
            if not p.startswith('/api/admin/'): return self.send({'error': 'Not found'}, 404)
            if not self.is_admin(): return self.send({'error': 'Unauthorized'}, 401)
            if p == '/api/admin/report': return self.send(report(q.get('period', ['daily'])[0]))
            if p == '/api/admin/orders' and m == 'GET':
                out = []
                for r in c.execute('SELECT o.*,c.name cname,c.phone,c.address FROM orders o JOIN customers c ON c.id=o.customer_id ORDER BY o.id DESC'):
                    o = dict(r); o['items'] = order_items(c, o['id']); out.append(o)
                return self.send(out)
            mo = re.fullmatch(r'/api/admin/orders/(\d+)', p)
            if mo and m == 'PUT':
                s = self.body().get('status')
                if s not in ('Pending', 'Preparing', 'Out for Delivery', 'Delivered', 'Cancelled'): return self.send({'error': 'Bad status'}, 400)
                c.execute('UPDATE orders SET status=?, payment_status=CASE WHEN payment_method=\'COD\' AND ?=\'Delivered\' THEN \'Paid\' ELSE payment_status END WHERE id=?', (s, s, mo.group(1))); c.commit(); return self.send({'ok': True})
            if p == '/api/admin/foods' and m == 'POST':
                d = self.body()
                c.execute('INSERT INTO foods(name,description,price,category,emoji,image) VALUES(?,?,?,?,?,?)',
                          (d['name'], d.get('description', ''), float(d['price']), d.get('category') or 'Main Course', d.get('emoji') or '🍽️', d.get('image', ''))); c.commit()
                return self.send({'ok': True})
            mf = re.fullmatch(r'/api/admin/foods/(\d+)', p)
            if mf and m == 'PUT':
                d = self.body()
                c.execute('UPDATE foods SET name=?,description=?,price=?,category=?,emoji=?,image=? WHERE id=?',
                          (d['name'], d.get('description', ''), float(d['price']), d.get('category') or 'Main Course', d.get('emoji') or '🍽️', d.get('image', ''), mf.group(1))); c.commit()
                return self.send({'ok': True})
            if mf and m == 'DELETE':
                c.execute('DELETE FROM foods WHERE id=?', (mf.group(1),)); c.commit(); return self.send({'ok': True})
            if p == '/api/admin/customers' and m == 'GET':
                out = []
                for r in c.execute('SELECT * FROM customers ORDER BY id DESC'):
                    cu = dict(r); os_ = c.execute('SELECT * FROM orders WHERE customer_id=? ORDER BY id DESC', (cu['id'],)).fetchall()
                    cu['orders'] = [dict(o, items=order_items(c, o['id'])) for o in os_]
                    cu['spent'] = sum(o['total'] for o in os_ if o['status'] != 'Cancelled'); out.append(cu)
                return self.send(out)
            if p == '/api/admin/reviews' and m == 'DELETE':
                c.execute('DELETE FROM reviews WHERE id=?', (q['id'][0],)); c.commit(); return self.send({'ok': True})
            self.send({'error': 'Not found'}, 404)
        finally:
            c.close()


if __name__ == '__main__':
    init()
    port = int(os.environ.get('PORT', 8000))
    print(f'Mann Ki Pasand Ka Khana running on port {port}')
    server = ThreadingHTTPServer(('0.0.0.0', port), H)
    server.serve_forever()
