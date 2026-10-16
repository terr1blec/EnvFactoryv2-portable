import json
from pathlib import Path
import shutil
import subprocess

import pytest
from flask import Flask
from src.app import data_viewer


EVENTS = [
    {"call_id": 0, "name": "app_book", "arguments": {"id": "a"}, "result": "booked a"},
    {"call_id": 2, "name": "final_reply", "arguments": None, "result": "All booked."},
]


def test_case_api_uses_qualified_grade_report(monkeypatch):
    task = {"construction": {
        "cases": [{"id": "alternative", "trajectory": EVENTS, "judge_decision": True}],
        "grade_reports": {"alternative": {"success": False, "reward": 0.0}},
    }}
    monkeypatch.setattr(data_viewer, "get_sample_indices", lambda: [])
    monkeypatch.setattr(data_viewer, "find_sample_index", lambda *a: {"file_path": "unused"})
    monkeypatch.setattr(data_viewer, "load_sample_by_file", lambda *a: {"turns": [{"tasks": [task]}]})
    monkeypatch.setattr(data_viewer, "_judge_sft_preview", lambda *a: {})
    app = Flask(__name__)
    app.register_blueprint(data_viewer.data_bp)
    response = app.test_client().get("/api/sample/example/task/0/0")
    assert response.status_code == 200
    case = response.json["attempts"][0]
    assert case["trajectory"] == EVENTS
    assert case["rubric_fcn_decision"] is False
    assert case["grade_success"] is False
    assert case["llm_judge_decision"] is True


def test_viewer_renders_normalized_calls_and_final_reply():
    node = shutil.which("node")
    if not node:
        pytest.skip("Node required for the browser renderer regression")
    template = Path("src/app/templates/data_viewer.html").read_text()
    renderer = "function renderTrajectory" + template.split("function renderTrajectory", 1)[1].split("function renderSftMessages", 1)[0]
    script = """
        const block = (type, icon, label, content) => label + ':' + content;
        const asJson = JSON.stringify, asContent = String, escapeHtml = String;
        const renderToolResponses = value => JSON.stringify(value);
    """ + renderer + "\nprocess.stdout.write(renderTrajectory(" + json.dumps(EVENTS) + "));"
    result = subprocess.run([node], input=script, text=True, capture_output=True, check=True)
    assert "app_book" in result.stdout
    assert '"id":"a"' in result.stdout
    assert "booked a" in result.stdout
    assert "All booked." in result.stdout
