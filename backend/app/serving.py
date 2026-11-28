# Added by the mirofish-local fork (2026-11-28, package F2). AGPL-3.0.
"""Serving the built front end under /consumers/ and the /consumers/api/* path alias."""

import os

from flask import Flask, Response, redirect, send_from_directory

PREFIX = '/consumers'
ALIAS_PREFIX = PREFIX + '/api'
NO_FRONT_END = 'The front end is not built: run "npm run build" in the frontend folder (the API still works).\n'


class ApiAliasMiddleware:
    """WSGI middleware: /consumers/api/<rest> is answered as /api/<rest> (no second copy of the routes)."""

    def __init__(self, wsgi_app):
        self.wsgi_app = wsgi_app

    def __call__(self, environ, start_response):
        path = environ.get('PATH_INFO', '')
        if path == ALIAS_PREFIX or path.startswith(ALIAS_PREFIX + '/'):
            environ['PATH_INFO'] = path[len(PREFIX):]
        return self.wsgi_app(environ, start_response)


def register_front_end(app: Flask) -> None:
    """GET / goes to /consumers/; /consumers/ serves app.config['STATIC_DIR'] (read per request)."""

    def static_dir() -> str:
        return app.config['STATIC_DIR']

    def missing() -> Response:
        return Response(NO_FRONT_END, status=404, mimetype='text/plain')

    @app.route('/')
    def root():
        return redirect(PREFIX + '/', code=302)

    @app.route(PREFIX, strict_slashes=False)
    def consumers_root():
        return redirect(PREFIX + '/', code=302)

    @app.route(PREFIX + '/', defaults={'path': ''})
    @app.route(PREFIX + '/<path:path>')
    def consumers(path: str):
        folder = static_dir()
        index = os.path.join(folder, 'index.html')
        if not os.path.isfile(index):
            return missing()
        if path:
            candidate = os.path.realpath(os.path.join(folder, path))
            inside = candidate == os.path.realpath(folder) or candidate.startswith(os.path.realpath(folder) + os.sep)
            if inside and os.path.isfile(candidate):
                return send_from_directory(folder, path)
            if path.startswith('assets/'):
                return Response('Not found\n', status=404, mimetype='text/plain')
        # history-mode router: any other path is a page of the front end
        return send_from_directory(folder, 'index.html')

    app.wsgi_app = ApiAliasMiddleware(app.wsgi_app)
