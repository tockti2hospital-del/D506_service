"""Install only into this project's private virtual environment. No sudo/apt."""
import argparse
import os
from pathlib import Path
import subprocess
import sys
import urllib.request

ROOT = Path(__file__).resolve().parent


def main():
    parser = argparse.ArgumentParser(description='Install D506 privately without sudo or system pip')
    parser.add_argument('--no-configure', action='store_true', help='Install dependencies without prompting for database settings')
    parser.add_argument('--pip-bootstrap', type=Path, help='Official pip.pyz already copied to this server')
    parser.add_argument('--wheelhouse', type=Path, help='Optional directory of compatible wheels for offline installation')
    args = parser.parse_args()
    if sys.version_info < (3, 10):
        raise RuntimeError('ต้องใช้ Python 3.10 ขึ้นไป')
    os.umask(0o077)
    if args.wheelhouse and not args.wheelhouse.is_dir():
        raise RuntimeError('ไม่พบโฟลเดอร์ wheelhouse')
    if args.pip_bootstrap and not args.pip_bootstrap.is_file():
        raise RuntimeError('ไม่พบไฟล์ pip.pyz')
    pip_options = ['--no-index', '--find-links', str(args.wheelhouse.resolve())] if args.wheelhouse else []
    env = ROOT / '.venv'
    python = env / 'bin' / 'python'
    ready = python.is_file() and subprocess.run([str(python), '-m', 'pip', '--version'], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode == 0
    if not ready:
        result = subprocess.run([sys.executable, '-m', 'venv', str(env)], capture_output=True, text=True)
        if result.returncode:
            print('กำลังสร้างสภาพแวดล้อมส่วนตัวโดยใช้ pip จาก PyPA…')
            subprocess.run([sys.executable, '-m', 'venv', '--without-pip', str(env)], check=True)
            pip_zip = args.pip_bootstrap.resolve() if args.pip_bootstrap else env / 'pip.pyz'
            if not args.pip_bootstrap:
                if args.wheelhouse:
                    raise RuntimeError('โหมด offline ต้องมี --pip-bootstrap ระบุไฟล์ pip.pyz ด้วย')
                # Official PyPA bootstrap, using normal HTTPS certificate verification.
                with urllib.request.urlopen('https://bootstrap.pypa.io/pip/pip.pyz', timeout=45) as response:
                    pip_zip.write_bytes(response.read())
            subprocess.run([str(python), str(pip_zip), 'install', '--disable-pip-version-check', *pip_options, 'pip'], check=True)
            if not args.pip_bootstrap:
                pip_zip.unlink()
    subprocess.run([str(python), '-m', 'pip', 'install', '--disable-pip-version-check', '--timeout', '30', '--retries', '1', *pip_options, '-r', str(ROOT / 'requirements.txt')], check=True)
    if not args.no_configure:
        subprocess.run([str(python), str(ROOT / 'configure.py')], cwd=ROOT, check=True)
    print('\nติดตั้ง dependencies แล้ว')
    print('ตั้งค่าฐานข้อมูล: .venv/bin/python configure.py')
    print('ตรวจ schema/workflow: .venv/bin/python check_mysql.py')
    print('เริ่มทดสอบ: .venv/bin/python manage.py start')


if __name__ == '__main__':
    try:
        main()
    except (RuntimeError, OSError, subprocess.CalledProcessError) as error:
        print('\nติดตั้งยังไม่สำเร็จ กรุณาส่งข้อความ Error ด้านบนให้ผู้ดูแล')
        print(type(error).__name__ + ': ' + str(error))
        sys.exit(1)
