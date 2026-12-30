"""Verify the real schema and exercise the API in a transaction that is rolled back.

Uses the configured database. All six D506 tables must be InnoDB. No
ALTER or migrations are performed, and nothing is committed. DELETE runs only
on rows this check created itself. Auto-increment gaps are
normal after rollback. A later manual submitted request is still needed to
verify the committed browser workflow and the deployed HTTPS session.
"""
import copy
import hashlib
import secrets
import sys

import pymysql
from service import create_app, load_settings, mysql_connection, password_hash


REQUIRED = {
    'districts': 'id name',
    'facilities': 'code district_id name facility_type is_active',
    'staff': 'id display_name email password_hash role is_active',
    'requests': ('id request_no tracking_token_hash facility_code request_type first_name last_name citizen_id '
                 'position phone email change_details status assigned_staff_id submitted_at province_started_at '
                 'province_due_at forwarded_to_it_at it_started_at it_due_at completed_at updated_at'),
    'request_history': 'id request_id from_status to_status actor_staff_id note visibility created_at',
    'settings': 'setting_key setting_value',
}


def one(conn, sql, args=()):
    with conn.cursor() as cursor:
        cursor.execute(sql, args)
        return cursor.fetchone()


def verify_schema(conn):
    for suffix, columns in REQUIRED.items():
        name = 'd506svc_' + suffix
        info = one(conn, 'SELECT ENGINE AS engine FROM information_schema.TABLES '
                        'WHERE TABLE_SCHEMA=DATABASE() AND TABLE_NAME=%s', (name,))
        if not info or str(info['engine']).upper() != 'INNODB':
            raise RuntimeError('ตาราง ' + name + ' ต้องมีอยู่และใช้ InnoDB จึงจะทดสอบแบบย้อนคืนได้')
        with conn.cursor() as cursor:
            cursor.execute('SHOW COLUMNS FROM `' + name + '`')
            actual = {row['Field'] for row in cursor.fetchall()}
        missing = set(columns.split()) - actual
        if missing:
            raise RuntimeError('ตาราง ' + name + ' ขาดคอลัมน์: ' + ', '.join(sorted(missing)))
    names = tuple('d506svc_' + name for name in REQUIRED)
    count = one(conn, 'SELECT COUNT(*) AS n FROM information_schema.TRIGGERS '
                      'WHERE EVENT_OBJECT_SCHEMA=DATABASE() AND EVENT_OBJECT_TABLE IN (' + ','.join(['%s'] * len(names)) + ')', names)['n']
    if count:
        raise RuntimeError('พบ trigger ในตาราง D506 ให้ผู้ดูแลตรวจผลกระทบก่อนใช้ตัวทดสอบแบบย้อนคืน')
    print('PASS: schema / six InnoDB tables')
    for label, sql in [
        ('facility district', 'SELECT COUNT(*) AS n FROM d506svc_facilities f LEFT JOIN d506svc_districts d ON d.id=f.district_id WHERE d.id IS NULL'),
        ('request facility', 'SELECT COUNT(*) AS n FROM d506svc_requests r LEFT JOIN d506svc_facilities f ON f.code=r.facility_code WHERE f.code IS NULL'),
        ('request assignee', 'SELECT COUNT(*) AS n FROM d506svc_requests r LEFT JOIN d506svc_staff s ON s.id=r.assigned_staff_id WHERE r.assigned_staff_id IS NOT NULL AND s.id IS NULL'),
        ('history request', 'SELECT COUNT(*) AS n FROM d506svc_request_history h LEFT JOIN d506svc_requests r ON r.id=h.request_id WHERE r.id IS NULL'),
        ('history actor', 'SELECT COUNT(*) AS n FROM d506svc_request_history h LEFT JOIN d506svc_staff s ON s.id=h.actor_staff_id WHERE h.actor_staff_id IS NOT NULL AND s.id IS NULL'),
    ]:
        if one(conn, sql)['n']:
            raise RuntimeError('พบข้อมูลอ้างอิงไม่ครบ: ' + label)
    print('PASS: relationships, including NoFK tables')
    facility = one(conn, 'SELECT f.code,f.district_id FROM d506svc_facilities f '
                        'JOIN d506svc_districts d ON d.id=f.district_id WHERE f.is_active=1 ORDER BY f.code LIMIT 1')
    if not facility:
        raise RuntimeError('ไม่พบหน่วยบริการที่เปิดใช้งาน')
    return facility


class TransactionOnlyConnection:
    """Routes share one outer transaction; API commits are deliberately suppressed."""
    def __init__(self, connection):
        self.connection = connection
        self.commit_attempts = 0

    def cursor(self):
        return self.connection.cursor()

    def commit(self):
        self.commit_attempts += 1

    def rollback(self):
        self.connection.rollback()

    def close(self):
        pass


def exercise_workflow(connection, settings, facility, tag):
    proxy = TransactionOnlyConnection(connection)
    cfg = copy.deepcopy(settings)
    cfg.update(https=False, trust_proxy=False)
    app = create_app(cfg, lambda: proxy)
    app.config.update(TESTING=True, RATE_LIMIT_ENABLED=False)

    def require(condition, message):
        if not condition:
            raise RuntimeError('ตรวจไม่ผ่าน: ' + message)

    def post(client, token, path, data):
        return client.post(path, json=data, headers={'X-CSRF-Token': token})

    public = app.test_client()
    csrf = public.get('/api/bootstrap').json['csrf_token']
    require(public.get('/api/staff/requests').status_code == 401, 'ต้องล็อกอินก่อนดูคำขอ')
    require(public.post('/api/requests', json={}).status_code == 403, 'CSRF')
    # The random password itself is only needed for the test clients below.
    password = secrets.token_urlsafe(32)
    encoded = password_hash(password)
    with connection.cursor() as cursor:
        for role in ('province', 'it', 'admin'):
            cursor.execute('INSERT INTO d506svc_staff (display_name,email,password_hash,role,is_active) VALUES (%s,%s,%s,%s,1)',
                           ('D506 rollback test', tag + '-' + role + '@example.invalid', encoded, role))
    data = dict(district_id=int(facility['district_id']), facility_code=facility['code'], request_type='new_account',
                first_name='ทดสอบระบบ', last_name='ข้อมูลสมมติ', citizen_id='1234567890121',
                position='ทดสอบก่อนเปิดใช้งาน', phone='0800000000', email=tag + '@example.invalid', change_details='')
    submitted = post(public, csrf, '/api/requests', data)
    require(submitted.status_code == 201, 'บันทึกคำขอจริงและประวัติผ่าน API')
    number = submitted.json['request_no']
    row = one(connection, 'SELECT id,tracking_token_hash FROM d506svc_requests WHERE request_no=%s', (number,))
    require(row and row['tracking_token_hash'] == hashlib.sha256(submitted.json['tracking_token'].encode()).hexdigest(), 'เก็บรหัสติดตามแบบ hash')
    rid = row['id']
    print('PASS: request / history / hashed tracking token (uncommitted)')
    tracked = post(public, csrf, '/api/track', {'tracking_token': submitted.json['tracking_token']})
    require(tracked.status_code == 200, 'ติดตามคำขอ')
    require(not ({'citizen_id','first_name','last_name','phone','email'} & set(tracked.json['request'])), 'ข้อมูลส่วนบุคคลไม่ออกหน้า public')

    def login(role):
        client = app.test_client()
        token = client.get('/api/bootstrap').json['csrf_token']
        result = post(client, token, '/api/staff/login', {'email': tag + '-' + role + '@example.invalid', 'password': password})
        require(result.status_code == 200, 'ล็อกอิน ' + role)
        return client, result.json['csrf_token']

    province, pt = login('province')
    it, it_token = login('it')
    admin, _ = login('admin')
    require(it.get('/api/staff/requests/' + str(rid)).status_code == 404, 'IT ยังดูคำขอที่ไม่ส่งต่อไม่ได้')
    require(admin.get('/api/staff/requests/' + str(rid)).status_code == 200, 'Admin ดูคำขอได้')
    detail = province.get('/api/staff/requests/' + str(rid)).json['request']
    require('citizen_id' not in detail and 'tracking_token_hash' not in detail and 'citizen_id_masked' in detail, 'ปิดเลขบัตรในรายละเอียด')
    for client, token, old, new in [(province,pt,'new','prov'), (province,pt,'prov','waitit'), (it,it_token,'waitit','it'), (it,it_token,'it','done')]:
        result = post(client, token, '/api/staff/requests/' + str(rid) + '/status',
                      {'expected_status':old, 'status':new, 'note':tag, 'visibility':'internal'})
        require(result.status_code == 200, 'เปลี่ยนสถานะ ' + old + ' -> ' + new)
    final = one(connection, 'SELECT status,completed_at,province_due_at,it_due_at FROM d506svc_requests WHERE id=%s', (rid,))
    require(final['status'] == 'done' and all(final[key] for key in ('completed_at','province_due_at','it_due_at')), 'สถานะสำเร็จและกำหนดเวลา')
    require(one(connection, 'SELECT COUNT(*) AS n FROM d506svc_request_history WHERE request_id=%s', (rid,))['n'] == 5, 'ประวัติครบทุกขั้นตอน')
    tracked = post(public, csrf, '/api/track', {'tracking_token':submitted.json['tracking_token']})
    require(tracked.json['request']['status'] == 'done' and len(tracked.json['history']) == 1, 'สถานะล่าสุดและบันทึกภายในไม่ออกหน้า public')
    require(proxy.commit_attempts == 5, 'API ขอ commit ครบ แต่ตัวทดสอบไม่ commit จริง')
    print('PASS: logins / role access / workflow / history / deadlines / private tracking')



def exercise_management(connection, settings, facility, tag):
    """Edit and delete only rows created here, so missing UPDATE/DELETE grants show up before go-live."""
    proxy = TransactionOnlyConnection(connection)
    app = create_app({**copy.deepcopy(settings), 'https': False, 'trust_proxy': False}, lambda: proxy)
    app.config.update(TESTING=True, RATE_LIMIT_ENABLED=False)
    client = app.test_client()
    password, email = secrets.token_urlsafe(32), tag + '-manager@example.invalid'
    with connection.cursor() as cursor:
        cursor.execute('INSERT INTO d506svc_staff (display_name,email,password_hash,role,is_active) VALUES (%s,%s,%s,%s,1)',
                       ('D506 rollback test', email, password_hash(password), 'admin'))
    token = client.get('/api/bootstrap').json['csrf_token']

    def call(method, path, data, label):
        result = client.open('/api' + path, method=method, json=data, headers={'X-CSRF-Token': token})
        if result.status_code not in (200, 201):
            raise RuntimeError('ตรวจไม่ผ่าน: ' + label + ' (' + str(result.status_code) + ')')
        return result.json

    token = call('POST', '/staff/login', {'email': email, 'password': password}, 'ล็อกอินผู้ดูแล')['csrf_token']
    # The facility_type value is copied from a real row because the column may only accept known values.
    kind = one(connection, 'SELECT facility_type FROM d506svc_facilities WHERE code=%s', (facility['code'],))['facility_type']
    unit = {'name': tag, 'facility_type': kind, 'district_id': int(facility['district_id']), 'is_active': True}
    code = 'ZT' + secrets.token_hex(3).upper()
    call('POST', '/staff/facilities', {**unit, 'code': code}, 'เพิ่มหน่วยบริการ')
    call('PUT', '/staff/facilities/' + code, {**unit, 'is_active': False}, 'แก้ไขหน่วยบริการ')
    call('DELETE', '/staff/facilities/' + code, {}, 'ลบหน่วยบริการ')
    person = {'display_name': 'D506 rollback test', 'email': tag + '-new@example.invalid', 'role': 'it', 'is_active': True}
    account = '/staff/accounts/' + str(call('POST', '/staff/accounts', {**person, 'password': password}, 'เพิ่มบัญชี')['id'])
    call('PUT', account, {**person, 'is_active': False}, 'แก้ไขบัญชี')
    call('DELETE', account, {}, 'ลบบัญชี')
    data = dict(district_id=int(facility['district_id']), facility_code=facility['code'], request_type='new_account',
                first_name='ทดสอบระบบ', last_name='ข้อมูลสมมติ', citizen_id='1234567890121', position='ทดสอบ',
                phone='0800000000', email=tag + '-edit@example.invalid', change_details='')
    number = call('POST', '/requests', data, 'ยื่นคำขอ')['request_no']
    path = '/staff/requests/' + str(one(connection, 'SELECT id FROM d506svc_requests WHERE request_no=%s', (number,))['id'])
    stamp = call('GET', path, None, 'เปิดคำขอ')['request']['updated_at']
    call('PUT', path, {**data, 'first_name': 'แก้ไขแล้ว', 'expected_updated_at': stamp}, 'แก้ไขคำขอ')
    call('DELETE', path, {}, 'ลบคำขอ')
    print('PASS: add / edit / delete for requests, facilities and staff accounts')


def verify_cleanup(connection, tag):
    for table in ('d506svc_staff', 'd506svc_requests'):
        if one(connection, 'SELECT COUNT(*) AS n FROM ' + table + ' WHERE email LIKE %s', (tag + '%@example.invalid',))['n']:
            raise RuntimeError('ยังพบข้อมูลทดสอบหลัง rollback: ' + table)
    if one(connection, 'SELECT COUNT(*) AS n FROM d506svc_facilities WHERE name=%s', (tag,))['n']:
        raise RuntimeError('ยังพบหน่วยบริการทดสอบหลัง rollback')
    print('PASS: ROLLBACK verified; no test users or requests retained')


def main():
    cfg = load_settings()
    conn = mysql_connection(cfg)
    tag = 'd506-check-' + secrets.token_hex(12)
    exercised = False
    try:
        facility = verify_schema(conn)
        conn.rollback()
        with conn.cursor() as cursor:
            cursor.execute('SET SESSION innodb_lock_wait_timeout = 5')
        conn.begin()
        exercised = True
        exercise_workflow(conn, cfg, facility, tag)
        exercise_management(conn, cfg, facility, tag)
    finally:
        try:
            conn.rollback()
            if exercised:
                verify_cleanup(conn, tag)
        finally:
            conn.close()
    print('MYSQL CHECK OK - next: one committed browser request, then HTTPS/service checks')


if __name__ == '__main__':
    try:
        main()
    except pymysql.MySQLError as error:
        print('MYSQL CHECK FAILED - MySQL error number:', error.args[0])
        sys.exit(1)
    except (RuntimeError, OSError, ValueError) as error:
        print('MYSQL CHECK FAILED:', str(error))
        sys.exit(1)
