"""Cookie-free GitHub Pages public API and separate first-party staff sessions."""
import time
import unittest
from unittest.mock import patch

import test_service as fixtures
from service import create_app, web_origin


class GitHubPagesTests(unittest.TestCase):
    origin = 'https://owner.github.io'
    second_origin = 'https://second.github.io'
    api_origin = 'https://api.example.invalid'

    @classmethod
    def setUpClass(cls):
        fixtures.ServiceTests.setUpClass()

    def setUp(self):
        self.fixture = fixtures.ServiceTests()
        self.fixture.setUp()
        self.cfg = {'secret_key':'github-test-secret-'*4, 'https':True,
                    'github_origins':[self.origin,self.second_origin], 'public_base_url':self.api_origin}
        self.app = create_app(self.cfg, lambda: fixtures.Connection(self.fixture.path,lambda:False))
        self.app.config.update(TESTING=True,RATE_LIMIT_ENABLED=False)
        # No cookies are accepted or sent, matching third-party-cookie blocking.
        self.client = self.app.test_client(use_cookies=False)

    def tearDown(self):
        self.fixture.tearDown()

    def bootstrap(self, origin=None):
        return self.client.get('/api/public/bootstrap', base_url=self.api_origin,
                               headers={'Origin':origin or self.origin})

    def post(self, path, data, token=None, origin=None):
        headers = {'Origin':origin or self.origin}
        if token is not None:
            headers['X-D506-Public-Token'] = token
        return self.client.post(path, base_url=self.api_origin, headers=headers,json=data)

    def token(self):
        response = self.bootstrap()
        self.assertEqual(response.status_code,200,response.json)
        return response.json['public_token']

    def test_bootstrap_is_cookie_free_and_has_no_staff_session_or_private_data(self):
        response = self.bootstrap()
        self.assertEqual(response.status_code,200)
        self.assertEqual(response.headers['Access-Control-Allow-Origin'],self.origin)
        self.assertNotIn('Access-Control-Allow-Credentials',response.headers)
        self.assertNotIn('Set-Cookie',response.headers)
        self.assertEqual(response.json['staff_url'],self.api_origin+'/#staff')
        self.assertEqual(response.json['facility_count'],3)
        self.assertNotIn('staff',response.json)
        self.assertNotIn('csrf_token',response.json)
        self.assertIn('Origin',response.headers['Vary'])

    def test_cors_preflight_allows_only_public_method_and_headers(self):
        headers={'Origin':self.origin,'Access-Control-Request-Method':'POST',
                 'Access-Control-Request-Headers':'content-type, x-d506-public-token'}
        response=self.client.options('/api/requests',base_url=self.api_origin,headers=headers)
        self.assertEqual(response.status_code,204)
        self.assertEqual(response.headers['Access-Control-Allow-Methods'],'POST')
        self.assertNotIn('Set-Cookie',response.headers)
        headers['Access-Control-Request-Headers']='authorization'
        self.assertEqual(self.client.options('/api/requests',base_url=self.api_origin,headers=headers).status_code,403)
        headers['Access-Control-Request-Headers']='content-type'
        headers['Access-Control-Request-Method']='DELETE'
        self.assertEqual(self.client.options('/api/requests',base_url=self.api_origin,headers=headers).status_code,403)

    def test_untrusted_or_null_origin_cannot_read_bootstrap_or_submit(self):
        token=self.token()
        for origin in ('https://attacker.invalid','null'):
            response=self.bootstrap(origin)
            self.assertEqual(response.status_code,403)
            self.assertNotIn('Access-Control-Allow-Origin',response.headers)
            response=self.post('/api/requests',self.fixture.request_data(),token,origin)
            self.assertEqual(response.status_code,403)
        self.assertEqual(self.fixture.read('SELECT COUNT(*) AS n FROM d506svc_requests')[0]['n'],0)

    def test_cookie_free_submission_and_tracking_use_real_routes(self):
        token=self.token()
        response=self.post('/api/requests',self.fixture.request_data(),token)
        self.assertEqual(response.status_code,201,response.json)
        self.assertNotIn('Set-Cookie',response.headers)
        self.assertEqual(len(self.fixture.read('SELECT id FROM d506svc_requests')),1)
        self.assertEqual(len(self.fixture.read('SELECT id FROM d506svc_request_history')),1)
        tracked=self.post('/api/track',{'tracking_token':response.json['tracking_token']},token)
        self.assertEqual(tracked.status_code,200)
        for key in ('first_name','last_name','citizen_id','email','phone','tracking_token_hash'):
            self.assertNotIn(key,tracked.json['request'])
        self.assertNotIn('Set-Cookie',tracked.headers)

    def test_public_cors_facility_filter_preserves_special_codes(self):
        response=self.client.get('/api/facilities?district_id=2',base_url=self.api_origin,headers={'Origin':self.origin})
        self.assertEqual(response.status_code,200)
        self.assertEqual(response.json['facilities'][0]['code'],'GA0000022')
        response=self.client.get('/api/facilities?district_id=1',base_url=self.api_origin,headers={'Origin':self.origin})
        self.assertIn('04511',{row['code'] for row in response.json['facilities']})

    def test_missing_tampered_and_wrong_origin_tokens_never_write(self):
        token=self.token()
        for candidate in (None,token+'invalid'):
            self.assertEqual(self.post('/api/requests',self.fixture.request_data(),candidate).status_code,403)
        response=self.post('/api/requests',self.fixture.request_data(),token,self.second_origin)
        self.assertEqual(response.status_code,403)
        self.assertEqual(len(self.fixture.read('SELECT id FROM d506svc_requests')),0)

    def test_expired_public_token_is_rejected_before_writing(self):
        token=self.token()
        future=time.time()+3700
        with patch('itsdangerous.timed.time.time',return_value=future):
            response=self.post('/api/requests',self.fixture.request_data(),token)
        self.assertEqual(response.status_code,403)
        self.assertIn('หมดเวลา',response.json['error'])
        self.assertEqual(len(self.fixture.read('SELECT id FROM d506svc_requests')),0)

    def test_public_origin_and_token_cannot_access_staff_apis(self):
        token=self.token()
        for path in ('/api/bootstrap','/api/staff/requests','/api/staff/requests/1'):
            response=self.client.get(path,base_url=self.api_origin,headers={'Origin':self.origin})
            self.assertEqual(response.status_code,403)
            self.assertNotIn('Access-Control-Allow-Origin',response.headers)
        response=self.post('/api/staff/login',{'email':'admin@example.com','password':fixtures.TEST_PASSWORD},token)
        self.assertEqual(response.status_code,403)
        self.assertNotIn('Set-Cookie',response.headers)

    def test_first_party_staff_login_keeps_secure_httponly_session(self):
        client=self.app.test_client()
        csrf=client.get('/api/bootstrap',base_url=self.api_origin).json['csrf_token']
        response=client.post('/api/staff/login',base_url=self.api_origin,
                             headers={'Origin':self.api_origin,'X-CSRF-Token':csrf},
                             json={'email':'admin@example.com','password':fixtures.TEST_PASSWORD})
        self.assertEqual(response.status_code,200,response.json)
        cookie=response.headers.get('Set-Cookie','')
        self.assertIn('Secure',cookie)
        self.assertIn('HttpOnly',cookie)
        self.assertIn('SameSite=Lax',cookie)
        self.assertEqual(client.get('/api/staff/requests',base_url=self.api_origin).status_code,200)

    def test_origin_configuration_rejects_paths_wildcards_and_public_http(self):
        for value in ('https://owner.github.io/repo/','https://*.github.io','http://api.example.org',
                      'https://user:pass@example.org','https://example.org?x=1','null'):
            with self.subTest(value=value),self.assertRaises(ValueError):
                web_origin(value)
        self.assertEqual(web_origin('https://Owner.github.io:443/'),self.origin)
        self.assertEqual(web_origin('http://127.0.0.1:8080',allow_local=True),'http://127.0.0.1:8080')
        with self.assertRaises(ValueError):
            web_origin('http://127.0.0.1:8080')
