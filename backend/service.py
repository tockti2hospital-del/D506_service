"""D506 request service. Uses the user's existing six d506svc_* MySQL tables."""
import hashlib
import hmac
import json
import os
import re
import secrets
import threading
import time
from collections import OrderedDict, deque
from contextlib import contextmanager
from datetime import date, datetime, timedelta, timezone
from functools import wraps
from pathlib import Path
from urllib.parse import urlsplit

import pymysql
from flask import Flask, g, jsonify, render_template, request, session
from itsdangerous import BadSignature, URLSafeTimedSerializer
from werkzeug.exceptions import HTTPException
from deployment import web_origin

ROOT = Path(__file__).resolve().parent
UTC = timezone.utc
THAI = timezone(timedelta(hours=7))
PUBLIC_ROUTES = {'/api/public/bootstrap': 'GET', '/api/facilities': 'GET',
                 '/api/requests': 'POST', '/api/track': 'POST'}
PUBLIC_TOKEN_TTL = 3600
STATUSES = ('new', 'prov', 'waitit', 'it', 'more', 'done', 'cancel')
TYPES = ('new_account', 'change_name', 'change_phone', 'change_email')
TRANSITIONS = {
    'new': {'prov': ('province',), 'more': ('province',), 'cancel': ('province',)},
    'prov': {'waitit': ('province',), 'more': ('province',), 'done': ('province',), 'cancel': ('province',)},
    'waitit': {'it': ('it',), 'more': ('it',), 'cancel': ('province',)},
    'it': {'done': ('it',), 'more': ('it',), 'cancel': ('province',)},
    'more': {'prov': ('province',), 'it': ('it',), 'cancel': ('province',)},
    'done': {}, 'cancel': {},
}


def password_hash(password):
    salt = secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac('sha256', password.encode(), salt.encode(), 600000).hex()
    return f'pbkdf2_sha256$600000${salt}${digest}'


def password_matches(stored, password):
    try:
        algorithm, rounds, salt, expected = stored.split('$')
        if algorithm != 'pbkdf2_sha256' or not 100000 <= int(rounds) <= 2000000:
            return False
        actual = hashlib.pbkdf2_hmac('sha256', password.encode(), salt.encode(), int(rounds)).hex()
        return hmac.compare_digest(actual, expected)
    except (ValueError, TypeError, AttributeError):
        return False


def valid_citizen_id(value):
    return bool(re.fullmatch(r'[1-9][0-9]{12}', value)) and len(set(value)) > 1 and (
        (11 - sum(int(n) * (13 - i) for i, n in enumerate(value[:12])) % 11) % 10 == int(value[-1])
    )


def now_utc():
    return datetime.now(UTC).replace(tzinfo=None, microsecond=0)


def workday_deadline(start, days, holidays=()):
    current = start.replace(tzinfo=UTC).astimezone(THAI)
    left = days
    while left:
        current += timedelta(days=1)
        if current.weekday() < 5 and current.date().isoformat() not in holidays:
            left -= 1
    return current.astimezone(UTC).replace(tzinfo=None)


def serialize(value):
    if isinstance(value, datetime):
        return value.replace(tzinfo=UTC).isoformat().replace('+00:00', 'Z')
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, dict):
        return {k: serialize(v) for k, v in value.items()}
    if isinstance(value, (tuple, list)):
        return [serialize(v) for v in value]
    return value


def load_settings():
    path = Path(os.environ.get('D506_CONFIG', ROOT / 'instance' / 'config.json'))
    if not path.is_file():
        raise RuntimeError('Run configure.py to configure the database first.')
    return json.loads(path.read_text(encoding='utf-8'))


def mysql_connection(settings):
    return pymysql.connect(**settings['database'], charset='utf8mb4', autocommit=False,
                           cursorclass=pymysql.cursors.DictCursor, connect_timeout=5,
                           read_timeout=15, write_timeout=15, init_command="SET time_zone = '+00:00'")


class ApiError(Exception):
    def __init__(self, message, status=400):
        self.message, self.status = message, status


class RateLimiter:
    def __init__(self):
        self.entries, self.lock = OrderedDict(), threading.Lock()

    def allow(self, key, limit, seconds):
        now = time.monotonic()
        with self.lock:
            values = self.entries.setdefault(key, deque())
            self.entries.move_to_end(key)
            while values and values[0] <= now - seconds:
                values.popleft()
            allowed = len(values) < limit
            if allowed:
                values.append(now)
            while len(self.entries) > 4096:
                self.entries.popitem(last=False)
            return allowed


def create_app(settings=None, connection_factory=None):
    cfg = settings if settings is not None else load_settings()
    if len(cfg.get('secret_key', '')) < 32:
        raise RuntimeError('A private random secret_key is required.')
    app = Flask(__name__)
    app.json.ensure_ascii = False
    app.config.update(SECRET_KEY=cfg['secret_key'], MAX_CONTENT_LENGTH=16384,
                      SESSION_COOKIE_NAME='d506_session', SESSION_COOKIE_HTTPONLY=True,
                      SESSION_COOKIE_SAMESITE='Lax', SESSION_COOKIE_SECURE=cfg.get('https', False),
                      PERMANENT_SESSION_LIFETIME=timedelta(days=7), RATE_LIMIT_ENABLED=True)
    if cfg.get('trust_proxy'):
        if not cfg.get('https'):
            raise RuntimeError('Enable trust_proxy only behind the configured HTTPS reverse proxy.')
        # Waitress validates and consumes the explicitly trusted proxy headers.
    factory = connection_factory or (lambda: mysql_connection(cfg))
    limiter = RateLimiter()
    dummy_hash = password_hash(secrets.token_urlsafe(32))
    allow_local = cfg.get('allow_local_github_test', False) is True
    origins = cfg.get('github_origins', [])
    if not isinstance(origins, list) or len(origins) > 10:
        raise RuntimeError('github_origins must be a list of explicit origins')
    github_origins = {web_origin(origin, allow_local) for origin in origins}
    public_base = web_origin(cfg.get('public_base_url', ''), allow_local) if github_origins else ''
    if public_base:
        app.config['TRUSTED_HOSTS'] = [urlsplit(public_base).hostname, '127.0.0.1', 'localhost']
    public_signer = URLSafeTimedSerializer(cfg['secret_key'], salt='d506-public-origin-v1',
                                         signer_kwargs={'digest_method': hashlib.sha256})

    @contextmanager
    def database():
        conn = factory()
        try:
            yield conn
        finally:
            conn.close()

    def query(sql, params=(), one=False):
        with database() as conn:
            with conn.cursor() as cursor:
                cursor.execute(sql, params)
                return cursor.fetchone() if one else cursor.fetchall()

    def response(value, status=200):
        return jsonify(serialize(value)), status

    def payload():
        value = request.get_json(silent=True)
        if not isinstance(value, dict):
            raise ApiError('กรุณาส่งข้อมูลในรูปแบบ JSON')
        return value

    def text(value, label, maximum, required=True):
        if not isinstance(value, str):
            raise ApiError(f'กรุณากรอก{label}')
        value = value.strip()
        if (required and not value) or len(value) > maximum or '\x00' in value:
            raise ApiError(f'กรุณาตรวจสอบ{label} (ไม่เกิน {maximum} ตัวอักษร)')
        return value

    def csrf_token():
        if 'csrf' not in session:
            session['csrf'] = secrets.token_urlsafe(32)
        return session['csrf']

    def current_staff():
        if 'staff' in g:
            return g.staff
        g.staff = None
        staff_id = session.get('staff_id')
        if isinstance(staff_id, int):
            g.staff = query('SELECT id, display_name, email, role FROM d506svc_staff WHERE id=%s AND is_active=1',
                            (staff_id,), one=True)
        return g.staff

    def staff_required(fn):
        @wraps(fn)
        def wrapped(*args, **kwargs):
            if current_staff() is None:
                raise ApiError('กรุณาเข้าสู่ระบบเจ้าหน้าที่', 401)
            return fn(*args, **kwargs)
        return wrapped

    def rate(category, count, seconds):
        if app.config['RATE_LIMIT_ENABLED'] and not limiter.allow(
                (category, request.remote_addr or 'unknown'), count, seconds):
            raise ApiError('ทำรายการถี่เกินไป กรุณารอสักครู่แล้วลองใหม่', 429)

    def visible(staff, record):
        return staff['role'] != 'it' or record['status'] in ('waitit', 'it') or record['assigned_staff_id'] == staff['id']

    def staff_filter(staff):
        if staff['role'] == 'it':
            return "(r.status IN ('waitit','it') OR r.assigned_staff_id=%s)", [staff['id']]
        return '1=1', []

    def days_from_settings(conn, key):
        with conn.cursor() as cursor:
            cursor.execute('SELECT setting_value FROM d506svc_settings WHERE setting_key=%s', (key,))
            row = cursor.fetchone()
        try:
            value = int(row['setting_value'])
            return value if 1 <= value <= 30 else 2
        except (TypeError, ValueError, KeyError):
            return 2

    def insert_history(cursor, request_id, old, new, actor, note, visibility, when):
        cursor.execute('INSERT INTO d506svc_request_history '
                       '(request_id,from_status,to_status,actor_staff_id,note,visibility,created_at) '
                       'VALUES (%s,%s,%s,%s,%s,%s,%s)',
                       (request_id, old, new, actor, note, visibility, when))

    @app.before_request
    def protect_mutations():
        origin = request.headers.get('Origin')
        own_origin = request.host_url.rstrip('/')
        if request.path.startswith('/api/') and origin and origin != own_origin:
            if origin not in github_origins or request.path not in PUBLIC_ROUTES:
                raise ApiError('เว็บไซต์นี้ยังไม่ได้รับอนุญาตให้เรียก API นี้', 403)
            g.cors_origin = origin
            if request.method == 'OPTIONS':
                requested = {value.strip().lower() for value in request.headers.get('Access-Control-Request-Headers', '').split(',') if value.strip()}
                if (request.headers.get('Access-Control-Request-Method') != PUBLIC_ROUTES[request.path]
                        or not requested <= {'content-type', 'x-d506-public-token'}):
                    raise ApiError('คำขอข้ามเว็บไซต์ไม่ถูกต้อง', 403)
                g.cors_preflight = True
                return app.response_class(status=204)
            if request.method != PUBLIC_ROUTES[request.path]:
                raise ApiError('วิธีเรียก API ไม่ถูกต้อง', 405)
            g.cross_public = True
        if request.path.startswith('/api/') and request.method in ('POST', 'PUT', 'PATCH', 'DELETE'):
            if getattr(g, 'cross_public', False):
                token = request.headers.get('X-D506-Public-Token', '')
                if not request.is_json or not 40 <= len(token) <= 1024:
                    raise ApiError('กรุณาโหลดหน้าเว็บใหม่ก่อนส่งคำขอ', 403)
                try:
                    signed = public_signer.loads(token, max_age=PUBLIC_TOKEN_TTL)
                except BadSignature:
                    raise ApiError('หมดเวลาการใช้งาน กรุณาโหลดหน้าเว็บใหม่', 403)
                if not isinstance(signed, dict) or signed.get('origin') != origin:
                    raise ApiError('รหัสสำหรับเว็บไซต์นี้ไม่ถูกต้อง', 403)
                return
            token = request.headers.get('X-CSRF-Token', '')
            expected = session.get('csrf', '')
            if not re.fullmatch(r'[A-Za-z0-9_-]{40,128}', token) or not expected or not hmac.compare_digest(token, expected):
                raise ApiError('หมดเวลาการใช้งาน กรุณารีเฟรชหน้าแล้วลองใหม่', 403)

    @app.after_request
    def headers(result):
        result.headers['X-Content-Type-Options'] = 'nosniff'
        result.headers['X-Frame-Options'] = 'DENY'
        result.headers['Referrer-Policy'] = 'same-origin'
        result.headers['Content-Security-Policy'] = (
            "default-src 'self'; script-src 'self'; style-src 'self' https://fonts.googleapis.com; "
            "font-src 'self' https://fonts.gstatic.com; img-src 'self' data:; "
            "connect-src 'self'; object-src 'none'; base-uri 'self'; frame-ancestors 'none'; form-action 'self'"
        )
        if request.path.startswith('/api/') or request.path == '/':
            result.headers['Cache-Control'] = 'no-store'
        if request.path.startswith('/api/'):
            result.vary.add('Origin')
        if getattr(g, 'cors_origin', None):
            result.headers['Access-Control-Allow-Origin'] = g.cors_origin
            if getattr(g, 'cors_preflight', False):
                result.headers['Access-Control-Allow-Methods'] = PUBLIC_ROUTES[request.path]
                result.headers['Access-Control-Allow-Headers'] = 'Content-Type, X-D506-Public-Token'
                result.headers['Access-Control-Max-Age'] = '600'
                result.vary.update(('Access-Control-Request-Method', 'Access-Control-Request-Headers'))
        if cfg.get('https'):
            result.headers['Strict-Transport-Security'] = 'max-age=31536000'
        return result

    @app.errorhandler(ApiError)
    def api_error(error):
        return response({'error': error.message}, error.status)

    @app.errorhandler(pymysql.MySQLError)
    def db_error(error):
        # Do not log database messages: they may contain submitted personal information.
        code = error.args[0] if error.args and isinstance(error.args[0], int) else 'unknown'
        app.logger.error('database_error code=%s path=%s', code, request.path)
        return response({'error': 'เชื่อมต่อหรือบันทึกฐานข้อมูลไม่สำเร็จ กรุณาแจ้งผู้ดูแล', 'code': 'DATABASE_ERROR'}, 503)

    @app.errorhandler(HTTPException)
    def http_error(error):
        return response({'error': 'ไม่สามารถทำรายการนี้ได้', 'code': error.code}, error.code)

    @app.errorhandler(Exception)
    def unexpected(error):
        app.logger.error('application_error type=%s path=%s', type(error).__name__, request.path)
        return response({'error': 'ระบบขัดข้อง กรุณาแจ้งผู้ดูแล'}, 500)

    @app.get('/')
    def index():
        return render_template('index.html')

    @app.get('/api/bootstrap')
    def bootstrap():
        return response({'csrf_token': csrf_token(), 'staff': current_staff(),
                         'districts': query('SELECT id,name FROM d506svc_districts ORDER BY name'),
                         'facility_count': query('SELECT COUNT(*) AS n FROM d506svc_facilities WHERE is_active=1', one=True)['n']})

    @app.get('/api/public/bootstrap')
    def public_bootstrap():
        if not getattr(g, 'cross_public', False):
            raise ApiError('ให้เรียกจากเว็บไซต์ที่ตั้งค่าไว้เท่านั้น', 403)
        rate('public-bootstrap', 60, 60)
        return response({'public_token': public_signer.dumps({'origin': g.cors_origin, 'nonce': secrets.token_urlsafe(16)}),
                         'public_token_ttl': PUBLIC_TOKEN_TTL, 'staff_url': public_base + '/#staff',
                         'districts': query('SELECT id,name FROM d506svc_districts ORDER BY name'),
                         'facility_count': query('SELECT COUNT(*) AS n FROM d506svc_facilities WHERE is_active=1', one=True)['n']})

    @app.get('/api/health')
    def health():
        query('SELECT 1 AS ok', one=True)
        return response({'status': 'ok', 'database': 'connected'})

    @app.get('/api/facilities')
    def facilities():
        district = request.args.get('district_id', '')
        if not re.fullmatch(r'[0-9]{1,5}', district):
            raise ApiError('กรุณาเลือกอำเภอ')
        return response({'facilities': query('SELECT code,name,facility_type FROM d506svc_facilities '
                                             'WHERE district_id=%s AND is_active=1 ORDER BY name', (int(district),))})

    @app.post('/api/requests')
    def submit():
        rate('submit', 30, 900)
        data = payload()
        fields = {key: text(data.get(key), label, size) for key, label, size in (
            ('first_name', 'ชื่อ', 100), ('last_name', 'นามสกุล', 100),
            ('citizen_id', 'เลขบัตรประชาชน', 13), ('position', 'ตำแหน่ง', 150),
            ('phone', 'เบอร์โทรศัพท์', 20), ('email', 'อีเมล', 254), ('facility_code', 'หน่วยบริการ', 20))}
        kind = data.get('request_type')
        district = data.get('district_id')
        if type(district) is not int or district < 1 or kind not in TYPES:
            raise ApiError('กรุณาตรวจสอบอำเภอและประเภทคำขอ')
        if not valid_citizen_id(fields['citizen_id']):
            raise ApiError('กรุณาตรวจสอบเลขบัตรประชาชน 13 หลัก')
        if not re.fullmatch(r'0[0-9]{8,9}', fields['phone']):
            raise ApiError('กรุณาตรวจสอบหมายเลขโทรศัพท์ 9–10 หลัก')
        if not re.fullmatch(r'[^\s@]+@[^\s@]+\.[^\s@]+', fields['email']):
            raise ApiError('กรุณาตรวจสอบอีเมล')
        details = text(data.get('change_details', ''), 'รายละเอียดการแก้ไข', 1000, required=kind != 'new_account')
        stamp = now_utc()
        with database() as conn:
            try:
                with conn.cursor() as cursor:
                    cursor.execute('SELECT f.code FROM d506svc_facilities f '
                                   'JOIN d506svc_districts d ON d.id=f.district_id '
                                   'WHERE f.code=%s AND f.district_id=%s AND f.is_active=1 FOR UPDATE',
                                   (fields['facility_code'], district))
                    if not cursor.fetchone():
                        raise ApiError('หน่วยบริการไม่ตรงกับอำเภอ หรือไม่ได้เปิดใช้งาน')
                due = workday_deadline(stamp, days_from_settings(conn, 'province_sla_business_days'), cfg.get('holidays', []))
                token = secrets.token_urlsafe(32)
                request_no = 'D506-' + stamp.strftime('%Y%m%d') + '-' + secrets.token_hex(6).upper()
                with conn.cursor() as cursor:
                    cursor.execute('INSERT INTO d506svc_requests '
                                   '(request_no,tracking_token_hash,facility_code,request_type,first_name,last_name,'
                                   'citizen_id,position,phone,email,change_details,status,submitted_at,province_due_at,updated_at) '
                                   'VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)',
                                   (request_no, hashlib.sha256(token.encode()).hexdigest(), fields['facility_code'], kind,
                                    fields['first_name'], fields['last_name'], fields['citizen_id'], fields['position'],
                                    fields['phone'], fields['email'], details or None, 'new', stamp, due, stamp))
                    insert_history(cursor, cursor.lastrowid, None, 'new', None, 'รับคำขอเข้าระบบแล้ว', 'applicant', stamp)
                conn.commit()
            except Exception:
                conn.rollback()
                raise
        return response({'request_no': request_no, 'tracking_token': token, 'submitted_at': stamp}, 201)

    @app.post('/api/track')
    def track():
        rate('track', 60, 60)
        token = payload().get('tracking_token', '')
        if not isinstance(token, str) or not re.fullmatch(r'[A-Za-z0-9_-]{40,128}', token.strip()):
            raise ApiError('ไม่พบรหัสติดตามนี้', 404)
        row = query('SELECT id,request_no,request_type,status,submitted_at,updated_at,completed_at '
                    'FROM d506svc_requests WHERE tracking_token_hash=%s',
                    (hashlib.sha256(token.strip().encode()).hexdigest(),), one=True)
        if not row:
            raise ApiError('ไม่พบรหัสติดตามนี้', 404)
        history = query("SELECT to_status,note,created_at FROM d506svc_request_history "
                        "WHERE request_id=%s AND visibility='applicant' ORDER BY id", (row.pop('id'),))
        return response({'request': row, 'history': history})

    @app.post('/api/staff/login')
    def login():
        rate('login', 10, 900)
        data = payload()
        email = text(data.get('email'), 'อีเมล', 254).lower()
        password = data.get('password')
        if not isinstance(password, str) or len(password) > 256:
            raise ApiError('อีเมลหรือรหัสผ่านไม่ถูกต้อง', 401)
        user = query('SELECT id,password_hash FROM d506svc_staff WHERE email=%s AND is_active=1', (email,), one=True)
        correct = password_matches(user['password_hash'] if user else dummy_hash, password)
        if not user or not correct:
            raise ApiError('อีเมลหรือรหัสผ่านไม่ถูกต้อง', 401)
        session.clear()
        session['staff_id'] = user['id']
        session.permanent = True
        g.pop('staff', None)
        return response({'staff': current_staff(), 'csrf_token': csrf_token()})

    @app.post('/api/staff/logout')
    def logout():
        session.clear()
        g.pop('staff', None)
        return response({'csrf_token': csrf_token()})

    @app.get('/api/staff/requests')
    @staff_required
    def requests_list():
        where, params = staff_filter(current_staff())
        status = request.args.get('status', '')
        if status:
            if status not in STATUSES:
                raise ApiError('สถานะไม่ถูกต้อง')
            where += ' AND r.status=%s'
            params.append(status)
        page_text = request.args.get('page', '1')
        if not re.fullmatch(r'[0-9]{1,6}', page_text) or int(page_text) < 1:
            raise ApiError('หมายเลขหน้าไม่ถูกต้อง')
        page, size = int(page_text), 50
        total = query('SELECT COUNT(*) AS n FROM d506svc_requests r WHERE ' + where, params, one=True)['n']
        rows = query('SELECT r.id,r.request_no,r.first_name,r.last_name,r.request_type,r.status,r.submitted_at,'
                     'r.province_due_at,r.it_due_at,r.forwarded_to_it_at,r.assigned_staff_id,f.name AS facility_name '
                     'FROM d506svc_requests r LEFT JOIN d506svc_facilities f ON f.code=r.facility_code '
                     'WHERE ' + where + ' ORDER BY r.id DESC LIMIT %s OFFSET %s', params + [size, (page-1)*size])
        counts_where, counts_params = staff_filter(current_staff())
        counts = query('SELECT r.status,COUNT(*) AS n FROM d506svc_requests r WHERE ' + counts_where + ' GROUP BY r.status', counts_params)
        return response({'requests': rows, 'page': page, 'page_size': size, 'total': total,
                         'counts': {row['status']: row['n'] for row in counts}})

    def get_record(request_id, conn=None, lock=False):
        sql = 'SELECT * FROM d506svc_requests WHERE id=%s' + (' FOR UPDATE' if lock else '')
        if conn is None:
            row = query(sql, (request_id,), one=True)
        else:
            with conn.cursor() as cursor:
                cursor.execute(sql, (request_id,))
                row = cursor.fetchone()
        if not row or not visible(current_staff(), row):
            raise ApiError('ไม่พบคำขอหรือไม่มีสิทธิ์เข้าถึง', 404)
        return row

    @app.get('/api/staff/requests/<int:request_id>')
    @staff_required
    def detail(request_id):
        row = get_record(request_id)
        row['citizen_id_masked'] = '•••••••••' + row.pop('citizen_id')[-4:]
        row.pop('tracking_token_hash', None)
        history = query('SELECT h.from_status,h.to_status,h.note,h.visibility,h.created_at,s.display_name AS actor '
                        'FROM d506svc_request_history h LEFT JOIN d506svc_staff s ON s.id=h.actor_staff_id '
                        'WHERE h.request_id=%s ORDER BY h.id', (request_id,))
        role = current_staff()['role']
        actions = [target for target, roles in TRANSITIONS[row['status']].items() if role == 'admin' or role in roles]
        return response({'request': row, 'history': history, 'actions': actions})

    @app.post('/api/staff/requests/<int:request_id>/identity')
    @staff_required
    def identity(request_id):
        rate('identity', 120, 3600)
        with database() as conn:
            try:
                row = get_record(request_id, conn, lock=True)
                with conn.cursor() as cursor:
                    insert_history(cursor, request_id, row['status'], row['status'], current_staff()['id'],
                                   'เจ้าหน้าที่เปิดดูเลขบัตรประชาชนเพื่อดำเนินการคำขอ', 'internal', now_utc())
                conn.commit()
            except Exception:
                conn.rollback()
                raise
        return response({'citizen_id': row['citizen_id']})

    @app.post('/api/staff/requests/<int:request_id>/status')
    @staff_required
    def status_change(request_id):
        data = payload()
        target = data.get('status')
        note = text(data.get('note', ''), 'ข้อความแจ้งผล', 1000, required=False)
        visibility = data.get('visibility', 'applicant')
        if visibility not in ('internal', 'applicant') or target not in STATUSES:
            raise ApiError('กรุณาตรวจสอบสถานะและการแสดงข้อความ')
        staff, stamp = current_staff(), now_utc()
        with database() as conn:
            try:
                row = get_record(request_id, conn, lock=True)
                if data.get('expected_status') != row['status']:
                    raise ApiError('สถานะถูกเปลี่ยนโดยเจ้าหน้าที่อีกคน กรุณาโหลดรายการใหม่', 409)
                roles = TRANSITIONS[row['status']].get(target)
                if roles is None or (staff['role'] != 'admin' and staff['role'] not in roles):
                    raise ApiError('ไม่มีสิทธิ์เปลี่ยนเป็นสถานะนี้', 403)
                updates = {'status': target, 'updated_at': stamp}
                if target == 'prov':
                    updates['assigned_staff_id'] = staff['id']
                    if not row['province_started_at']:
                        updates['province_started_at'] = stamp
                if target == 'waitit':
                    updates.update(forwarded_to_it_at=stamp, assigned_staff_id=None,
                                   it_due_at=workday_deadline(stamp, days_from_settings(conn, 'it_sla_business_days'), cfg.get('holidays', [])))
                if target == 'it':
                    updates['assigned_staff_id'] = staff['id']
                    if not row['it_started_at']:
                        updates['it_started_at'] = stamp
                    if not row['it_due_at']:
                        updates['forwarded_to_it_at'] = row['forwarded_to_it_at'] or stamp
                        updates['it_due_at'] = workday_deadline(stamp, days_from_settings(conn, 'it_sla_business_days'), cfg.get('holidays', []))
                if target in ('done', 'cancel'):
                    updates['completed_at'] = stamp
                with conn.cursor() as cursor:
                    assignments = ','.join('`' + key + '`=%s' for key in updates)
                    cursor.execute('UPDATE d506svc_requests SET ' + assignments + ' WHERE id=%s',
                                   list(updates.values()) + [request_id])
                    insert_history(cursor, request_id, row['status'], target, staff['id'], note or None, visibility, stamp)
                conn.commit()
            except Exception:
                conn.rollback()
                raise
        return response({'status': target})

    return app
