"""Deployment helpers using only the Python standard library."""
import json
import re
from urllib.parse import urlsplit


DEFAULT_GITHUB_ORIGIN = 'https://tockti2hospital-del.github.io'


def web_origin(value, allow_local=False):
    """Accept one explicit origin, never credentials, a wildcard or a URL path."""
    if not isinstance(value, str):
        raise ValueError('ต้องระบุ URL ของเว็บไซต์')
    parsed = urlsplit(value.strip())
    if (not parsed.hostname or parsed.username or parsed.password or parsed.query or parsed.fragment
            or parsed.path not in ('', '/')
            or not re.fullmatch(r'[a-zA-Z0-9][a-zA-Z0-9.-]*', parsed.hostname)):
        raise ValueError('ใช้ origin เช่น https://api.example.org โดยไม่มี path หรือเครื่องหมาย *')
    if parsed.scheme != 'https' and not (
            allow_local and parsed.scheme == 'http' and parsed.hostname in ('localhost', '127.0.0.1')):
        raise ValueError('ต้องใช้ HTTPS; HTTP อนุญาตเฉพาะโหมดทดสอบ localhost')
    port = parsed.port
    if port is not None and not 1 <= port <= 65535:
        raise ValueError('พอร์ตไม่ถูกต้อง')
    suffix = '' if port is None or (parsed.scheme, port) in (('https', 443), ('http', 80)) else ':' + str(port)
    return parsed.scheme + '://' + parsed.hostname.lower() + suffix


def frontend_config(origin, allow_local=False):
    return ('// Public HTTPS API URL only. Never add MySQL or SSH credentials.\n'
            'window.D506_CONFIG = Object.freeze('
            + json.dumps({'apiBaseUrl': web_origin(origin, allow_local)}, ensure_ascii=True) + ');\n')
