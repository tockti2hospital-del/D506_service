"""Manage this user's own loopback-only process; does not modify server services."""
import argparse
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import time
import urllib.error
import urllib.request

ROOT=Path(__file__).resolve().parent
INSTANCE=ROOT/'instance'
PID=INSTANCE/'service.pid'


def owned_process():
    try:
        pid=int(PID.read_text())
        cmd=Path(f'/proc/{pid}/cmdline').read_bytes().replace(b'\0',b' ').decode()
        return pid if str(ROOT/'run_service.py') in cmd else None
    except (OSError,ValueError):
        return None


def health():
    cfg=json.loads((INSTANCE/'config.json').read_text())
    url='http://127.0.0.1:'+str(int(cfg.get('port',8765)))+'/api/health'
    with urllib.request.urlopen(url,timeout=3) as result:
        return json.loads(result.read())


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('action',choices=['start','stop','status'])
    args=parser.parse_args()
    os.umask(0o077)
    if not (INSTANCE/'config.json').is_file():
        raise RuntimeError('กรุณารัน install.py หรือ configure.py ก่อน')
    pid=owned_process()
    if args.action=='stop':
        if pid:
            os.kill(pid,signal.SIGTERM)
            print('หยุด D506 แล้ว')
        else:
            print('ไม่พบกระบวนการ D506 ที่กำลังทำงาน')
        PID.unlink(missing_ok=True)
        return
    if args.action=='status':
        print(json.dumps({'running':bool(pid),'health':health() if pid else None},ensure_ascii=False))
        return
    if pid:
        print('D506 กำลังทำงานอยู่แล้ว PID',pid)
        return
    log=INSTANCE/'service.log'
    with log.open('ab') as stream:
        os.chmod(log,0o600)
        process=subprocess.Popen([sys.executable,str(ROOT/'run_service.py')],cwd=ROOT,
                                 stdin=subprocess.DEVNULL,stdout=stream,stderr=subprocess.STDOUT,start_new_session=True)
    PID.write_text(str(process.pid))
    os.chmod(PID,0o600)
    for _ in range(15):
        if process.poll() is not None:
            PID.unlink(missing_ok=True)
            raise RuntimeError('เริ่มระบบไม่สำเร็จ ดูไฟล์ instance/service.log')
        try:
            if health().get('status')=='ok':
                print('D506 เริ่มทำงานและเชื่อม MySQL สำเร็จแล้ว')
                print('เปิดผ่าน SSH tunnel ตาม README_TH.md')
                return
        except (OSError,urllib.error.URLError,ValueError):
            time.sleep(0.3)
    raise RuntimeError('ยังตรวจสุขภาพระบบไม่ผ่าน ดู instance/service.log และ manage.py status')


if __name__=='__main__':
    try:
        main()
    except (RuntimeError,OSError,ValueError) as error:
        print(str(error))
        sys.exit(1)
