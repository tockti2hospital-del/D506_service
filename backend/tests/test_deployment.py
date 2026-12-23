"""Exercise the MySQL checker's transaction boundary with a local SQLite adapter."""
import contextlib
import io
from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from check_mysql import exercise_management, exercise_workflow, verify_cleanup
from test_service import Connection, DDL


class DeploymentCheckTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.path = Path(self.temp.name) / 'deployment.sqlite'
        with sqlite3.connect(self.path) as conn:
            conn.executescript(DDL)
            conn.execute('INSERT INTO d506svc_districts VALUES (?,?)', (1, 'ทดสอบ'))
            conn.execute('INSERT INTO d506svc_facilities VALUES (?,?,?,?,?)', ('00123',1,'หน่วยทดสอบ','รพ.สต.',1))
            conn.execute('INSERT INTO d506svc_staff VALUES (?,?,?,?,?,?)', (1,'Existing staff','keep@example.invalid','unchanged','admin',1))
            conn.executemany('INSERT INTO d506svc_settings VALUES (?,?)', [('province_sla_business_days','2'),('it_sla_business_days','2')])
        self.tag = 'd506-check-local-test'

    def tearDown(self):
        self.temp.cleanup()

    def run_checker(self, fail=False):
        conn = Connection(self.path, lambda: fail)
        conn.conn.execute('BEGIN')
        try:
            with contextlib.redirect_stdout(io.StringIO()):
                exercise_workflow(conn, {'secret_key':'test-only-secret-'*4}, {'code':'00123','district_id':1}, self.tag)
            # A second reader must not see the API's supposedly committed rows.
            with sqlite3.connect(self.path) as other:
                self.assertEqual(other.execute('SELECT COUNT(*) FROM d506svc_requests').fetchone()[0], 0)
            self.assertEqual(conn.conn.execute('SELECT COUNT(*) FROM d506svc_requests').fetchone()[0], 1)
        finally:
            conn.rollback()
            with contextlib.redirect_stdout(io.StringIO()):
                verify_cleanup(conn, self.tag)
            conn.close()
        with sqlite3.connect(self.path) as other:
            self.assertEqual(other.execute('SELECT email FROM d506svc_staff').fetchall(), [('keep@example.invalid',)])
            self.assertEqual(other.execute('SELECT COUNT(*) FROM d506svc_request_history').fetchone()[0], 0)

    def test_successful_real_routes_stay_uncommitted_and_cleanup_keeps_existing_data(self):
        self.run_checker()

    def test_management_check_is_rolled_back(self):
        conn = Connection(self.path, lambda: False)
        conn.conn.execute('BEGIN')
        with contextlib.redirect_stdout(io.StringIO()):
            exercise_management(conn, {'secret_key':'test-only-secret-'*4}, {'code':'00123','district_id':1}, self.tag)
            conn.rollback()
            verify_cleanup(conn, self.tag)
        conn.close()
        with sqlite3.connect(self.path) as other:
            self.assertEqual(other.execute('SELECT code FROM d506svc_facilities').fetchall(), [('00123',)])
            self.assertEqual(other.execute('SELECT id FROM d506svc_staff').fetchall(), [(1,)])

    def test_failed_history_write_rolls_back_checker_fixtures(self):
        with self.assertRaisesRegex(RuntimeError, 'บันทึกคำขอจริงและประวัติผ่าน API'):
            self.run_checker(fail=True)
        with sqlite3.connect(self.path) as conn:
            self.assertEqual(conn.execute('SELECT COUNT(*) FROM d506svc_staff').fetchone()[0], 1)
            self.assertEqual(conn.execute('SELECT COUNT(*) FROM d506svc_requests').fetchone()[0], 0)
