"""Standalone pipeline walkthrough UI (no heavy data_viewer imports)."""
import os
import sys
from pathlib import Path

APP_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(APP_DIR))

from flask import Flask
from pipeline_viewer import pipeline_bp

app = Flask(__name__, template_folder=str(APP_DIR / "templates"))
app.register_blueprint(pipeline_bp, url_prefix="/pipeline")


@app.route("/")
def home():
    from flask import redirect
    return redirect("/pipeline/")

if __name__ == "__main__":
    port = int(os.environ.get("PORT", "5012"))
    host = os.environ.get("HOST", "127.0.0.1")
    root = os.environ.get("TASK_ROOT")
    print("TASK_ROOT=" + str(root), flush=True)
    print(f"listening {host}:{port}", flush=True)
    app.run(host=host, port=port, debug=False, use_reloader=False)
