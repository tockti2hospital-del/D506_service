"""Read-only HTTPS, CORS and session checks. Never submit or modify a request."""
import argparse
import json
import ssl
import sys
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import Request, urlopen

from deployment import DEFAULT_GITHUB_ORIGIN, web_origin


class CheckFailed(RuntimeError):
    pass


def fetch(url, method='GET', headers=None):
    request = Request(url, method=method, headers={'User-Agent': 'D506-HTTPS-Check/1.3', **(headers or {})})
    try:
        response = urlopen(request, timeout=20, context=ssl.create_default_context())
    except HTTPError as error:
        response = error
    with response:
        expected = urlsplit(url)._replace(path='', query='', fragment='').geturl()
        actual = urlsplit(response.url)._replace(path='', query='', fragment='').geturl()
        if web_origin(actual) != web_origin(expected):
            raise CheckFailed('API redirects to a different origin')
        body = response.read(1024 * 1024 + 1)
        if len(body) > 1024 * 1024:
            raise CheckFailed('API response is unexpectedly large')
        return response.status, response.headers, body


def verify_api(api_url, github_origin=DEFAULT_GITHUB_ORIGIN, transport=fetch):
    origin, frontend = web_origin(api_url), web_origin(github_origin)
    passed = []

    def require(condition, label):
        if not condition:
            raise CheckFailed(label)

    def get(path, method='GET', headers=None, code=200, cross=False):
        status, response_headers, body = transport(origin + path, method, headers or {})
        require(status == code, method + ' ' + path + ': expected ' + str(code) + ', got ' + str(status))
        if cross:
            require(response_headers.get('Access-Control-Allow-Origin') == frontend, 'CORS origin must match GitHub Pages exactly')
            require(not response_headers.get('Access-Control-Allow-Credentials'), 'Public CORS must not use credentialed cookies')
            require('origin' in response_headers.get('Vary', '').lower(), 'CORS responses must vary by Origin')
        return response_headers, body

    def read_json(body):
        try:
            value = json.loads(body)
        except (ValueError, UnicodeError):
            raise CheckFailed('API did not return valid JSON') from None
        require(isinstance(value, dict), 'API must return a JSON object')
        return value

    _, body = get('/api/health')
    health = read_json(body)
    require(health.get('status') == 'ok' and health.get('database') == 'connected', 'MySQL health is not connected')
    passed.append('HTTPS certificate and MySQL health')
    _, body = get('/')
    require(b'id="loginForm"' in body, 'Staff page is missing')
    passed.append('Staff page served by API origin')
    response_headers, _ = get('/api/bootstrap')
    cookie = response_headers.get('Set-Cookie', '')
    require('d506_session=' in cookie and 'secure' in cookie.lower()
            and 'httponly' in cookie.lower() and 'samesite=lax' in cookie.lower(), 'Staff session cookie is not Secure / HttpOnly / SameSite=Lax')
    passed.append('Secure first-party staff session cookie')
    get('/api/staff/requests', code=401)
    passed.append('Staff requests require authentication')
    response_headers, body = get('/api/public/bootstrap', headers={'Origin': frontend}, cross=True)
    require(not response_headers.get('Set-Cookie'), 'Public bootstrap must be cookie-free')
    public = read_json(body)
    require(public.get('staff_url') == origin + '/#staff', 'Configured public API URL does not match this URL')
    require(isinstance(public.get('public_token'), str) and len(public['public_token']) >= 40, 'Public token is missing')
    districts = public.get('districts')
    require(isinstance(districts, list) and bool(districts), 'No districts returned')
    require(type(public.get('facility_count')) is int and public['facility_count'] > 0, 'No active facilities returned')
    district_id = districts[0].get('id')
    require(type(district_id) is int and district_id > 0, 'Invalid district identifier')
    _, body = get('/api/facilities?district_id=' + str(district_id), headers={'Origin': frontend}, cross=True)
    require(isinstance(read_json(body).get('facilities'), list), 'Facility selector API is invalid')
    response_headers, _ = get('/api/requests', method='OPTIONS', headers={'Origin': frontend,
        'Access-Control-Request-Method': 'POST',
        'Access-Control-Request-Headers': 'content-type, x-d506-public-token'}, code=204, cross=True)
    require(response_headers.get('Access-Control-Allow-Methods') == 'POST', 'Submit preflight must allow POST')
    allowed_headers = {part.strip().lower() for part in response_headers.get('Access-Control-Allow-Headers', '').split(',')}
    require({'content-type', 'x-d506-public-token'} <= allowed_headers, 'Submit preflight headers are missing')
    passed.append('GitHub Pages bootstrap, facility selector and submit preflight')
    response_headers, _ = get('/api/public/bootstrap', headers={'Origin': 'https://untrusted.example.invalid'}, code=403)
    require(not response_headers.get('Access-Control-Allow-Origin'), 'An untrusted origin was allowed')
    response_headers, _ = get('/api/staff/requests', headers={'Origin': frontend}, code=403)
    require(not response_headers.get('Access-Control-Allow-Origin'), 'Staff APIs must not be exposed to public CORS')
    passed.append('Untrusted origins and public access to staff APIs rejected')
    return passed


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--url', required=True, help='Real public HTTPS API origin, without /api')
    parser.add_argument('--github-origin', default=DEFAULT_GITHUB_ORIGIN)
    args = parser.parse_args()
    try:
        for result in verify_api(args.url, args.github_origin):
            print('PASS:', result)
    except (CheckFailed, ValueError, OSError, URLError) as error:
        print('HTTPS CHECK FAILED:', str(error))
        return 1
    print('HTTPS CHECK OK - next: submit one test request in the browser and complete the staff workflow')
    return 0


if __name__ == '__main__':
    sys.exit(main())
