"""Edit/delete requests and manage facilities and staff accounts, using the SQLite adapter only."""
import contextlib
import io
import unittest
from unittest import mock

import test_service  # also puts backend/ on the import path
from test_service import Connection, TEST_PASSWORD
import configure


class ManageTests(test_service.ServiceTests):
    def call(self,method,url,data=None,client=None,csrf=None):
        return (client or self.client).open(url,method=method,json=data,headers={'X-CSRF-Token':csrf or self.csrf})

    def other(self,email):
        client=self.app.test_client()
        return client,self.login(email,client,client.get('/api/bootstrap').json['csrf_token'])

    def edit(self,**overrides):
        row=self.client.get('/api/staff/requests/1').json['request']
        data={**self.request_data(citizen_id=''),'expected_updated_at':row['updated_at'],**overrides}
        return self.call('PUT','/api/staff/requests/1',data)

    def facility(self,**overrides):
        return {'name':'หน่วยใหม่','facility_type':'รพ.สต.','district_id':1,'is_active':True,**overrides}

    def account(self,**overrides):
        return {'display_name':'คนใหม่','email':'new@example.com','role':'it','is_active':True,**overrides}

    def test_edit_request_keeps_blank_citizen_id_and_records_field_names_only(self):
        submitted=self.submit();self.login('province@example.com')
        result=self.edit(first_name='ชื่อใหม่',phone='0811111111')
        self.assertEqual(result.json,{'changed':['first_name','phone']})
        row=self.read('SELECT * FROM d506svc_requests')[0]
        self.assertEqual((row['first_name'],row['phone'],row['citizen_id']),('ชื่อใหม่','0811111111','1234567890121'))
        note=self.read('SELECT * FROM d506svc_request_history ORDER BY id DESC')[0]
        self.assertEqual((note['visibility'],note['actor_staff_id'],note['from_status'],note['to_status']),('internal',2,'new','new'))
        self.assertNotIn('ชื่อใหม่',note['note'])
        tracked=self.post('/api/track',{'tracking_token':submitted['tracking_token']})
        self.assertEqual(len(tracked.json['history']),1)

    def test_edit_request_validates_and_detects_a_second_editor(self):
        self.submit();self.login()
        old=self.client.get('/api/staff/requests/1').json['request']['updated_at']
        for change in [{'citizen_id':'1234567890120'},{'email':'bad'},{'facility_code':'GA0000022'},{'request_type':'change_name'}]:
            with self.subTest(change=change):self.assertEqual(self.edit(**change).status_code,400)
        self.assertEqual(self.edit(first_name='หนึ่ง').status_code,200)
        self.assertEqual(self.edit(first_name='สอง',expected_updated_at=old).status_code,409)
        self.assertEqual(self.read('SELECT first_name FROM d506svc_requests')[0]['first_name'],'หนึ่ง')
        self.assertEqual(self.edit(first_name='หนึ่ง').json,{'changed':[]})
        self.assertEqual(self.edit(first_name='หนึ่ง',facility_code='GA0000022',district_id=2).json,{'changed':['facility_code']})

    def test_edit_rolls_back_when_history_fails(self):
        self.submit();self.login();self.fail_history=True
        self.assertEqual(self.edit(first_name='ไม่บันทึก').status_code,503)
        self.assertEqual(self.read('SELECT first_name FROM d506svc_requests')[0]['first_name'],'ทดสอบ')

    def test_request_edit_and_delete_permissions(self):
        self.submit();self.login('province@example.com')
        self.assertEqual(self.call('DELETE','/api/staff/requests/1').status_code,403)
        self.assertEqual(self.change('cancel','new').status_code,200)
        self.assertEqual(self.edit(first_name='ปิดแล้ว').status_code,403)
        self.login('it@example.com')
        self.assertEqual(self.call('PUT','/api/staff/requests/1',{}).status_code,403)
        self.login()
        self.assertEqual(self.edit(first_name='ผู้ดูแลแก้').status_code,200)

    def test_delete_request_removes_its_history_only(self):
        self.submit();self.submit();self.login()
        with self.assertLogs(self.app.logger,'WARNING') as logs:
            self.assertEqual(self.call('DELETE','/api/staff/requests/1').status_code,200)
        self.assertIn('staff_id=1',logs.output[0])
        self.assertEqual([r['id'] for r in self.read('SELECT id FROM d506svc_requests')],[2])
        self.assertEqual([r['request_id'] for r in self.read('SELECT request_id FROM d506svc_request_history')],[2])
        self.assertEqual(self.call('DELETE','/api/staff/requests/1').status_code,404)

    def test_management_needs_admin_login_and_csrf(self):
        urls=[('GET','/api/staff/facilities'),('POST','/api/staff/facilities'),('PUT','/api/staff/facilities/04511'),
              ('DELETE','/api/staff/facilities/04511'),('GET','/api/staff/accounts'),('POST','/api/staff/accounts'),
              ('PUT','/api/staff/accounts/3'),('DELETE','/api/staff/accounts/3')]
        for method,url in urls:self.assertEqual(self.call(method,url,{}).status_code,401,url)
        for email in ['province@example.com','it@example.com']:
            client,csrf=self.other(email)
            for method,url in urls:self.assertEqual(self.call(method,url,{},client,csrf).status_code,403,url)
        self.login()
        self.assertEqual(self.client.delete('/api/staff/facilities/11013').status_code,403)
        self.assertEqual(len(self.read('SELECT code FROM d506svc_facilities')),3)

    def test_facility_create_update_search_delete(self):
        self.login()
        self.assertEqual(self.call('POST','/api/staff/facilities',self.facility(code='00999')).status_code,201)
        self.assertEqual(self.call('POST','/api/staff/facilities',self.facility(code='00999')).status_code,409)
        for bad in [{'code':'a b'},{'code':'1','district_id':99},{'code':'1','is_active':1},{'code':'1','name':''}]:
            with self.subTest(bad=bad):self.assertEqual(self.call('POST','/api/staff/facilities',self.facility(**bad)).status_code,400)
        self.assertEqual(self.client.get('/api/staff/facilities?q=009').json['total'],1)
        self.assertEqual(self.client.get('/api/staff/facilities?q=%25').json['total'],0)
        self.assertEqual(self.client.get('/api/staff/facilities?district_id=2').json['total'],1)
        self.assertEqual(self.call('PUT','/api/staff/facilities/00999',self.facility(is_active=False)).status_code,200)
        self.assertNotIn('00999',self.client.get('/api/facilities?district_id=1').get_data(as_text=True))
        self.assertEqual(self.call('DELETE','/api/staff/facilities/00999').status_code,200)
        self.assertEqual(self.call('PUT','/api/staff/facilities/00999',self.facility()).status_code,404)

    def test_facility_with_requests_cannot_be_deleted(self):
        self.submit();self.login()
        self.assertEqual(self.call('DELETE','/api/staff/facilities/04511').status_code,409)
        self.assertEqual(len(self.read('SELECT code FROM d506svc_facilities')),3)

    def test_account_lifecycle_never_returns_password_hash(self):
        self.login()
        self.assertEqual(self.call('POST','/api/staff/accounts',self.account(password='short')).status_code,400)
        created=self.call('POST','/api/staff/accounts',self.account(password=TEST_PASSWORD))
        self.assertEqual(created.status_code,201)
        self.assertEqual(self.call('POST','/api/staff/accounts',self.account(email='NEW@example.com',password=TEST_PASSWORD)).status_code,409)
        self.assertNotIn('pbkdf2',self.client.get('/api/staff/accounts').get_data(as_text=True))
        self.assertNotIn('password_hash',self.client.get('/api/bootstrap').json['staff'])
        client,_=self.other('new@example.com')
        url='/api/staff/accounts/'+str(created.json['id'])
        self.assertEqual(self.call('PUT',url,self.account(display_name='เปลี่ยนชื่อ')).status_code,200)
        self.assertEqual(client.get('/api/staff/requests').status_code,200)
        self.assertEqual(self.call('PUT',url,self.account(password='Another-Password-456!')).status_code,200)
        self.assertEqual(client.get('/api/staff/requests').status_code,401)
        self.assertEqual(self.call('DELETE',url).status_code,200)
        self.assertEqual(len(self.read('SELECT id FROM d506svc_staff')),3)

    def test_admin_cannot_lock_themselves_out_and_worked_accounts_stay(self):
        self.submit();self.login()
        own=self.account(email='admin@example.com',role='admin')
        for change in [{'role':'it'},{'is_active':False}]:
            self.assertEqual(self.call('PUT','/api/staff/accounts/1',{**own,**change}).status_code,409)
        self.assertEqual(self.call('DELETE','/api/staff/accounts/1').status_code,409)
        self.assertEqual(self.call('PUT','/api/staff/accounts/1',{**own,'password':'Another-Password-456!'}).status_code,200)
        self.assertEqual(self.client.get('/api/staff/accounts').status_code,200)
        client,csrf=self.other('province@example.com')
        self.assertEqual(self.change('prov','new',client,csrf).status_code,200)
        self.assertEqual(self.call('DELETE','/api/staff/accounts/2').status_code,409)


    def reset(self,choice,*passwords):
        conn=Connection(self.path,lambda:False)
        try:
            with mock.patch('builtins.input',return_value=choice),mock.patch('getpass.getpass',side_effect=passwords),contextlib.redirect_stdout(io.StringIO()) as shown:
                configure.reset_password(conn)
            return shown.getvalue()
        finally:conn.close()

    def test_forgotten_admin_password_reset_changes_only_the_chosen_account(self):
        before={r['id']:r['password_hash'] for r in self.read('SELECT id,password_hash FROM d506svc_staff')}
        new='Fresh-Password-789!'
        for args in [('9',),('2',),('1','short'),('1',new,'Different-Password!')]:
            with self.subTest(args=args[0]),self.assertRaises(ValueError):self.reset(*args)
        self.reset('')
        self.assertEqual(before,{r['id']:r['password_hash'] for r in self.read('SELECT id,password_hash FROM d506svc_staff')})
        shown=self.reset('1',new,new)
        self.assertIn('admin@example.com',shown)
        self.assertNotIn('province@example.com',shown)
        self.assertNotIn(new,shown)
        after={r['id']:r['password_hash'] for r in self.read('SELECT id,password_hash FROM d506svc_staff')}
        self.assertEqual([i for i in before if before[i]!=after[i]],[1])
        self.assertEqual(self.post('/api/staff/login',{'email':'admin@example.com','password':new}).status_code,200)


def load_tests(loader,tests,pattern):
    # ServiceTests is reused for its fixtures; its own tests already run in test_service.
    names=[name for name in ManageTests.__dict__ if name.startswith('test_')]
    return unittest.TestSuite(ManageTests(name) for name in names)


if __name__=='__main__':unittest.main()
