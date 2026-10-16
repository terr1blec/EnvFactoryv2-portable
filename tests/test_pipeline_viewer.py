"""The phase workflow must preserve state handoffs and explicit difficulty routes."""
import pytest
from flask import Flask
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
    page=response.get_data(as_text=True)
    assert 'Plan. Generate. Evolve.' in page
    assert 'Workflow design' in page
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
    assert phases['final']['walkthrough'][-3:]==['lifecycle/final','envevo/critique','milestone/evolved']
    for id in ['initial','intermediate']:
        assert 'envevo/critique' not in phases[id]['walkthrough']
        assert phases[id]['ending']==['lifecycle/next']
    assert next(edge for edge in model['edges'] if edge['target']=='envevo/critique')['phases']==['final']


def test_three_reviews_route_easy_medium_to_evolution_and_only_hard_to_accept(client):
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
        assert ('difficulty/'+band,'milestone/task') not in edges
    assert ('taskevo/redesign','querygen/design') in edges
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
