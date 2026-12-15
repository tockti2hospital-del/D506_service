"""Generate service and HTTPS configuration; never change system services."""
import argparse
import getpass
import json
from pathlib import Path
import re
import sys
from urllib.parse import urlsplit

from deployment import frontend_config, web_origin

ROOT = Path(__file__).resolve().parent


def quote(value):
    value = str(value)
    if '\n' in value or '\r' in value or '\x00' in value:
        raise ValueError('Invalid service path')
    return '"' + value.replace('\\', '\\\\').replace('"', '\\"').replace('%', '%%') + '"'


def render_unit(root, user):
    if not re.fullmatch(r'[a-z_][a-z0-9_-]{0,31}', user) or user in ('root', 'nobody'):
        raise ValueError('Use the non-root account that owns this application')
    root = Path(root).resolve()
    return ('[Unit]\nDescription=D506 Smart Service\nAfter=network-online.target\n'
            'Wants=network-online.target\n\n[Service]\nType=simple\nUser=' + user
            + '\nWorkingDirectory=' + str(root).replace('%', '%%') + '\n'
            'ExecStart=' + quote(root / '.venv/bin/python') + ' -u ' + quote(root / 'run_service.py') + '\n'
            'Environment=PYTHONDONTWRITEBYTECODE=1\nRestart=on-failure\nRestartSec=5\n'
            'TimeoutStopSec=30\nUMask=0077\nNoNewPrivileges=true\nPrivateTmp=true\n'
            'ProtectSystem=strict\nProtectHome=read-only\nReadWritePaths=' + quote(root / 'instance')
            + '\n\n[Install]\nWantedBy=multi-user.target\n')


def render_proxy(port):
    if not 1024 <= int(port) <= 65535:
        raise ValueError('Invalid loopback web port')
    return ('# Include only inside this app\'s dedicated HTTPS server block.\n'
            '# Staff workspace and API share this domain. Do not add wildcard CORS.\n'
            'location / {\n    proxy_pass http://127.0.0.1:' + str(port) + ';\n'
            '    proxy_http_version 1.1;\n    proxy_set_header Host $host;\n'
            '    proxy_set_header X-Forwarded-For $remote_addr;\n'
            '    proxy_set_header X-Forwarded-Proto $scheme;\n'
            '    proxy_connect_timeout 5s;\n    proxy_read_timeout 30s;\n'
            '    client_max_body_size 16k;\n}\n')


def render_caddy(api_url, port):
    origin = web_origin(api_url)
    render_proxy(port)
    return ('# Merge this site block into the administrator\'s Caddy configuration.\n'
            '# Requires public DNS and access to the ACME challenge ports.\n'
            '# Do not replace another application\'s existing configuration.\n'
            + origin + ' {\n    reverse_proxy 127.0.0.1:' + str(port) + ' {\n'
            '        header_up X-Forwarded-For {remote_host}\n'
            '        header_up X-Forwarded-Proto {scheme}\n    }\n}\n')


def render_nginx(api_url, port):
    parsed = urlsplit(web_origin(api_url))
    return ('# Example: administrator must supply the certificate paths before nginx -t.\n'
            'server {\n    listen ' + str(parsed.port or 443) + ' ssl;\n'
            '    server_name ' + parsed.hostname + ';\n'
            '    ssl_certificate /PATH/TO/fullchain.pem;\n'
            '    ssl_certificate_key /PATH/TO/privkey.pem;\n'
            + '\n'.join('    ' + line for line in render_proxy(port).splitlines()) + '\n}\n')


def prepare_files(root, user, settings, api_url=None):
    root = Path(root).resolve()
    port = int(settings.get('port', 8765))
    render_proxy(port)
    origin = web_origin(api_url or settings['public_base_url']) if (api_url or settings.get('public_base_url')) else None
    target = root / 'instance' / 'deploy'
    target.mkdir(parents=True, exist_ok=True, mode=0o700)
    files = {'d506-smart-service.service': render_unit(root, user),
             'nginx-https-location.conf': render_proxy(port)}
    if origin:
        files.update({'Caddyfile': render_caddy(origin, port),
                      'nginx-site.example.conf': render_nginx(origin, port),
                      'config.js': frontend_config(origin)})
    for name, content in files.items():
        (target / name).write_text(content, encoding='utf-8')
    return target, list(files)


def main():
    parser = argparse.ArgumentParser(description='Prepare systemd and HTTPS files for the administrator')
    parser.add_argument('--user', default=getpass.getuser())
    parser.add_argument('--api-url', help='Real HTTPS origin assigned by the agency administrator')
    args = parser.parse_args()
    if sys.platform != 'linux':
        raise RuntimeError('Run this on the Linux server after install.py')
    if not (ROOT / '.venv/bin/python').is_file() or not (ROOT / 'instance/config.json').is_file():
        raise RuntimeError('Run python3 install.py first')
    settings = json.loads((ROOT / 'instance/config.json').read_text(encoding='utf-8'))
    target, files = prepare_files(ROOT, args.user, settings, args.api_url)
    for name in files:
        print('Prepared:', target / name)
    if 'Caddyfile' not in files:
        print('ยังไม่มี URL HTTPS: ผู้ดูแลกำหนดชื่อแล้วรันอีกครั้งด้วย --api-url https://ชื่อจริง')
    print('No system services, firewall, DNS, or HTTPS settings were changed.')
    print('Administrator steps: see ../docs/SERVER_ADMIN_TH.md')


if __name__ == '__main__':
    try:
        main()
    except (RuntimeError, OSError, ValueError) as error:
        print(str(error))
        sys.exit(1)
