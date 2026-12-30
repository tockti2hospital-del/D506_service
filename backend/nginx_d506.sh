#!/bin/bash
# Point one HTTPS name in nginx at D506 on this server, using sudo.
# Usage: bash nginx_d506.sh check|apply|undo PUBLIC_NAME
#   check  reads only: tests sudo, finds the site, shows the change
#   apply  backs up the site file, changes it, runs nginx -t, then reloads
#   undo   puts the backed-up file back, runs nginx -t, then reloads
set -u
MODE=${1:-} NAME=${2:-}
case "$MODE" in check|apply|undo) ;; *) echo "Usage: bash nginx_d506.sh check|apply|undo PUBLIC_NAME"; exit 2;; esac
[[ "$NAME" =~ ^[a-z0-9.-]+$ ]] || { echo "FAILED: bad name"; exit 2; }
if [ "$(id -u)" -ne 0 ]; then
  sudo -v || { echo "FAILED: this account cannot use sudo"; exit 1; }
  echo "sudo: yes"
  exec sudo bash "$0" "$MODE" "$NAME"
fi
umask 022
python3 -I - "$MODE" "$NAME" <<'P'
import difflib, hashlib, json, os, re, subprocess, sys, tempfile, time, urllib.request
mode, name = sys.argv[1:]
STATE = '/var/backups/d506-nginx/' + name
PORT = 8765
HEAD = '# d506: managed by nginx_d506.sh'

def stop(message):
    print('FAILED: ' + message)
    sys.exit(1)

def run(*command):
    return subprocess.run(command, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, universal_newlines=True)

def digest(text):
    return hashlib.sha256(text.encode()).hexdigest()

def read(path):
    with open(path, encoding='utf-8', newline='') as f:
        return f.read()

def write(path, text):
    """Replace the file in one step, keeping its owner and mode."""
    info = os.stat(path)
    fd, temp = tempfile.mkstemp(dir='/var/backups/d506-nginx')
    with os.fdopen(fd, 'w', encoding='utf-8', newline='') as f:
        f.write(text)
    os.chown(temp, info.st_uid, info.st_gid)
    os.chmod(temp, info.st_mode & 0o7777)
    try:
        os.replace(temp, path)
    except OSError:  # another file system
        os.unlink(temp)
        with open(path, 'w', encoding='utf-8', newline='') as f:
            f.write(text)

def blocks(text, start=0, end=None):
    """Yield (header, header start, body start, body end) for each block at this level."""
    end = len(text) if end is None else end
    i = mark = start
    depth, header = 0, None
    while i < end:
        c = text[i]
        if c == '#':
            i = text.find('\n', i, end)
            if i < 0: break
            if depth == 0 and not text[mark:i].split('#')[0].strip(): mark = i + 1
        elif c in '"\'':
            i += 1
            while i < end and text[i] != c: i += 2 if text[i] == '\\' else 1
        elif c == '\\':
            i += 1
        elif c == '{' and not (i and text[i-1] == '$'):
            if depth == 0: header = (' '.join(text[mark:i].split()), mark + len(text[mark:i]) - len(text[mark:i].lstrip()), i + 1)
            depth += 1
        elif c == '}' and depth:
            depth -= 1
            if depth == 0:
                yield header + (i,)
                mark = i + 1
            elif depth < 0: stop('cannot read the site file')
        elif c == ';' and depth == 0:
            mark = i + 1
        i += 1

def plain(text, start, end):
    """The directives directly inside a block, without comments and nested blocks."""
    out, at = [], start
    for _, a, _, b in blocks(text, start, end):
        out.append(text[at:a]); at = b + 1
    out.append(text[at:end])
    return re.sub(r'#[^\n]*', '', ''.join(out))

def reload_or(restore):
    test = run('nginx', '-t')
    if test.returncode:
        restore()
        print(test.stdout)
        stop('nginx -t refused the change; the old file is back and nginx was not reloaded')
    done = run('systemctl', 'reload', 'nginx') if os.path.isdir('/run/systemd/system') else run('nginx', '-s', 'reload')
    if done.returncode:
        restore()
        print(done.stdout)
        stop('reload failed; the old file is back')

def public(path):
    result = run('curl', '-s', '-o', '/dev/null', '-m', '10', '-w', '%{http_code}',
                 '--resolve', name + ':443:127.0.0.1', 'https://' + name + path)
    return result.stdout.strip()

before = run('nginx', '-t')
if before.returncode:
    print(before.stdout)
    stop('nginx already has a configuration problem; nothing was changed')
os.makedirs('/var/backups/d506-nginx', mode=0o700, exist_ok=True) if mode != 'check' else None

if mode == 'undo':
    if not os.path.isfile(STATE + '.json'): stop('no backup for this name')
    state = json.loads(read(STATE + '.json'))
    current = read(state['path'])
    if digest(current) == state['before']:
        print('Already undone'); print('Done'); sys.exit(0)
    if digest(current) != state['after']:
        stop('the site file was edited after the change; nothing was changed. Backup: ' + STATE + '.conf')
    write(state['path'], read(STATE + '.conf'))
    reload_or(lambda: write(state['path'], current))
    print('page ' + public('/'))
    print('Done')
    sys.exit(0)

# Find the one HTTPS server block for this name in the files nginx really loads.
dump = run('nginx', '-T').stdout
paths = []
for path in re.findall(r'^# configuration file (.+):$', dump, re.M):
    real = os.path.realpath(path)
    if real not in paths and os.path.isfile(real): paths.append(real)
found = []
for path in paths:
    text = read(path)
    if name not in text: continue
    level = list(blocks(text))
    for header, _, a, b in list(level):
        if header == 'http': level += list(blocks(text, a, b))
    for header, _, a, b in level:
        if header != 'server': continue
        own = plain(text, a, b)
        names = ' '.join(re.findall(r'\bserver_name\s+([^;]+);', own)).split()
        if name in names and re.search(r'\blisten\s+[^;]*\b443\b', own): found.append((path, text, a, b))
if len(found) != 1: stop('expected one HTTPS site for this name, found %d' % len(found))
path, text, a, b = found[0]
print('site file: ' + path)
inside = list(blocks(text, a, b))
print('locations: ' + ' | '.join(h for h, *_ in inside if h.startswith('location')))
if HEAD in text[a:b]:
    print('nginx already points at D506'); print('page %s | health %s' % (public('/'), public('/api/health'))); print('Done'); sys.exit(0)
roots = [x for x in inside if x[0] == 'location /']
if len(roots) != 1: stop('expected one "location /" in the site, found %d' % len(roots))
if re.search(r'\b(return|rewrite)\b', plain(text, a, b)): stop('the site has its own redirect rule; it needs a person to look')
_, start, body, close = roots[0]
old_body = text[body:close]
if re.search(r'\bproxy_pass\b', old_body): stop('this site already forwards to another program')
new = (HEAD + '\n'
       '    # Files that certificate renewal may place in the web folder stay reachable.\n'
       '    location ^~ /.well-known/acme-challenge/ {' + old_body + '}\n'
       '    location ^~ / {\n'
       '        proxy_pass http://127.0.0.1:%d;\n'
       '        proxy_http_version 1.1;\n'
       '        proxy_set_header Host $host;\n'
       '        proxy_set_header X-Forwarded-For $remote_addr;\n'
       '        proxy_set_header X-Forwarded-Proto $scheme;\n'
       '        proxy_connect_timeout 5s;\n'
       '        proxy_read_timeout 30s;\n'
       '        client_max_body_size 16k;\n'
       '    }') % PORT
changed = text[:start] + new + text[close + 1:]
print(''.join(difflib.unified_diff(text.splitlines(True), changed.splitlines(True), 'now', 'after')))

try:
    ask = urllib.request.Request('http://127.0.0.1:%d/api/health' % PORT, headers={'Host': name})
    health = urllib.request.build_opener(urllib.request.ProxyHandler({})).open(ask, timeout=10).status
except Exception as error:
    health = getattr(error, 'code', 'no answer')
print('D506 on this server: %s' % health)
if mode == 'check':
    print('Nothing was changed'); print('Done'); sys.exit(0)
if health != 200: stop('D506 is not ready for this name; run setup_web.sh first. nginx was not changed')

for suffix, value in (('.conf', text), ('.json', json.dumps({'path': path, 'before': digest(text), 'after': digest(changed)}))):
    with open(STATE + suffix, 'w', encoding='utf-8', newline='') as f: f.write(value)
write(path, changed)
reload_or(lambda: write(path, text))
time.sleep(1)
page, health, staff = public('/'), public('/api/health'), public('/api/staff/requests')
print('page %s | health %s | staff without login %s' % (page, health, staff))
if (page, health, staff) != ('200', '200', '401'):
    write(path, text)
    reload_or(lambda: None)
    stop('the site did not answer as expected; the old file is back')
print('Done')
P
