"""The phase workflow must preserve state handoffs and explicit difficulty routes."""
import json
import shutil
import subprocess
from pathlib import Path

import pytest
import yaml
from flask import Flask
from src.app import data_viewer, log_viewer
from src.app.pipeline_viewer import pipeline_bp
from src.gen.env_gen.evolve import PRODUCTION_ACTIONS

@pytest.fixture
def client():
    app=Flask(__name__)
    app.register_blueprint(pipeline_bp,url_prefix='/pipeline')
    app.testing=True
    return app.test_client()


def test_page_and_assets_work_without_tasks(client):
    response=client.get('/pipeline/')
    assert response.status_code==200
    page=response.get_data(as_text=True)
    assert 'Plan. Generate. Evolve.' in page
    assert 'Current pipeline · Oct 19' in page
    assert page.index('class="planner"')<page.index('class="lanes"')
    assert 'role="tablist"' in page
    assert 'task-filter' not in page
    for asset in ('pipeline_viewer.js','pipeline_viewer.css'):
        assert client.get('/pipeline/assets/'+asset).status_code==200


def test_initial_seeds_and_later_phases_advance_existing_state(client):
    model=client.get('/pipeline/api/pipeline').json
    phases={phase['id']:phase for phase in model['phases']}
    assert list(phases)==['initial','intermediate','final']
    initial=phases['initial']['setup']
    assert 'ecosystem/plan' in initial and 'envgen/research' in initial
    assert 'scengen/seed' in initial and 'scengen/advance' not in initial
    assert 'lifecycle/opening' not in {node['id'] for node in model['nodes']}
    assert next(node for node in model['nodes'] if node['id']=='scengen/plan')['label']=='Plan'
    edges={(edge['source'],edge['target']) for edge in model['edges']}
    assert ('milestone/environment','scengen/seed') in edges
    assert ('scengen/seed','querygen/design') in edges
    assert ('scengen/advance','querygen/design') in edges
    for id in ['intermediate','final']:
        assert phases[id]['setup']==['lifecycle/previous','scengen/advance']
        assert not any(node.startswith(('envgen/','ecosystem/')) for node in phases[id]['walkthrough'])
        assert 'scengen/seed' not in phases[id]['walkthrough']
        assert 'scengen/plan' not in phases[id]['walkthrough']
        assert phases[id]['walkthrough'][:2]==['lifecycle/previous','scengen/advance']
        assert not any(edge['source']=='scengen/plan' and id in edge['phases'] for edge in model['edges'])


def test_only_final_phase_ends_with_environment_evolution(client):
    model=client.get('/pipeline/api/pipeline').json
    phases={phase['id']:phase for phase in model['phases']}
    assert phases['final']['walkthrough'][-4:]==['envevo/critique','envevo/decompose','envevo/validate','milestone/evolved']
    for id in ['initial','intermediate']:
        assert 'envevo/critique' not in phases[id]['walkthrough']
        assert phases[id]['ending']==['lifecycle/next']
    assert next(edge for edge in model['edges'] if edge['target']=='envevo/critique')['phases']==['final']


def test_reviews_route_to_bounded_evolution_with_parent_fallback(client):
    model=client.get('/pipeline/api/pipeline').json
    edges={(edge['source'],edge['target']) for edge in model['edges']}
    for judge in ['review','backward','forward']:
        assert ('querygen/execute','querygen/'+judge) in edges
        assert ('querygen/'+judge,'reviews/pass') in edges
        assert ('querygen/'+judge,'querygen/difficulty') not in edges
        assert ('querygen/'+judge,'milestone/task') not in edges
    assert ('reviews/pass','querygen/difficulty') in edges
    for band in ['easy','medium','hard']:
        assert ('querygen/difficulty','difficulty/'+band) in edges
    for band in ['easy','medium']:
        assert ('difficulty/'+band,'taskevo/redesign') in edges
        assert ('difficulty/'+band,'milestone/task') in edges # disabled or spent evolution budget
    assert ('taskevo/redesign','querygen/design') not in edges
    for source,target in [('taskevo/redesign','taskevo/build'),('taskevo/build','taskevo/witness'),
                          ('taskevo/witness','taskevo/child'),('taskevo/witness','taskevo/parent'),
                          ('taskevo/child','querygen/difficulty'),('taskevo/child','milestone/task'),
                          ('taskevo/parent','milestone/task')]:
        assert (source,target) in edges
    assert ('difficulty/hard','milestone/task') in edges
    assert ('milestone/task','gradegen/contrast') in edges


def test_phase_graphs_have_valid_walkthroughs_and_edge_endpoints(client):
    model=client.get('/pipeline/api/pipeline').json
    ids={node['id'] for node in model['nodes']}
    assert len(ids)==len(model['nodes'])
    for phase in model['phases']:
        assert set(phase['walkthrough'])<=ids
    for edge in model['edges']:
        assert edge['source'] in ids and edge['target'] in ids
        assert set(edge['phases'])<={'initial','intermediate','final'}
    for node in model['nodes']:
        assert node['type'] in {'Agent','Host','Data'}
        assert node['role']
        for field in ('input','output'):
            assert node[field]
            assert all(item['key'] and item['value'] for item in node[field])
        assert len(node['label'].split())<=4
        assert 'source' not in node
    types={node['id']:node['type'] for node in model['nodes']}
    assert types['querygen/execute']==types['gradegen/qualify']=='Host'
    assert all(types[id]=='Data' for id in ('lifecycle/previous','lifecycle/final'))


def test_failed_reviews_return_by_owner_with_design_priority(client):
    model=client.get('/pipeline/api/pipeline').json
    nodes={node['id']:node for node in model['nodes']}
    edges={(edge['source'],edge['target']) for edge in model['edges']}
    for judge in ('review','backward','forward'):
        assert ('querygen/'+judge,'reviews/route') in edges
    for owner in ('design','propose'):
        assert ('reviews/route','querygen/'+owner) in edges
    outputs={item['key']:item['value'] for item in nodes['reviews/route']['output']}
    assert 'priority' in outputs['Design']
    assert 'Infrastructure failures stop' in outputs['Stop']
    assert [route['target'] for route in nodes['querygen/forward']['returns']]==['querygen/propose']
    for judge in ('review','backward'):
        assert {route['target'] for route in nodes['querygen/'+judge]['returns']}=={'querygen/design','querygen/propose'}
    assert nodes['reviews/route']['label']=='Fail'
    assert nodes['reviews/pass']['label']=='Pass'
    assert nodes['reviews/pass']['next']=='querygen/difficulty'


def test_review_outcomes_are_inline_in_querygen_not_in_world_column(client):
    page=client.get('/pipeline/').get_data(as_text=True)
    assert 'class="review-repairs"' not in page
    assert 'ON REVIEW FAILURE' not in page
    task=page.split('<section class="lane task">',1)[1].split('</section>',1)[0]
    assert task.index('id="querygen-reviews"')<task.index('id="review-results"')<task.index('id="difficulty-node"')
    world=page.split('<section class="lane environment">',1)[1].split('</section>',1)[0]
    assert 'review-results' not in world


def test_walkthrough_transitions_exist_in_the_current_graph(client):
    model=client.get('/pipeline/api/pipeline').json
    for phase in model['phases']:
        edges={(e['source'],e['target']) for e in model['edges'] if phase['id'] in e['phases']}
        # The reviews are parallel siblings; the walkthrough visits each for explanation.
        reviews={'querygen/review','querygen/backward','querygen/forward'}
        for a,b in zip(phase['walkthrough'],phase['walkthrough'][1:]):
            assert (a,b) in edges or a in reviews and b in reviews, (phase['id'],a,b)


def test_environment_evolution_reuses_envgen_and_preserves_all_outcomes(client):
    model=client.get('/pipeline/api/pipeline').json
    edges={(e['source'],e['target']) for e in model['edges']}
    for action in ['repair','clarify','extend','request','decompose','unchanged']:
        assert ('envevo/critique','envevo/'+action) in edges
    for action in ['repair','clarify','extend','decompose']:
        assert ('envevo/'+action,'envevo/validate') in edges
    assert ('envevo/request','milestone/requested') in edges
    assert ('envevo/validate','milestone/evolved') in edges
    assert ('envevo/validate','milestone/library-kept') in edges
    nodes={n['id']:n for n in model['nodes']}
    validation=' '.join(x['value'] for x in nodes['envevo/validate']['input'])
    assert 'exact' in validation and 'Reads must not mutate state' in validation
    assert nodes['envevo/validate']['type']=='Host'


def test_unqualified_grade_keeps_a_diagnostic_commit_route(client):
    model=client.get('/pipeline/api/pipeline').json
    edges={(e['source'],e['target']) for e in model['edges']}
    assert ('gradegen/qualify','gradegen/unqualified') in edges
    assert ('gradegen/unqualified','lifecycle/commit') in edges
    assert ('gradegen/qualify','gradegen/grade') in edges


def test_node_navigation_targets_exist_and_no_solver_is_a_stage(client):
    model=client.get('/pipeline/api/pipeline').json
    ids={n['id'] for n in model['nodes']}
    assert not any('solver' in id for id in ids)
    for n in model['nodes']:
        if 'next' in n: assert n['next'] in ids
        for route in n.get('returns',[])+n.get('routes',[]): assert route['target'] in ids


def test_offline_evolution_actions_are_distinct_from_production_defaults(client):
    model=client.get('/pipeline/api/pipeline').json
    nodes={node['id']:node for node in model['nodes']}
    config_path=Path(__file__).resolve().parents[1]/'configs/gen/env_gen.yaml'
    production=set(yaml.safe_load(config_path.read_text()).get('evolve_actions',PRODUCTION_ACTIONS))
    for action in {'repair','clarify','extend','request','decompose'}:
        hint=nodes['envevo/'+action].get('hint','')
        assert ('Offline opt-in' in hint)==(action not in production)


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
