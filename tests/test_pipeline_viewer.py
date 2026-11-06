"""Viewer graph integrity, qualified decisions and public trajectory rendering."""
import json
import shutil
import subprocess
from pathlib import Path

import pytest
from flask import Flask
from src.app import data_viewer, log_viewer
from src.app.pipeline_viewer import pipeline_bp

@pytest.fixture
def client():
    app=Flask(__name__)
    app.register_blueprint(pipeline_bp,url_prefix='/pipeline')
    app.testing=True
    return app.test_client()


def test_page_and_assets_work_without_tasks(client):
    response=client.get('/pipeline/')
    assert response.status_code==200
    for asset in ('pipeline_viewer.js','pipeline_viewer.css'):
        assert client.get('/pipeline/assets/'+asset).status_code==200


def test_phase_graphs_have_valid_walkthroughs_and_edge_endpoints(client):
    model=client.get('/pipeline/api/pipeline').json
    ids={node['id'] for node in model['nodes']}
    assert len(ids)==len(model['nodes'])
    for phase in model['phases']:
        assert set(phase['walkthrough'])<=ids
    for edge in model['edges']:
        assert edge['source'] in ids and edge['target'] in ids


def test_walkthrough_transitions_exist_in_the_current_graph(client):
    model=client.get('/pipeline/api/pipeline').json
    for phase in model['phases']:
        edges={(e['source'],e['target']) for e in model['edges'] if phase['id'] in e['phases']}
        # The reviews are parallel siblings; the walkthrough visits each for explanation.
        reviews={'querygen/review','querygen/backward','querygen/forward'}
        for a,b in zip(phase['walkthrough'],phase['walkthrough'][1:]):
            assert (a,b) in edges or a in reviews and b in reviews, (phase['id'],a,b)


def test_node_navigation_targets_exist(client):
    model=client.get('/pipeline/api/pipeline').json
    ids={n['id'] for n in model['nodes']}
    for n in model['nodes']:
        if 'next' in n: assert n['next'] in ids
        for route in n.get('returns',[])+n.get('routes',[]): assert route['target'] in ids


def test_log_viewer_scans_legacy_and_v3_roots(tmp_path, monkeypatch):
    legacy = tmp_path / "log"
    current = tmp_path / "log_v3"
    (legacy / "EnvGen").mkdir(parents=True)
    (current / "QueryGen").mkdir(parents=True)
    legacy_run = legacy / "EnvGen" / "20260901_010101_env.json"
    current_run = current / "QueryGen" / "20260901_020202_query.json"
    legacy_run.write_text("{}", encoding="utf-8")
    current_run.write_text("{}", encoding="utf-8")

    monkeypatch.setattr(log_viewer, "_LOG_ROOTS", (str(legacy), str(current)))
    log_viewer._scan_cache.clear()

    assert log_viewer.get_available_log_directories() == ["EnvGen", "QueryGen"]
    assert log_viewer.scan_log_folders() == [
        str(current_run),
        str(legacy_run),
    ]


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
