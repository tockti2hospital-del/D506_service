"""Functional tests using a SQLite adapter, never the production MySQL connection."""
import hashlib
import json
import sqlite3
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import pymysql
from service import RateLimiter, create_app, password_hash, valid_citizen_id, workday_deadline

sqlite3.register_adapter(datetime,lambda value:value.isoformat(' '))
sqlite3.register_converter('DATETIME',lambda value:datetime.fromisoformat(value.decode()))
TEST_PASSWORD='Only-For-Local-Tests-123!'


class Cursor:
    def __init__(self,conn,fail):
        self.cursor=conn.cursor()
        self.fail=fail
    def __enter__(self):return self
    def __exit__(self,*args):self.cursor.close()
    def execute(self,sql,args=()):
        if self.fail() and sql.startswith('INSERT INTO d506svc_request_history'):
            raise pymysql.IntegrityError(1452,'Simulated history failure')
        self.cursor.execute(sql.replace(' FOR UPDATE','').replace('%s','?'),args)
        return self
    @property
    def lastrowid(self):return self.cursor.lastrowid
    def fetchone(self):
        row=self.cursor.fetchone()
        return dict(row) if row else None
    def fetchall(self):return [dict(row) for row in self.cursor.fetchall()]


class Connection:
    def __init__(self,path,fail):
        self.conn=sqlite3.connect(path,detect_types=sqlite3.PARSE_DECLTYPES)
        self.conn.row_factory=sqlite3.Row
        self.fail=fail
    def cursor(self):return Cursor(self.conn,self.fail)
    def commit(self):self.conn.commit()
    def rollback(self):self.conn.rollback()
    def close(self):self.conn.close()


DDL='''
CREATE TABLE d506svc_districts(id INTEGER PRIMARY KEY,name TEXT UNIQUE);
CREATE TABLE d506svc_facilities(code TEXT PRIMARY KEY,district_id INTEGER,name TEXT,facility_type TEXT,is_active INTEGER DEFAULT 1);
CREATE TABLE d506svc_staff(id INTEGER PRIMARY KEY,display_name TEXT,email TEXT UNIQUE COLLATE NOCASE,password_hash TEXT,role TEXT,is_active INTEGER DEFAULT 1);
CREATE TABLE d506svc_requests(
id INTEGER PRIMARY KEY AUTOINCREMENT,request_no TEXT UNIQUE,tracking_token_hash TEXT UNIQUE,facility_code TEXT,request_type TEXT,
first_name TEXT,last_name TEXT,citizen_id TEXT,position TEXT,phone TEXT,email TEXT,change_details TEXT,status TEXT,
assigned_staff_id INTEGER,submitted_at DATETIME,province_started_at DATETIME,province_due_at DATETIME,
forwarded_to_it_at DATETIME,it_started_at DATETIME,it_due_at DATETIME,completed_at DATETIME,updated_at DATETIME);
CREATE TABLE d506svc_request_history(id INTEGER PRIMARY KEY AUTOINCREMENT,request_id INTEGER,from_status TEXT,to_status TEXT,actor_staff_id INTEGER,note TEXT,visibility TEXT,created_at DATETIME);
CREATE TABLE d506svc_settings(setting_key TEXT PRIMARY KEY,setting_value TEXT);
'''


class ServiceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.encoded_password=password_hash(TEST_PASSWORD)

    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.path=Path(self.temp.name)/'test.sqlite'
        self.fail_history=False
        conn=sqlite3.connect(self.path)
        conn.executescript(DDL)
        conn.executemany('INSERT INTO d506svc_districts VALUES (?,?)',[(1,'กุดจับ'),(2,'เมืองอุดรธานี')])
        conn.executemany('INSERT INTO d506svc_facilities VALUES (?,?,?,?,?)',[
            ('04511',1,'หน่วยทดสอบ ก','รพ.สต.',1),('11013',1,'หน่วยทดสอบ ข','โรงพยาบาล',1),
            ('GA0000022',2,'หน่วยทดสอบรหัสพิเศษ','ศูนย์บริการ',1)])
        conn.executemany('INSERT INTO d506svc_staff VALUES (?,?,?,?,?,?)',[
            (1,'Admin Test','admin@example.com',self.encoded_password,'admin',1),
            (2,'Province Test','province@example.com',self.encoded_password,'province',1),
            (3,'IT Test','it@example.com',self.encoded_password,'it',1)])
        conn.executemany('INSERT INTO d506svc_settings VALUES (?,?)',[
            ('province_sla_business_days','2'),('it_sla_business_days','2')])
        conn.commit();conn.close()
        self.app=create_app({'secret_key':'x'*64,'https':False},lambda:Connection(self.path,lambda:self.fail_history))
        self.app.config.update(TESTING=True,RATE_LIMIT_ENABLED=False)
        self.client=self.app.test_client()
        self.csrf=self.client.get('/api/bootstrap').json['csrf_token']

    def tearDown(self):self.temp.cleanup()
    def read(self,sql,args=()):
        with sqlite3.connect(self.path) as conn:
            conn.row_factory=sqlite3.Row
            return [dict(row) for row in conn.execute(sql,args)]
    def post(self,url,data,client=None,csrf=None):
        return (client or self.client).post(url,json=data,headers={'X-CSRF-Token':csrf or self.csrf})
    def request_data(self,**overrides):
        data={'district_id':1,'facility_code':'04511','request_type':'new_account','first_name':'ทดสอบ','last_name':'ระบบ',
              'citizen_id':'1234567890121','position':'นักวิชาการสาธารณสุข','phone':'0800000000','email':'test@example.com','change_details':''}
        data.update(overrides)
        return data
    def submit(self,**overrides):
        result=self.post('/api/requests',self.request_data(**overrides))
        self.assertEqual(result.status_code,201,result.json)
        return result.json
    def login(self,email='admin@example.com',client=None,csrf=None):
        response=self.post('/api/staff/login',{'email':email,'password':TEST_PASSWORD},client,csrf)
        self.assertEqual(response.status_code,200,response.json)
        if client is None:self.csrf=response.json['csrf_token']
        return response.json['csrf_token']
    def change(self,status,old,client=None,csrf=None,**extra):
        return self.post('/api/staff/requests/1/status',{'status':status,'expected_status':old,**extra},client,csrf)

    def test_live_master_preserves_codes_and_district_filter(self):
        result=self.client.get('/api/bootstrap')
        self.assertEqual(result.json['facility_count'],3)
        self.assertIsNone(result.json['staff'])
        rows=self.client.get('/api/facilities?district_id=1').json['facilities']
        self.assertEqual({r['code'] for r in rows},{'04511','11013'})
        special=self.client.get('/api/facilities?district_id=2').json['facilities'][0]
        self.assertEqual(special['code'],'GA0000022')
        self.assertEqual(self.client.get('/api/facilities?district_id=1%20OR%201=1').status_code,400)

    def test_page_and_asset_routes(self):
        page=self.client.get('/')
        self.assertEqual(page.status_code,200)
        self.assertIn('ยื่นคำขอบัญชี D506',page.get_data(as_text=True))
        self.assertIn('id="requestForm"',page.get_data(as_text=True))
        for url in ['/static/app.js','/static/app.css','/static/manifest.webmanifest','/static/icon.svg']:
            result=self.client.get(url)
            self.assertEqual(result.status_code,200)
            result.close()
        self.assertEqual(self.client.get('/static/../service.py').status_code,404)

    def test_request_and_history_written_together_and_tracking_is_hashed(self):
        response=self.submit()
        row=self.read('SELECT * FROM d506svc_requests')[0]
        self.assertEqual(row['tracking_token_hash'],hashlib.sha256(response['tracking_token'].encode()).hexdigest())
        self.assertNotIn(response['tracking_token'],json.dumps(row))
        history=self.read('SELECT * FROM d506svc_request_history')
        self.assertEqual(len(history),1)
        self.assertEqual(history[0]['request_id'],row['id'])
        self.assertEqual(history[0]['visibility'],'applicant')

    def test_no_fk_schema_rejects_wrong_district_or_inactive_facility(self):
        self.assertEqual(self.post('/api/requests',self.request_data(facility_code='GA0000022')).status_code,400)
        with sqlite3.connect(self.path) as conn:conn.execute("UPDATE d506svc_facilities SET is_active=0 WHERE code='04511'")
        self.assertEqual(self.post('/api/requests',self.request_data()).status_code,400)
        self.assertEqual(len(self.read('SELECT id FROM d506svc_requests')),0)

    def test_invalid_applicant_fields_are_rejected(self):
        for change in [{'citizen_id':'1234567890120'},{'first_name':'  '},{'phone':'1234'},
                       {'email':'not-an-email'},{'request_type':'wrong'},{'position':'x'*151},
                       {'district_id':'1'},{'request_type':'change_name','change_details':''}]:
            with self.subTest(change=change):
                self.assertEqual(self.post('/api/requests',self.request_data(**change)).status_code,400)
        self.assertEqual(len(self.read('SELECT id FROM d506svc_requests')),0)

    def test_special_code_and_name_change(self):
        result=self.submit(facility_code='GA0000022',district_id=2,request_type='change_name',change_details='เปลี่ยนชื่อเพื่อทดสอบ')
        self.assertTrue(result['request_no'].startswith('D506-'))
        self.assertEqual(self.read('SELECT facility_code FROM d506svc_requests')[0]['facility_code'],'GA0000022')

    def test_public_tracking_does_not_return_personal_fields(self):
        submitted=self.submit()
        result=self.post('/api/track',{'tracking_token':submitted['tracking_token']})
        self.assertEqual(result.status_code,200)
        record=result.json['request']
        for key in ['first_name','last_name','citizen_id','phone','email','position','tracking_token_hash']:
            self.assertNotIn(key,record)
        self.assertNotIn('test@example.com',result.get_data(as_text=True))
        self.assertEqual(self.post('/api/track',{'tracking_token':submitted['request_no']}).status_code,404)

    def test_history_failure_rolls_back_request(self):
        self.fail_history=True
        result=self.post('/api/requests',self.request_data())
        self.assertEqual(result.status_code,503)
        self.assertEqual(len(self.read('SELECT id FROM d506svc_requests')),0)
        self.assertEqual(len(self.read('SELECT id FROM d506svc_request_history')),0)

    def test_auth_csrf_and_private_configuration(self):
        self.assertEqual(self.client.post('/api/requests',json=self.request_data()).status_code,403)
        self.assertEqual(self.client.get('/api/staff/requests').status_code,401)
        self.assertEqual(self.client.get('/instance/config.json').status_code,404)
        self.assertEqual(self.client.get('/static/../instance/config.json').status_code,404)
        result=self.post('/api/staff/login',{'email':'admin@example.com','password':'wrong'})
        self.assertEqual(result.status_code,401)
        old=self.csrf
        self.login()
        self.assertNotEqual(old,self.csrf)
        self.assertEqual(self.post('/api/staff/logout',{},csrf=old).status_code,403)
        self.assertIn('no-store',self.client.get('/api/bootstrap').headers['Cache-Control'])

    def test_workflow_permissions_and_terminal_status(self):
        self.submit()
        self.login('province@example.com')
        self.assertEqual(self.change('done','new').status_code,403)
        self.assertEqual(self.change('prov','new').status_code,200)
        self.assertEqual(self.change('waitit','new').status_code,409)
        self.assertEqual(self.change('waitit','prov').status_code,200)
        it=self.app.test_client();csrf=it.get('/api/bootstrap').json['csrf_token']
        csrf=self.login('it@example.com',it,csrf)
        self.assertEqual(it.get('/api/staff/requests').json['total'],1)
        self.assertEqual(self.change('it','waitit',it,csrf).status_code,200)
        self.assertEqual(self.change('done','it',it,csrf).status_code,200)
        row=self.read('SELECT * FROM d506svc_requests')[0]
        self.assertEqual(row['status'],'done')
        self.assertIsNotNone(row['it_due_at'])
        self.assertIsNotNone(row['completed_at'])
        self.assertEqual(len(self.read('SELECT id FROM d506svc_request_history')),5)
        self.assertEqual(self.change('prov','done',it,csrf).status_code,403)

    def test_it_cannot_access_unforwarded_request_or_reveal_identity(self):
        self.submit()
        self.login('it@example.com')
        self.assertEqual(self.client.get('/api/staff/requests').json['total'],0)
        self.assertEqual(self.client.get('/api/staff/requests/1').status_code,404)
        self.assertEqual(self.post('/api/staff/requests/1/identity',{}).status_code,404)

    def test_private_notes_and_identity_audit_are_not_in_public_tracking(self):
        submitted=self.submit()
        self.login()
        detail=self.client.get('/api/staff/requests/1').json
        self.assertNotIn('citizen_id',detail['request'])
        self.assertNotIn('tracking_token_hash',detail['request'])
        self.assertEqual(self.post('/api/staff/requests/1/identity',{}).json['citizen_id'],'1234567890121')
        self.assertEqual(self.change('prov','new',note='INTERNAL TEST NOTE',visibility='internal').status_code,200)
        result=self.post('/api/track',{'tracking_token':submitted['tracking_token']})
        self.assertNotIn('INTERNAL TEST NOTE',result.get_data(as_text=True))
        self.assertEqual(len(result.json['history']),1)
        self.assertEqual(len(self.read('SELECT id FROM d506svc_request_history')),3)

    def test_status_failure_rolls_back_status_update(self):
        self.submit();self.login();self.fail_history=True
        self.assertEqual(self.change('prov','new').status_code,503)
        self.assertEqual(self.read('SELECT status FROM d506svc_requests')[0]['status'],'new')

    def test_parameterized_insert_keeps_quotes_as_data(self):
        name="ทดสอบ' OR '1'='1"
        self.submit(first_name=name)
        self.assertEqual(self.read('SELECT first_name FROM d506svc_requests')[0]['first_name'],name)
        self.assertEqual(len(self.read('SELECT id FROM d506svc_staff')),3)

    def test_page_validation_and_body_limit(self):
        self.login()
        self.assertEqual(self.client.get('/api/staff/requests?page=-1').status_code,400)
        self.assertEqual(self.client.get('/api/staff/requests?status=invalid').status_code,400)
        self.assertEqual(self.post('/api/requests',{'large':'x'*20000}).status_code,413)

    def test_weekends_holidays_and_checksum(self):
        self.assertTrue(valid_citizen_id('1234567890121'))
        self.assertFalse(valid_citizen_id('0000000000000'))
        friday=datetime(2026,12,18,3,0)
        self.assertEqual(workday_deadline(friday,2),datetime(2026,12,22,3,0))
        self.assertEqual(workday_deadline(friday,2,['2026-12-21']),datetime(2026,12,23,3,0))

    def test_rate_limiter_is_bounded(self):
        limiter=RateLimiter()
        self.assertTrue(limiter.allow('test',2,60))
        self.assertTrue(limiter.allow('test',2,60))
        self.assertFalse(limiter.allow('test',2,60))
        for n in range(4200):limiter.allow(str(n),2,60)
        self.assertLessEqual(len(limiter.entries),4096)

    def test_proxy_mode_requires_https_and_secure_cookie(self):
        with self.assertRaises(RuntimeError):
            create_app({'secret_key':'x'*64,'trust_proxy':True,'https':False})
        app=create_app({'secret_key':'x'*64,'https':True,'trust_proxy':True},lambda:Connection(self.path,lambda:False))
        @app.get('/test-peer')
        def test_peer():
            from flask import request
            return {'peer':request.remote_addr}
        client=app.test_client()
        result=client.get('/api/bootstrap',base_url='https://example.invalid')
        cookie=result.headers['Set-Cookie']
        self.assertIn('Secure;',cookie)
        self.assertIn('HttpOnly;',cookie)
        self.assertIn('SameSite=Lax',cookie)
        peer=client.get('/test-peer',headers={'X-Forwarded-For':'203.0.113.99'},environ_overrides={'REMOTE_ADDR':'192.0.2.1'})
        self.assertEqual(peer.json['peer'],'192.0.2.1')

    def test_waitress_accepts_loopback_proxy_configuration(self):
        from waitress.adjustments import Adjustments
        config=Adjustments(host='127.0.0.1',port=8765,threads=4,max_request_body_size=16384,
                           expose_tracebacks=False,clear_untrusted_proxy_headers=True,
                           trusted_proxy='127.0.0.1',trusted_proxy_count=1,
                           trusted_proxy_headers={'x-forwarded-for','x-forwarded-proto'})
        self.assertEqual(config.trusted_proxy,'127.0.0.1')


if __name__=='__main__':unittest.main(verbosity=2)
