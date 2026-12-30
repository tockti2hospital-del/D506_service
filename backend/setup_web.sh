#!/bin/bash
# Prepare an installed D506 for its public HTTPS address, without sudo.
# The app keeps listening on loopback only, and nginx is read, never changed.
# Usage: bash setup_web.sh BACKEND_FOLDER https://PUBLIC_NAME OWNER_EMAIL
set -u
umask 077
[ $# -eq 3 ] || { echo "Usage: bash setup_web.sh BACKEND_FOLDER https://PUBLIC_NAME OWNER_EMAIL"; exit 2; }
APP=$1 WEB=$2 OWNER=$3
fail() { echo "FAILED: $*"; echo "Done (not finished)"; exit 1; }
cd "$APP" || fail "app folder not found"
APP=$PWD
PY=.venv/bin/python
[ -x "$PY" ] && [ -f instance/config.json ] || fail "app is not installed here"
[ -e instance/config.json.before-web ] || cp -p instance/config.json instance/config.json.before-web || fail "backup"

echo "== 1 web address"
"$PY" configure.py --github --https --api-url "$WEB" --github-origin https://tockti2hospital-del.github.io </dev/null || fail "configure"
echo "== 2 restart app"
"$PY" manage.py stop
sleep 2
"$PY" manage.py start || fail "start"
"$PY" manage.py status

echo "== 3 start again after a server reboot"
LINE="@reboot cd '$APP' && $PY manage.py start >/dev/null 2>&1 # d506"
OLD=$(crontab -l 2>/dev/null | grep -v '# d506$')
if printf '%s\n' ${OLD:+"$OLD"} "$LINE" | crontab - ; then
  echo "crontab lines for d506: $(crontab -l | grep -c '# d506$')"
else
  echo "CRONTAB NOT ALLOWED"
fi
systemctl is-active cron crond 2>/dev/null

echo "== 4 checks on this server only"
code() { curl -s -o /dev/null -m 10 -w '%{http_code}' -H "Host: ${WEB#https://}" "http://127.0.0.1:8765$1"; }
echo "page $(code /) | health $(code /api/health) | staff without login $(code /api/staff/requests) | manage.js $(code /static/manage.js)"

echo "== 5 nginx (read only)"
grep -hE '^\s*(server_name|listen|root|proxy_pass|fastcgi_pass|location|try_files|include)\b' /etc/nginx/sites-enabled/* /etc/nginx/conf.d/*.conf 2>&1

echo "== 6 staff accounts"
"$PY" - "$OWNER" <<'P'
import sys
from service import load_settings, mysql_connection
conn = mysql_connection(load_settings())
with conn.cursor() as c:
    c.execute("SELECT role,is_active,COUNT(*) AS n FROM d506svc_staff GROUP BY role,is_active")
    for r in c.fetchall(): print(r['role'], 'active' if r['is_active'] else 'closed', r['n'])
    c.execute("SELECT COUNT(*) AS n FROM d506svc_staff WHERE is_active=1 AND role='admin' AND email=%s", (sys.argv[1],))
    mine = c.fetchone()['n']
conn.close()
print('owner account:', 'yes' if mine else 'no')
sys.exit(0 if mine else 3)
P
if [ $? -eq 3 ]; then
  echo "== 7 add your own admin account (type $OWNER as the email; press Enter at the role)"
  "$PY" configure.py --add-staff || echo "ACCOUNT NOT ADDED"
fi
echo "Done"
