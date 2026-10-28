"""Unified viewer: workflow at /pipeline, evolution at /env-evo,
GenLogger logs at /logs, query samples at /data.

QueryGen writes a log and a sample under the same timestamped basename, so the
two blueprints cross-link: a run header links to its sample (and per-sub_id
deep links jump to the matching turn/step/attempt), and a sample header links
back to its generation log (per-task deep links filter the log's sub_ids).

Run with the toolagent conda env:
    python src/app/viewer.py            # http://localhost:5002
"""
import gzip

from flask import Flask, redirect, request


def _register_blueprints(app: Flask) -> None:
    # Lazy imports keep the pipeline viewer usable when optional heavy deps
    # (torch-backed data helpers) are slow to load.
    from pipeline_viewer import pipeline_bp
    from env_evo_viewer import env_evo_bp

    app.register_blueprint(pipeline_bp, url_prefix='/pipeline')
    app.register_blueprint(env_evo_bp, url_prefix='/env-evo')
    try:
        from log_viewer import log_bp
        from data_viewer import data_bp
    except Exception as exc:  # pragma: no cover - optional sibling viewers
        print(f'log/data viewers unavailable: {exc}')
        return
    app.register_blueprint(log_bp, url_prefix='/logs')
    app.register_blueprint(data_bp, url_prefix='/data')

_GZIP_MIN_BYTES = 16 * 1024
_GZIP_MIMETYPES = ('application/json', 'text/html')


def _gzip_response(resp):
    """Gzip large HTML/JSON responses; trajectories compress ~10x."""
    if (resp.status_code == 200
            and resp.mimetype in _GZIP_MIMETYPES
            and not resp.headers.get('Content-Encoding')
            and not resp.direct_passthrough
            and (resp.content_length or 0) > _GZIP_MIN_BYTES
            and request.accept_encodings['gzip'] > 0):
        resp.set_data(gzip.compress(resp.get_data(), compresslevel=5))
        resp.headers['Content-Encoding'] = 'gzip'
        resp.headers.add('Vary', 'Accept-Encoding')
    return resp


def create_app():
    app = Flask(__name__)
    app.config['MAX_CONTENT_LENGTH'] = 32 * 1024 * 1024
    _register_blueprints(app)
    app.after_request(_gzip_response)

    @app.route('/')
    def home():
        return redirect('/pipeline/')

    return app


if __name__ == '__main__':
    create_app().run(debug=True, host='0.0.0.0', port=5002)
