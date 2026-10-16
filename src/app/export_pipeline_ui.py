"""Export the pipeline viewer as a static website, without a Flask runtime."""
import argparse
import shutil
from pathlib import Path

from flask import Flask, render_template
from pipeline_viewer import pipeline_bp

APP_DIR = Path(__file__).resolve().parent


def export(destination: Path) -> None:
    app = Flask(__name__, template_folder=str(APP_DIR / 'templates'))
    app.register_blueprint(pipeline_bp, url_prefix='/pipeline')
    with app.test_request_context('/'):
        html = render_template('pipeline_viewer.html')
    html = html.replace('data-model-url="/pipeline/api/pipeline"',
                        'data-model-url="/pipeline/assets/pipeline_agent_guide.json"')
    assets = destination / 'pipeline' / 'assets'
    assets.mkdir(parents=True, exist_ok=True)
    for filename in ('pipeline_viewer.js', 'pipeline_viewer.css', 'pipeline_agent_guide.json'):
        shutil.copyfile(APP_DIR / 'static' / filename, assets / filename)
    (destination / 'index.html').write_text(html, encoding='utf-8')
    (destination / 'pipeline' / 'index.html').write_text(html, encoding='utf-8')
    print(f'Static pipeline exported to {destination.resolve()}')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('destination', type=Path)
    export(parser.parse_args().destination)
