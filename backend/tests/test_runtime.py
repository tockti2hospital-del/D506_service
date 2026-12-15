"""Real HTTP through Waitress, using a temporary SQLite database, never the agency DB."""
from http.cookiejar import CookieJar
import json
import threading
import unittest
from urllib.error import HTTPError
from urllib.request import HTTPCookieProcessor, Request, build_opener

from flask import request
from waitress import create_server

from run_service import server_options
from service import create_app
import test_service as fixtures


class WaitressRuntime(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        fixtures.ServiceTests.setUpClass()

    def start_server(self, trust_proxy=False):
        fixture = fixtures.ServiceTests()
        fixture.setUp()
        self.addCleanup(fixture.tearDown)
        cfg = {'secret_key': 'http-runtime-test-' * 4, 'https': trust_proxy,
               'trust_proxy': trust_proxy, 'port': 0, 'allow_local_github_test': True,
               'public_base_url': 'http://127.0.0.1:8765', 'github_origins': ['http://127.0.0.1:8080']}
        app = create_app(cfg, lambda: fixtures.Connection(fixture.path, lambda: False))

        @app.get('/_test/environment')
        def environment():
            return {'scheme': request.scheme, 'remote_addr': request.remote_addr}

        server = create_server(app, map={}, **server_options(cfg))
        thread = threading.Thread(target=server.run, daemon=True)
        thread.start()

        def stop():
            server.task_dispatcher.shutdown()
            server.close()
            thread.join(timeout=5)
        self.addCleanup(stop)
        return fixture, 'http://127.0.0.1:' + str(server.effective_port)

    def test_real_http_public_submit_staff_login_status_and_tracking(self):
        fixture, base = self.start_server()
        opener = build_opener(HTTPCookieProcessor(CookieJar()))

        def call(path, data=None, headers=None):
            request_headers = dict(headers or {})
            body = None
            if data is not None:
                body = json.dumps(data).encode()
                request_headers['Content-Type'] = 'application/json'
            req = Request(base + path, data=body, headers=request_headers)
            with opener.open(req, timeout=5) as response:
                return response.status, json.load(response)

        public_headers = {'Origin': 'http://127.0.0.1:8080'}
        _, public = call('/api/public/bootstrap', headers=public_headers)
        public_headers['X-D506-Public-Token'] = public['public_token']
        code, submitted = call('/api/requests', fixture.request_data(), public_headers)
        self.assertEqual(code, 201)
        csrf = call('/api/bootstrap')[1]['csrf_token']
        _, login = call('/api/staff/login', {'email': 'admin@example.com', 'password': fixtures.TEST_PASSWORD},
                        {'X-CSRF-Token': csrf})
        csrf = login['csrf_token']
        listing = call('/api/staff/requests')[1]
        self.assertEqual(listing['total'], 1)
        rid = listing['requests'][0]['id']
        for old, target in (('new', 'prov'), ('prov', 'waitit'), ('waitit', 'it'), ('it', 'done')):
            self.assertEqual(call('/api/staff/requests/' + str(rid) + '/status',
                                  {'expected_status': old, 'status': target, 'note': 'ทดสอบ HTTP'},
                                  {'X-CSRF-Token': csrf})[0], 200)
        tracked = call('/api/track', {'tracking_token': submitted['tracking_token']}, public_headers)[1]
        self.assertEqual(tracked['request']['status'], 'done')
        self.assertNotIn('citizen_id', tracked['request'])
        self.assertEqual(len(fixture.read('SELECT id FROM d506svc_request_history')), 5)
        call('/api/staff/logout', {}, {'X-CSRF-Token': csrf})
        with self.assertRaises(HTTPError) as denied:
            call('/api/staff/requests')
        self.assertEqual(denied.exception.code, 401)
        denied.exception.close()

    def test_forwarded_headers_are_consumed_only_in_trusted_proxy_mode(self):
        for trusted in (False, True):
            with self.subTest(trusted=trusted):
                _, base = self.start_server(trusted)
                req = Request(base + '/_test/environment', headers={
                    'X-Forwarded-For': '198.51.100.55', 'X-Forwarded-Proto': 'https'})
                with build_opener().open(req, timeout=5) as response:
                    result = json.load(response)
                self.assertEqual(result['scheme'], 'https' if trusted else 'http')
                self.assertEqual(result['remote_addr'], '198.51.100.55' if trusted else '127.0.0.1')
