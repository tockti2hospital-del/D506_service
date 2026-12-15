"""Check deployment diagnostics against the actual Flask routes, without MySQL."""
from pathlib import Path
import getpass
import shutil
import subprocess
import sys
import tempfile
import unittest
from urllib.parse import urlsplit

from check_https import CheckFailed, verify_api
from deployment import frontend_config
from prepare_service import prepare_files, render_caddy, render_unit
from service import create_app
import test_service as fixtures


class HTTPSChecks(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        fixtures.ServiceTests.setUpClass()

    def setUp(self):
        self.fixture = fixtures.ServiceTests()
        self.fixture.setUp()
        self.origin = 'https://api.example.invalid'
        cfg = {'secret_key': 'test-deploy-secret-' * 4, 'https': True,
               'public_base_url': self.origin, 'github_origins': ['https://tockti2hospital-del.github.io']}
        self.app = create_app(cfg, lambda: fixtures.Connection(self.fixture.path, lambda: False))
        self.client = self.app.test_client(use_cookies=False)

    def tearDown(self):
        self.fixture.tearDown()

    def transport(self, url, method, headers):
        parsed = urlsplit(url)
        path = parsed.path + ('?' + parsed.query if parsed.query else '')
        response = self.client.open(path, method=method, headers=headers, base_url=self.origin)
        return response.status_code, response.headers, response.data

    def test_read_only_diagnostic_passes_real_routes_and_never_writes(self):
        self.assertEqual(len(verify_api(self.origin, transport=self.transport)), 6)
        self.assertEqual(self.fixture.read('SELECT COUNT(*) AS n FROM d506svc_requests')[0]['n'], 0)
        self.assertEqual(self.fixture.read('SELECT COUNT(*) AS n FROM d506svc_request_history')[0]['n'], 0)

    def test_diagnostic_detects_missing_cors_and_insecure_cookie(self):
        for removed in ('Access-Control-Allow-Origin', 'Access-Control-Allow-Headers', 'Set-Cookie'):
            def broken(url, method, headers):
                code, result, body = self.transport(url, method, headers)
                result.pop(removed, None)
                return code, result, body
            with self.subTest(removed=removed), self.assertRaises(CheckFailed):
                verify_api(self.origin, transport=broken)

    def test_diagnostic_rejects_http_and_mismatched_origin(self):
        with self.assertRaises(ValueError):
            verify_api('http://api.example.invalid', transport=self.transport)
        with self.assertRaises(CheckFailed):
            verify_api(self.origin, 'https://wrong.github.io', transport=self.transport)

    def test_public_host_must_match_configured_api_or_loopback(self):
        self.assertEqual(self.client.get('/api/health', base_url='https://forged.example.invalid').status_code, 400)
        self.assertEqual(self.client.get('/api/health', base_url='http://127.0.0.1:8765').status_code, 200)


class AdministratorFiles(unittest.TestCase):
    @unittest.skipUnless(shutil.which('systemd-analyze'), 'systemd-analyze is not installed')
    def test_systemd_accepts_generated_unit_with_spaces_in_install_path(self):
        with tempfile.TemporaryDirectory(prefix='d506 unit ') as directory:
            root = Path(directory)
            (root / '.venv/bin').mkdir(parents=True)
            (root / '.venv/bin/python').symlink_to(sys.executable)
            (root / 'instance').mkdir()
            (root / 'run_service.py').touch()
            unit = root / 'd506-smart-service.service'
            unit.write_text(render_unit(root, getpass.getuser()))
            result = subprocess.run(['systemd-analyze', 'verify', str(unit)], capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_handoff_uses_actual_paths_port_and_origin_without_secrets(self):
        with tempfile.TemporaryDirectory(prefix='d506 deployment ') as directory:
            root = Path(directory)
            (root / 'instance').mkdir()
            cfg = {'port': 18765, 'secret_key': 'PRIVATE-SENTINEL',
                   'database': {'password': 'PRIVATE-DB-SENTINEL'}}
            before = dict(cfg)
            target, names = prepare_files(root, 'appuser', cfg, 'https://api.example.invalid')
            self.assertEqual(cfg, before)
            self.assertEqual(len(names), 5)
            self.assertIn(str(root / '.venv/bin/python'), (target / 'd506-smart-service.service').read_text())
            self.assertIn('127.0.0.1:18765', (target / 'Caddyfile').read_text())
            self.assertIn('api.example.invalid', (target / 'nginx-site.example.conf').read_text())
            for name in names:
                self.assertNotIn('PRIVATE-', (target / name).read_text())
            self.assertIn('https://api.example.invalid', (target / 'config.js').read_text())

    def test_no_domain_creates_only_service_and_proxy_snippet(self):
        with tempfile.TemporaryDirectory() as directory:
            _, names = prepare_files(directory, 'appuser', {'port': 8765})
            self.assertEqual(set(names), {'d506-smart-service.service', 'nginx-https-location.conf'})

    def test_rejects_privileged_user_and_config_injection(self):
        for user in ('root', 'nobody', 'user\nExecStart=bad'):
            with self.subTest(user=user), self.assertRaises(ValueError):
                render_unit('/home/test/backend', user)
        for origin in ('https://example.org/path', 'https://example.org\n{bad}', 'http://example.org'):
            with self.subTest(origin=origin), self.assertRaises(ValueError):
                render_caddy(origin, 8765)
        with self.assertRaises(ValueError):
            render_caddy('https://example.org', 80)
        self.assertNotIn('password', frontend_config('https://api.example.invalid').lower())
