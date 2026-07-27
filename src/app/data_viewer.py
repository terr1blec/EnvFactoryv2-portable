import json
import os
import re
import sys
import time

_BASE_DIR = os.path.dirname(os.path.dirname(os.path.dirname(__file__)))
if _BASE_DIR not in sys.path:
    sys.path.insert(0, _BASE_DIR)

from flask import Blueprint, render_template, request, jsonify

from src.data.process_judge_sft import (
    QUERYGEN_AGENT_JUDGE_PROMPT as DEFAULT_JUDGE_SYSTEM_PROMPT,
    judge_attempt_status,
    resolve_judge_trajectory_mode,
    trajectory_to_sft_messages,
)

# Mounted at /data by viewer.py, which is the single entry point for both the
# log viewer and the data viewer.
data_bp = Blueprint('data', __name__)

SAMPLE_FILE_EXTENSION = ".json"
_DATA_ROOT = os.path.join(_BASE_DIR, "data")

# A sample is identified by its filename (minus extension); QueryGen writes the
# sample and its GenLogger log under the same ``YYYYMMDD_HHMMSS``-prefixed
# basename, which is also how log↔sample counterparts are matched. Requiring the
# prefix keeps sample ids unique and skips foreign JSON that happens to live
# under ``data/`` (mirrors the same guard in log_viewer).
_SAMPLE_FILENAME_RE = re.compile(r'\d{8}_\d{6}')

# Caches: short-lived directory scans (one per selection), an mtime-validated
# per-file parse cache for the heavy full parse, and a much larger meta cache
# holding only the tiny per-file header the dropdown catalog needs.
_scan_cache = {}              # cache_key -> {'files': [paths], 'ts': float}
_SCAN_CACHE_TTL_SECONDS = 10

_sample_cache = {}            # file_path -> {'mtime', 'data', 'ts'}
_MAX_SAMPLE_CACHE_SIZE = 64

_meta_cache = {}              # file_path -> {'mtime', 'meta', 'ts'} (meta may be None)
_MAX_META_CACHE_SIZE = 4096


# ---------- Data directory discovery ----------
def get_available_data_directories():
    """Return names of immediate sub-directories under ``data/``, sorted.

    Each such directory may hold query-sample JSON files. Non-sample JSON is
    tolerated: it simply fails the schema check at load time and is skipped.
    """
    try:
        return sorted(
            name for name in os.listdir(_DATA_ROOT)
            if os.path.isdir(os.path.join(_DATA_ROOT, name))
        )
    except OSError as e:
        print(f"Error scanning for data directories: {e}")
        return []


def resolve_selected_dirs(selected_data_dirs):
    """Map the `data_dirs` query param to a scanner argument.

    'All' present -> None (every dir); explicit names -> that list;
    nothing picked -> None as well, so a first visit shows everything.
    """
    if selected_data_dirs and 'All' in selected_data_dirs:
        return None
    if selected_data_dirs:
        return selected_data_dirs
    return None


def _selected_data_folders(selected_dirs):
    """Resolve selected dir names to existing absolute paths (None -> all dirs)."""
    names = get_available_data_directories() if selected_dirs is None else selected_dirs
    folders = [os.path.join(_DATA_ROOT, name) for name in names]
    return [os.path.abspath(f) for f in folders if os.path.isdir(f)]


# ---------- Scanning & loading ----------
def scan_sample_folders(force_refresh=False, selected_dirs=None):
    """Return sample JSON file paths under the selected dirs, newest first.

    Cached per directory-selection key, so switching selections back and forth
    doesn't rescan. ``force_refresh`` drops every cached scan.
    """
    now = time.time()
    cache_key = 'all' if selected_dirs is None else tuple(sorted(selected_dirs))
    if force_refresh:
        _scan_cache.clear()
    entry = _scan_cache.get(cache_key)
    if entry is not None and now - entry['ts'] < _SCAN_CACHE_TTL_SECONDS:
        return entry['files']

    files = []
    for folder in _selected_data_folders(selected_dirs):
        for root, _dirs, names in os.walk(folder):
            for name in names:
                if name.endswith(SAMPLE_FILE_EXTENSION) and _SAMPLE_FILENAME_RE.match(name):
                    files.append(os.path.join(root, name))

    # Newest first: the zero-padded YYYYMMDD_HHMMSS filename prefix makes
    # reverse-alphabetical order the same as reverse-chronological.
    files.sort(key=os.path.basename, reverse=True)

    _scan_cache[cache_key] = {'files': files, 'ts': now}
    return files


def get_sample_indices(force_refresh=False, max_samples=None, selected_dirs=None):
    """Return sample descriptors ``[{id, file_path, file_idx}]``, newest first."""
    files = scan_sample_folders(force_refresh=force_refresh, selected_dirs=selected_dirs)
    if max_samples:
        files = files[:max_samples]
    return [
        {'id': os.path.splitext(os.path.basename(fp))[0], 'file_path': fp, 'file_idx': i}
        for i, fp in enumerate(files, 1)
    ]


def find_sample_index(sample_id, indices):
    """Return the index descriptor for ``sample_id``, or None."""
    return next((idx for idx in indices if idx['id'] == sample_id), None)


# ---------- Parsing ----------
def _judge_decision(attempt):
    """Judge verdict from the nested judge object."""
    return (attempt.get('judge') or {}).get('decision')


def _judge_acc(task):
    """Judge accuracy (new field), falling back to the legacy acc."""
    return task.get('judge_acc', task.get('acc', 0.0))


def _grade_decision(attempt):
    """Structured grade success, falling back to legacy full-credit signals."""
    success = attempt.get('grade_success')
    if isinstance(success, bool):
        return success
    score = attempt.get('grade_score')
    if score is not None:
        return score >= 1.0
    if attempt.get('grade_decision') is not None:  # legacy explicit verdict
        return attempt.get('grade_decision')
    return attempt.get('rubric_fcn_decision')


def _grade_code(task):
    """Grade function source (new field), falling back to legacy grade/rubric."""
    return task.get('grade_fcn') or task.get('grade') or task.get('rubric', '')


def _grade_acc(task):
    """Grade accuracy (new field), falling back to legacy rubric_acc."""
    return task.get('grade_acc', task.get('rubric_acc', 0.0))


def _consistency(task):
    """Task-level held-out consistency, with legacy fallback."""
    heldout = task.get('grade_heldout_consistency')
    if heldout is not None:
        return heldout
    return task.get('consistency', 0.0)


def _grade_split_metrics(task):
    """Return auditable grade split metrics while preserving legacy samples."""
    has_split = any(
        key in task
        for key in (
            'grade_calibration_indices',
            'grade_heldout_indices',
            'grade_calibration_consistency',
            'grade_heldout_consistency',
        )
    )
    return {
        'has_grade_split': has_split,
        'grade_calibration_indices': task.get('grade_calibration_indices', []) or [],
        'grade_heldout_indices': task.get('grade_heldout_indices', []) or [],
        'grade_calibration_consistency': task.get('grade_calibration_consistency'),
        'grade_heldout_consistency': task.get('grade_heldout_consistency'),
    }


def _task_sig(task):
    """Cheap identity of a task, used to spot the best_task copy among the tasks."""
    if not isinstance(task, dict):
        return None
    return (task.get('evolve_step'), task.get('query'))


def _attempt_sig(attempt):
    """Cheap identity of an attempt, used to spot the best_attempt copy."""
    if not isinstance(attempt, dict):
        return None
    return (
        len(attempt.get('trajectory', []) or []),
        attempt.get('state_diff', ''),
        _judge_decision(attempt),
        _grade_decision(attempt),
    )


def _attempt_counts(attempts):
    """Tally judge/grade outcomes over a task's attempts."""
    n = len(attempts)
    correct = sum(1 for a in attempts if _judge_decision(a))
    graded = sum(1 for a in attempts if _grade_decision(a) is not None)
    disagree = sum(
        1 for a in attempts
        if _grade_decision(a) is not None
        and _grade_decision(a) != _judge_decision(a)
    )
    return {'n': n, 'correct': correct, 'graded': graded, 'disagree': disagree}


def parse_sample_data(raw, file_path=None):
    """Normalize a raw query sample into the structure the viewer renders.

    The heavy ``turns`` (with every attempt trajectory) are kept as-is for the
    lazy per-task API; a compact ``task_index`` of headers drives the page
    outline without shipping any trajectory to the initial render.
    """
    name = os.path.splitext(os.path.basename(file_path))[0] if file_path else 'sample'
    if not isinstance(raw, dict) or 'turns' not in raw:
        return None  # not a query sample; caller skips it

    turns = list(raw.get('turns', []) or [])
    if isinstance(raw.get('current_turn'), dict):
        turns.append(raw['current_turn'])
    task_index = []
    for ti, turn in enumerate(turns):
        best_sig = _task_sig(turn.get('best_task'))
        for ki, task in enumerate(turn.get('tasks', []) or []):
            counts = _attempt_counts(task.get('attempts', []) or [])
            grade_split = _grade_split_metrics(task)
            task_index.append({
                'key': f'{ti}:{ki}',
                'turn_idx': ti,
                'task_idx': ki,
                'evolve_step': task.get('evolve_step', 0),
                'mode': task.get('mode', ''),
                'acc': _judge_acc(task),
                'rubric_acc': _grade_acc(task),
                'consistency': _consistency(task),
                'has_rubric': bool(_grade_code(task)),
                'n_attempts': counts['n'],
                'n_correct': counts['correct'],
                'n_disagree': counts['disagree'],
                'is_best': best_sig is not None and _task_sig(task) == best_sig,
                **grade_split,
            })

    return {
        'sample_id': name,
        'internal_id': raw.get('id', ''),
        'mode': raw.get('mode', ''),
        'completed': bool(raw.get('completed')),
        'error': raw.get('error'),
        'envs': raw.get('envs', []) or [],
        'scenario': raw.get('scenario', ''),
        'init_state': raw.get('init_state', {}) or {},
        'judge_config': raw.get('judge_config', {}) or {},
        'turns': turns,
        'task_index': task_index,
        'n_turns': len(turns),
    }


def _evict_cache_if_needed():
    """Drop the oldest cache entries once the cache grows past its limit."""
    global _sample_cache
    if len(_sample_cache) > _MAX_SAMPLE_CACHE_SIZE:
        keep = int(_MAX_SAMPLE_CACHE_SIZE * 0.8)
        newest = sorted(_sample_cache.items(), key=lambda kv: kv[1]['ts'])[-keep:]
        _sample_cache = dict(newest)


def load_sample_by_file(file_path, use_cache=True):
    """Load and parse one sample file, using an mtime-validated cache."""
    if not os.path.isfile(file_path):
        return None
    try:
        mtime = os.path.getmtime(file_path)
    except OSError:
        return None

    if use_cache:
        cached = _sample_cache.get(file_path)
        if cached and cached['mtime'] == mtime:
            return cached['data']

    try:
        with open(file_path, 'r', encoding='utf-8') as f:
            parsed = parse_sample_data(json.load(f), file_path)
    except (OSError, json.JSONDecodeError) as e:
        print(f"Error reading file {file_path}: {e}")
        return None

    if parsed is None:
        return None

    if use_cache:
        _sample_cache[file_path] = {'mtime': mtime, 'data': parsed, 'ts': time.time()}
        _evict_cache_if_needed()
    return parsed


def _judge_sft_preview(attempt, judge_config):
    judge = attempt.get('judge') or {}
    trajectory = judge.get('trajectory') or []
    status = judge_attempt_status(attempt)
    system_prompt = judge_config.get('system_prompt') or DEFAULT_JUDGE_SYSTEM_PROMPT
    trajectory_mode = resolve_judge_trajectory_mode(judge_config)
    trajectory_compression = judge_config.get('trajectory_compression')
    if trajectory_mode == 'full':
        trajectory_compression = None
    elif trajectory_compression is None:
        trajectory_compression = {}
    return {
        'available': bool(trajectory),
        'eligible_all': status['complete'],
        'eligible_verified': status['verified'],
        'messages': trajectory_to_sft_messages(system_prompt, trajectory) if trajectory else [],
        'tools': judge_config.get('tools', []) or [],
        'metadata': {
            'judge_backend': judge_config.get('backend'),
            'agent_model': judge_config.get('agent_model'),
            'model_family': judge_config.get('model_family'),
            'prompt_version': judge_config.get('prompt_version'),
            'trajectory_mode': trajectory_mode,
            'trajectory_compression': trajectory_compression,
            'termination_reason': attempt.get('termination_reason', ''),
            'judge_termination_reason': judge.get('termination_reason', ''),
            'decision': judge.get('decision'),
            'evidence': judge.get('evidence', ''),
            'grade_score': attempt.get('grade_score'),
            'grade_success': attempt.get('grade_success'),
            'grade_report': attempt.get('grade_report') or {},
            'grade_agreement': status['grade_agreement'],
            'judge_mutated_environment': status['mutated'],
            'judge_state_diff': judge.get('state_diff', ''),
            'judge_retry_count': status['retry_count'],
            'judge_retry_errors': judge.get('retry_errors') or [],
            'judge_error': status['judge_error'],
            'rejection_reasons': status['rejection_reasons'],
        },
    }


# ---------- Cross-sample index (for the Environment / Sample dropdowns) ----------
def _extract_meta(raw, file_path):
    """Lightweight catalog header from a raw sample dict, or None if not a sample."""
    if not isinstance(raw, dict) or 'turns' not in raw:
        return None
    n_turns = len(raw.get('turns') or []) + (1 if isinstance(raw.get('current_turn'), dict) else 0)
    return {
        'id': os.path.splitext(os.path.basename(file_path))[0],
        'file_path': file_path,
        'envs': raw.get('envs', []) or [],
        'mode': raw.get('mode', ''),
        'completed': bool(raw.get('completed')),
        'error': raw.get('error'),
        'n_turns': n_turns,
    }


def load_sample_meta(file_path):
    """Catalog header for one sample, without keeping the heavy parse around.

    The dropdown catalog touches every listed file on each page load, and the
    full-parse cache is far too small to hold them all — so metas get their own
    mtime-validated cache. A file is re-read only when it changes; non-sample
    JSON caches as None so junk files aren't re-read either. A current full
    parse is reused when available.
    """
    try:
        mtime = os.path.getmtime(file_path)
    except OSError:
        return None
    cached = _meta_cache.get(file_path)
    if cached and cached['mtime'] == mtime:
        cached['ts'] = time.time()
        return cached['meta']

    full = _sample_cache.get(file_path)
    if full and full['mtime'] == mtime:
        data = full['data']
        meta = {
            'id': data['sample_id'],
            'file_path': file_path,
            'envs': data['envs'],
            'mode': data['mode'],
            'completed': data['completed'],
            'error': data['error'],
            'n_turns': data['n_turns'],
        }
    else:
        try:
            with open(file_path, 'r', encoding='utf-8') as f:
                meta = _extract_meta(json.load(f), file_path)
        except (OSError, json.JSONDecodeError) as e:
            print(f"Error reading file {file_path}: {e}")
            return None

    _meta_cache[file_path] = {'mtime': mtime, 'meta': meta, 'ts': time.time()}
    if len(_meta_cache) > _MAX_META_CACHE_SIZE:
        keep = int(_MAX_META_CACHE_SIZE * 0.8)
        newest = dict(sorted(_meta_cache.items(), key=lambda kv: kv[1]['ts'])[-keep:])
        _meta_cache.clear()
        _meta_cache.update(newest)
    return meta


def build_sample_catalog(indices):
    """Collect each sample's lightweight meta, for the sample/env dropdowns.

    Returns ``(catalog, environments)`` where catalog is ``[{id, envs, mode,
    completed, error, n_turns}]`` in newest-first order and environments is the
    sorted union of every sample's envs. Only the meta cache is touched; no
    sample is fully parsed here.
    """
    catalog, env_set = [], set()
    for idx in indices:
        meta = load_sample_meta(idx['file_path'])
        if meta is None:
            continue
        env_set.update(meta['envs'])
        catalog.append(meta)
    return catalog, sorted(env_set)


def samples_for_env(catalog, selected_env):
    """Sample ids whose envs include the selected environment (all if 'All')."""
    return [
        entry['id'] for entry in catalog
        if selected_env == 'All' or selected_env in entry['envs']
    ]


def find_run_counterpart(sample_id):
    """Log-viewer run id matching this sample, or None.

    QueryGen writes the query sample and the GenLogger log under the same
    timestamped basename (data/<dir>/X.json ↔ log/<dir>/X.json), so an exact
    id match identifies the counterpart. Imported lazily to avoid a circular
    import (log_viewer looks up samples here the same way).
    """
    import log_viewer
    try:
        indices = log_viewer.get_run_indices()
    except OSError:
        return None
    return next((idx['id'] for idx in indices if idx['id'] == sample_id), None)


# ---------- Outline & summary for one selected sample ----------
def _task_in_scope(card, selected_turn, selected_step):
    """Whether a task card survives the Turn and Step (evolve-step) filters."""
    if selected_turn != 'All' and str(card['turn_idx']) != selected_turn:
        return False
    if selected_step != 'All' and str(card['evolve_step']) != selected_step:
        return False
    return True


def build_sample_outline(sample_data, selected_turn, selected_step):
    """Group the sample's task cards by turn, honoring the Turn and Step filters.

    ``selected_turn`` / ``selected_step`` are 'All' or an index (as a string):
    Turn keeps only that turn's tasks, Step keeps only tasks with that evolve
    step. The scenario and initial state are rendered separately and unaffected.
    """
    turns = {}
    for card in sample_data['task_index']:
        if not _task_in_scope(card, selected_turn, selected_step):
            continue
        turns.setdefault(card['turn_idx'], []).append(card)
    # Emit as an ordered list of {turn_idx, tasks} so the template stays simple.
    return [{'turn_idx': ti, 'tasks': turns[ti]} for ti in sorted(turns)]


def build_accuracy_summary(sample_data, selected_turn, selected_step):
    """Per-task and overall judge/rubric accuracy for the tasks in scope.

    Honors the Turn and Step filters (both task-level) the way the log viewer's
    usage table honors its filters. Overall judge accuracy is over every
    in-scope attempt; overall rubric accuracy is the mean over the in-scope best
    tasks that carry a rubric. The Attempt (pass-k) filter is attempt-level and
    does not change these task-level rollups.
    """
    cards = [
        card for card in sample_data['task_index']
        if _task_in_scope(card, selected_turn, selected_step)
    ]
    rows = []
    tot_attempts = tot_correct = 0
    for card in cards:
        tot_attempts += card['n_attempts']
        tot_correct += card['n_correct']
        rows.append({
            'label': f"turn {card['turn_idx']} · step {card['evolve_step']} · {card['mode']}",
            'attempts': card['n_attempts'],
            'correct': card['n_correct'],
            'judge_acc': card['acc'],
            'rubric_acc': card['rubric_acc'],
            'consistency': card['consistency'],
            'has_rubric': card['has_rubric'],
            'is_best': card['is_best'],
        })
    best_cards = [c for c in cards if c['is_best'] and c['has_rubric']]
    total = {
        'attempts': tot_attempts,
        'correct': tot_correct,
        'judge_acc': (tot_correct / tot_attempts) if tot_attempts else 0.0,
        'rubric_acc': (sum(c['rubric_acc'] for c in best_cards) / len(best_cards)) if best_cards else 0.0,
        'consistency': (sum(c['consistency'] for c in best_cards) / len(best_cards)) if best_cards else 0.0,
        'has_rubric': bool(best_cards),
    }
    return rows, total


def _pretty_init_state(init_state):
    """Render each env's seeded config as a pretty JSON string for display."""
    out = {}
    for env, config in (init_state or {}).items():
        try:
            out[env] = json.dumps(config, ensure_ascii=False, indent=2)
        except (TypeError, ValueError):
            out[env] = str(config)
    return out


# ---------- Routes ----------
@data_bp.route('/')
def index():
    """Main page: render filters and a lightweight outline for one selected sample."""
    selected_sample = request.args.get('sample', 'All')
    selected_env = request.args.get('env', 'All')
    selected_turn = request.args.get('turn', 'All')
    selected_step = request.args.get('step', 'All')
    selected_attempt = request.args.get('attempt', 'All')
    selected_data_dirs = request.args.getlist('data_dirs')
    force_refresh = request.args.get('force_refresh', 'false').lower() == 'true'
    max_samples = request.args.get('max_samples', 200, type=int)

    dirs_for_filter = resolve_selected_dirs(selected_data_dirs)
    indices = get_sample_indices(force_refresh=force_refresh, max_samples=max_samples,
                                 selected_dirs=dirs_for_filter)
    catalog, environments = build_sample_catalog(indices)

    # Environment gates the Sample options: reset a stale env, then narrow the
    # sample list to that env and reset a sample it no longer contains.
    if selected_env != 'All' and selected_env not in environments:
        selected_env = 'All'
    sample_ids = samples_for_env(catalog, selected_env)
    if selected_sample not in sample_ids:
        selected_sample = sample_ids[0] if sample_ids else None

    sample_meta, scenario, init_state_json = None, '', {}
    turn_options, step_options, attempt_options = [], [], []
    turns_outline, summary_rows, summary_total = [], [], {}
    run_counterpart = None
    if selected_sample is not None:
        run_counterpart = find_run_counterpart(selected_sample)
        idx = find_sample_index(selected_sample, indices)
        sample_data = load_sample_by_file(idx['file_path']) if idx else None
        if sample_data:
            task_index = sample_data['task_index']
            # Sample gates the Turn options: reset a turn this sample lacks.
            turn_options = list(range(sample_data['n_turns']))
            if selected_turn != 'All' and not (
                selected_turn.isdigit() and int(selected_turn) < sample_data['n_turns']
            ):
                selected_turn = 'All'
            # Turn gates the Step options (evolve steps within the chosen turn).
            turn_cards = [
                c for c in task_index
                if selected_turn == 'All' or str(c['turn_idx']) == selected_turn
            ]
            step_options = sorted({c['evolve_step'] for c in turn_cards})
            if selected_step != 'All' and not (
                selected_step.isdigit() and int(selected_step) in step_options
            ):
                selected_step = 'All'
            # Turn + Step gate the Attempt (pass-k) options: 0 .. max attempts in scope.
            scope_cards = [
                c for c in turn_cards
                if selected_step == 'All' or str(c['evolve_step']) == selected_step
            ]
            max_attempts = max((c['n_attempts'] for c in scope_cards), default=0)
            attempt_options = list(range(max_attempts))
            if selected_attempt != 'All' and not (
                selected_attempt.isdigit() and int(selected_attempt) < max_attempts
            ):
                selected_attempt = 'All'
            sample_meta = {
                'id': sample_data['sample_id'],
                'internal_id': sample_data['internal_id'],
                'mode': sample_data['mode'],
                'completed': sample_data['completed'],
                'error': sample_data['error'],
                'envs': sample_data['envs'],
                'n_turns': sample_data['n_turns'],
                'n_tasks': len(sample_data['task_index']),
            }
            scenario = sample_data['scenario']
            init_state_json = _pretty_init_state(sample_data['init_state'])
            turns_outline = build_sample_outline(sample_data, selected_turn, selected_step)
            summary_rows, summary_total = build_accuracy_summary(sample_data, selected_turn, selected_step)

    return render_template('data_viewer.html',
                           samples=sample_ids,
                           environments=environments,
                           turns=turn_options,
                           steps=step_options,
                           attempts=attempt_options,
                           selected_sample=selected_sample,
                           selected_env=selected_env,
                           selected_turn=selected_turn,
                           selected_step=selected_step,
                           selected_attempt=selected_attempt,
                           selected_data_dirs=selected_data_dirs,
                           available_data_dirs=get_available_data_directories(),
                           sample_meta=sample_meta,
                           scenario=scenario,
                           init_state_json=init_state_json,
                           turns_outline=turns_outline,
                           summary_rows=summary_rows,
                           summary_total=summary_total,
                           run_counterpart=run_counterpart)


# ---------- API endpoints ----------
@data_bp.route('/api/samples')
def api_samples():
    """Paginated list of available samples."""
    page = request.args.get('page', 1, type=int)
    per_page = request.args.get('per_page', 20, type=int)
    dirs_for_filter = resolve_selected_dirs(request.args.getlist('data_dirs'))

    indices = get_sample_indices(selected_dirs=dirs_for_filter)
    total = len(indices)
    start = (page - 1) * per_page

    return jsonify({
        'samples': indices[start:start + per_page],
        'pagination': {
            'page': page,
            'per_page': per_page,
            'total': total,
            'total_pages': (total + per_page - 1) // per_page,
        },
    })


@data_bp.route('/api/sample/<sample_id>/task/<int:turn_idx>/<int:task_idx>')
def api_sample_task(sample_id, turn_idx, task_idx):
    """Return one task's spec and all its attempts for lazy loading."""
    idx = find_sample_index(sample_id, get_sample_indices())
    if idx is None:
        return jsonify({'error': 'Sample not found'}), 404

    sample_data = load_sample_by_file(idx['file_path'])
    if sample_data is None:
        return jsonify({'error': 'Failed to load sample'}), 500

    turns = sample_data['turns']
    if not (0 <= turn_idx < len(turns)):
        return jsonify({'error': f'Turn {turn_idx} not found'}), 404
    tasks = turns[turn_idx].get('tasks', []) or []
    if not (0 <= task_idx < len(tasks)):
        return jsonify({'error': f'Task {task_idx} not found'}), 404

    task = tasks[task_idx]
    best_sig = _attempt_sig(task.get('best_attempt')) if task.get('best_attempt') else None
    grade_split = _grade_split_metrics(task)

    # Attempt (pass-k) filter: 'all'/'All' keeps every attempt, else a single index.
    attempt_filter = request.args.get('attempt', 'all')

    attempts = []
    judge_config = sample_data.get('judge_config', {}) or {}
    for i, attempt in enumerate(task.get('attempts', []) or []):
        if attempt_filter not in ('all', 'All') and str(i) != attempt_filter:
            continue
        attempts.append({
            'index': i,
            'termination_reason': attempt.get('termination_reason', ''),
            'llm_judge_decision': bool(_judge_decision(attempt)),
            'rubric_fcn_decision': _grade_decision(attempt),
            'grade_score': attempt.get('grade_score'),
            'grade_success': attempt.get('grade_success'),
            'grade_report': attempt.get('grade_report') or {},
            'trajectory': attempt.get('trajectory', []),
            'state_diff': attempt.get('state_diff', ''),
            'judge_sft': _judge_sft_preview(attempt, judge_config),
            'is_best': best_sig is not None and _attempt_sig(attempt) == best_sig,
        })

    resp = jsonify({
        'sample_id': sample_id,
        'turn_idx': turn_idx,
        'task_idx': task_idx,
        'query': task.get('query', ''),
        'goals': task.get('goals', ''),
        'answer': task.get('answer', ''),
        'rubric': _grade_code(task),
        'evolve_step': task.get('evolve_step', 0),
        'mode': task.get('mode', ''),
        'acc': _judge_acc(task),
        'rubric_acc': _grade_acc(task),
        'consistency': _consistency(task),
        **grade_split,
        'attempts': attempts,
    })
    # Conditional GET: reopening an unchanged task revalidates to a 304 instead
    # of re-shipping every attempt trajectory.
    try:
        resp.set_etag(f"{os.path.getmtime(idx['file_path'])}-{attempt_filter}")
    except OSError:
        return resp
    resp.cache_control.no_cache = True
    return resp.make_conditional(request)


@data_bp.route('/api/data-directories')
def api_data_directories():
    """List available data directories."""
    dirs = get_available_data_directories()
    return jsonify({'data_directories': dirs, 'total': len(dirs)})
