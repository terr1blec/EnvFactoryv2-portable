"""Unified viewer app: GenLogger logs at /logs, query samples at /data.

QueryGen writes a log and a sample under the same timestamped basename, so the
two blueprints cross-link: a run header links to its sample (and per-sub_id
deep links jump to the matching turn/step/attempt), and a sample header links
back to its generation log (per-task deep links filter the log's sub_ids).

Run with the toolagent conda env:
    python src/app/viewer.py            # http://localhost:5002
"""
import gzip

from flask import Flask, redirect, request

from log_viewer import log_bp
from data_viewer import data_bp

_GZIP_MIN_BYTES = 16 * 1024
_GZIP_MIMETYPES = ('application/json', 'text/html')


def _gzip_response(resp):
    """Gzip large HTML/JSON responses; trajectories compress ~10x."""
    if (resp.status_code == 200
            and resp.mimetype in _GZIP_MIMETYPES
            and not resp.direct_passthrough
            and (resp.content_length or 0) > _GZIP_MIN_BYTES
            and 'gzip' in request.headers.get('Accept-Encoding', '').lower()):
        resp.set_data(gzip.compress(resp.get_data(), compresslevel=5))
        resp.headers['Content-Encoding'] = 'gzip'
        resp.headers.add('Vary', 'Accept-Encoding')
    return resp


def create_app():
    app = Flask(__name__)
    app.register_blueprint(log_bp, url_prefix='/logs')
    app.register_blueprint(data_bp, url_prefix='/data')
    app.after_request(_gzip_response)

    @app.route('/')
    def home():
        return redirect('/logs/')

    return app


if __name__ == '__main__':
    create_app().run(debug=True, host='0.0.0.0', port=5002)
