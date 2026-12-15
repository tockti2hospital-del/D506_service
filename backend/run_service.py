from waitress import serve
from service import create_app, load_settings

def server_options(settings):
    proxy={}
    if settings.get('trust_proxy'):
        proxy={'trusted_proxy':'127.0.0.1','trusted_proxy_count':1,
               'trusted_proxy_headers':{'x-forwarded-for','x-forwarded-proto'}}
    return dict(host='127.0.0.1', port=int(settings.get('port',8765)), threads=4,
                max_request_body_size=16384, expose_tracebacks=False,
                clear_untrusted_proxy_headers=True, **proxy)


if __name__ == '__main__':
    settings=load_settings()
    # Bind only to loopback. External HTTPS is configured separately by the server owner.
    serve(create_app(settings), **server_options(settings))
