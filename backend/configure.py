import argparse
import getpass
import json
import os
from pathlib import Path
import re
import secrets
import sys

import pymysql
from service import mysql_connection, password_hash, web_origin
from deployment import DEFAULT_GITHUB_ORIGIN, frontend_config

ROOT = Path(__file__).resolve().parent
CONFIG = ROOT / 'instance' / 'config.json'


def ask(label, default=''):
    answer = input(label + (f' [{default}]' if default else '') + ': ').strip()
    return answer or default


def write_config(config):
    CONFIG.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    os.chmod(CONFIG.parent, 0o700)
    temporary = CONFIG.with_suffix('.new')
    with temporary.open('w', encoding='utf-8') as stream:
        os.chmod(temporary, 0o600)
        json.dump(config, stream, ensure_ascii=False, indent=2)
        stream.write('\n')
    os.replace(temporary, CONFIG)
    os.chmod(CONFIG, 0o600)


def ask_password():
    password = getpass.getpass('ตั้งรหัสผ่านเจ้าหน้าที่อย่างน้อย 12 ตัวอักษร (พิมพ์แล้วจะไม่แสดง): ')
    if not 12 <= len(password) <= 128 or password != getpass.getpass('พิมพ์รหัสผ่านเดิมอีกครั้งเพื่อยืนยัน: '):
        raise ValueError('รหัสผ่านไม่ตรงกัน หรือความยาวไม่อยู่ระหว่าง 12–128 ตัวอักษร ยังไม่ได้เปลี่ยนอะไร')
    return password


def reset_password(conn):
    """For an admin who forgot the password: they pick their own account and type the new password here."""
    with conn.cursor() as cursor:
        cursor.execute("SELECT id,display_name,email FROM d506svc_staff WHERE role='admin' AND is_active=1 ORDER BY id")
        accounts = cursor.fetchall()
    if not accounts:
        raise ValueError('ไม่พบบัญชีผู้ดูแลที่เปิดใช้งาน')
    print('\nบัญชีผู้ดูแลในระบบ D506')
    for number, row in enumerate(accounts, 1):
        print(f"  {number}. {row['display_name']}  อีเมล: {row['email']}")
    choice = ask('พิมพ์เลขหน้าบัญชีของคุณ (ถ้าไม่มีบัญชีของคุณ ให้กด Enter เพื่อออก)')
    if not choice:
        print('ออกแล้ว ยังไม่ได้เปลี่ยนอะไร')
        return
    if choice not in [str(number) for number in range(1, len(accounts) + 1)]:
        raise ValueError('ไม่มีเลขนี้ในรายการ ยังไม่ได้เปลี่ยนอะไร')
    account = accounts[int(choice) - 1]
    encoded = password_hash(ask_password())
    with conn.cursor() as cursor:
        cursor.execute('UPDATE d506svc_staff SET password_hash=%s WHERE id=%s', (encoded, account['id']))
    conn.commit()
    print('ตั้งรหัสผ่านใหม่แล้ว เข้าสู่ระบบด้วยอีเมล ' + account['email'])


def add_staff(conn):
    print('\nสร้างบัญชีเจ้าหน้าที่ (ไม่เกี่ยวกับบัญชี MySQL/SSH)')
    display = ask('ชื่อที่แสดง', 'ผู้ดูแล D506')
    email = ask('อีเมลสำหรับเข้าสู่ระบบ').lower()
    if not email.isascii() or not re.fullmatch(r'[^\s@]+@[^\s@]+\.[^\s@]+', email) or len(email)>254:
        raise ValueError('กรุณาใช้อีเมลภาษาอังกฤษที่ถูกต้อง')
    role = ask('บทบาท province / it / admin', 'admin')
    if role not in ('province', 'it', 'admin') or not display or len(display)>150:
        raise ValueError('ชื่อหรือบทบาทไม่ถูกต้อง')
    password = ask_password()
    with conn.cursor() as cursor:
        cursor.execute('SELECT id FROM d506svc_staff WHERE email=%s', (email,))
        if cursor.fetchone():
            raise ValueError('มีบัญชีอีเมลนี้อยู่แล้ว ไม่เปลี่ยนรหัสผ่านหรือสิทธิ์ของบัญชีเดิม')
        cursor.execute('INSERT INTO d506svc_staff (display_name,email,password_hash,role) VALUES (%s,%s,%s,%s)',
                       (display,email,password_hash(password),role))
    conn.commit()
    print('สร้างบัญชีเจ้าหน้าที่แล้ว')


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--add-staff', action='store_true')
    parser.add_argument('--reset-password', action='store_true', help='Set a new password for an admin account; changes nothing else')
    parser.add_argument('--reset-connection', action='store_true')
    parser.add_argument('--https', action='store_true', help='Enable only after the administrator configures HTTPS reverse proxy')
    parser.add_argument('--api-url', help='Public HTTPS origin; use with --github --https')
    parser.add_argument('--github-origin', help='Exact frontend origin, without /D506_service/')
    parser.add_argument('--port', type=int, help='Loopback web port, default 8765; does not change the MySQL port')
    github = parser.add_mutually_exclusive_group()
    github.add_argument('--github', action='store_true', help='Connect one HTTPS GitHub Pages origin to the public API')
    github.add_argument('--github-local', action='store_true', help='Test separate frontend/API on loopback HTTP ports 8080/8765')
    args = parser.parse_args()
    if (args.api_url or args.github_origin) and not args.github:
        parser.error('--api-url and --github-origin require --github')
    if args.github and not args.https:
        parser.error('Use --github --https after HTTPS reverse proxy is prepared')
    if args.port is not None and not 1024 <= args.port <= 65535:
        parser.error('--port must be between 1024 and 65535')
    os.umask(0o077)
    if args.reset_password:
        conn = mysql_connection(json.loads(CONFIG.read_text(encoding='utf-8')))
        try:
            reset_password(conn)
        finally:
            conn.close()
        return
    cfg = json.loads(CONFIG.read_text(encoding='utf-8')) if CONFIG.is_file() else {'secret_key':secrets.token_hex(32),'https':False,'trust_proxy':False,'holidays':[],'port':8765}
    if args.port is not None:
        cfg['port'] = args.port
    if args.github:
        cfg['public_base_url'] = web_origin(args.api_url or ask('URL HTTPS จริงของ API เช่น https://api.example.org'))
        cfg['github_origins'] = [web_origin(args.github_origin or ask('Origin ของ GitHub Pages', DEFAULT_GITHUB_ORIGIN))]
        cfg['allow_local_github_test'] = False
    if args.github_local:
        if args.https:
            raise ValueError('ไม่ใช้ --https ร่วมกับ --github-local')
        cfg.update(public_base_url='http://127.0.0.1:' + str(cfg['port']), github_origins=['http://127.0.0.1:8080'],
                   allow_local_github_test=True, https=False, trust_proxy=False)
    if 'database' not in cfg or args.reset_connection:
        print('ตั้งค่าการเชื่อม MySQL บนเซิร์ฟเวอร์นี้')
        database = {'host':ask('MySQL host','127.0.0.1'),'port':int(ask('MySQL port','3306')),
                    'database':ask('ชื่อฐานข้อมูล'),'user':ask('ผู้ใช้ MySQL')}
        if not database['database'] or not database['user']:
            raise ValueError('กรุณาระบุชื่อฐานข้อมูลและผู้ใช้ MySQL ที่ผู้ดูแลจัดให้')
        database['password'] = getpass.getpass('รหัสผ่าน MySQL (พิมพ์แล้วจะไม่แสดง): ')
        cfg['database'] = database
    conn = mysql_connection(cfg)
    try:
        with conn.cursor() as cursor:
            counts={}
            for table in ['districts','facilities','staff','requests','request_history','settings']:
                cursor.execute('SELECT COUNT(*) AS n FROM d506svc_' + table)
                counts[table]=cursor.fetchone()['n']
            cursor.execute("SELECT COUNT(*) AS n FROM d506svc_staff WHERE role='admin' AND is_active=1")
            admin_count=cursor.fetchone()['n']
        print('เชื่อมฐานข้อมูลสำเร็จ:',counts['districts'],'อำเภอ /',counts['facilities'],'หน่วยบริการ')
        if not counts['districts'] or not counts['facilities']:
            raise ValueError('ยังไม่มีข้อมูลอำเภอหรือหน่วยบริการ กรุณารัน SQL ตั้งต้นให้ครบก่อน')
        if args.https:
            cfg['https']=True
            cfg['trust_proxy']=True
        write_config(cfg)
        pages = ROOT.parent
        if (args.github or args.github_local) and (pages / 'index.html').is_file():
            (pages / 'config.js').write_text(frontend_config(cfg['public_base_url'], args.github_local), encoding='utf-8')
            print('สร้าง config.js สำหรับหน้า GitHub Pages แล้ว: ' + str(pages / 'config.js'))
            print('ให้นำเฉพาะ config.js นี้ขึ้น GitHub หลังตรวจ HTTPS ผ่านแล้ว')
        if args.add_staff or not admin_count:
            add_staff(conn)
        else:
            print('มีบัญชีผู้ดูแลแล้ว ใช้บัญชีเดิม หรือเพิ่มบัญชีด้วย configure.py --add-staff')
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


if __name__ == '__main__':
    try:
        main()
    except pymysql.MySQLError as error:
        print('ตรวจการเชื่อมต่อ/สิทธิ์ MySQL ไม่ผ่าน หมายเลข:',error.args[0])
        sys.exit(1)
    except (KeyboardInterrupt,EOFError):
        print('\nยกเลิกแล้ว')
        sys.exit(1)
    except (ValueError,OSError) as error:
        print(str(error))
        sys.exit(1)
