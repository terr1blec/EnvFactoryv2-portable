import json
import os
import re
import sys
import time

_BASE_DIR = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if _BASE_DIR not in sys.path:
    sys.path.insert(0, _BASE_DIR)

from flask import Blueprint, render_template, request, jsonify  # noqa: E402

from src.utils.pricing import estimate_cost  # noqa: E402
from src.utils.telemetry import BUCKET as TELEMETRY_BUCKET  # noqa: E402

# Mounted at /logs by viewer.py, the single entry point for both viewers.
log_bp = Blueprint('logs', __name__)

LOG_FILE_EXTENSION = ".json"

# A run is identified by its filename minus extension, so filenames must be
# unique and timestamp-sortable; GenLogger always prefixes a zero-padded
# ``YYYYMMDD_HHMMSS`` stamp. Requiring it also skips foreign JSON under ``log/``
# such as ``experiments/**/trace.json``, which would otherwise all collapse onto
# the colliding ids "trace"/"result".
_RUN_FILENAME_RE = re.compile(r'\d{8}_\d{6}')
_LOG_ROOTS = (
    os.path.join(_BASE_DIR, "log"),
    os.path.join(_BASE_DIR, "log_v3"),
)

_scan_cache = {}              # cache_key -> {'files': [paths], 'ts': float}
_SCAN_CACHE_TTL_SECONDS = 10

_log_cache = {}               # file_path -> {'mtime', 'data', 'ts'}
_MAX_LOG_CACHE_SIZE = 500


# ---------- Log directory discovery ----------
def get_available_log_directories():
    """Return names of immediate sub-directories under all log roots, sorted.

    Logs are grouped per generator (``log*/QueryGen_*``, ``log*/EnvGen``, ...), so
    the filter offers those groups rather than the log roots. Same-named groups
    across roots are exposed as one filter option.
    """
    names = set()
    for log_root in _LOG_ROOTS:
        try:
            names.update(
                name for name in os.listdir(log_root)
                if os.path.isdir(os.path.join(log_root, name))
            )
        except OSError as e:
            print(f"Error scanning log root {log_root}: {e}")
    return sorted(names)


def resolve_selected_dirs(selected_log_dirs):
    """Map the `log_dirs` query param to a scanner argument.

    'All' present -> None (every dir); explicit names -> that list;
    nothing picked -> [] (show nothing).
    """
    if selected_log_dirs and 'All' in selected_log_dirs:
        return None
    if selected_log_dirs:
        return selected_log_dirs
    return []


def _selected_log_folders(selected_dirs):
    """Resolve selected dir names to existing absolute paths (None -> all dirs)."""
    names = get_available_log_directories() if selected_dirs is None else selected_dirs
    folders = [
        os.path.join(log_root, name)
        for log_root in _LOG_ROOTS
        for name in names
    ]
    return [os.path.abspath(f) for f in folders if os.path.isdir(f)]


# ---------- Scanning & loading ----------
def scan_log_folders(force_refresh=False, selected_dirs=None):
    """Return JSON log file paths under the selected dirs, newest first."""
    now = time.time()
    cache_key = 'all' if selected_dirs is None else tuple(sorted(selected_dirs))
    if force_refresh:
        _scan_cache.clear()
    entry = _scan_cache.get(cache_key)
    if entry is not None and now - entry['ts'] < _SCAN_CACHE_TTL_SECONDS:
        return entry['files']

    files = []
    for folder in _selected_log_folders(selected_dirs):
        for root, _dirs, names in os.walk(folder):
            for name in names:
                if name.endswith(LOG_FILE_EXTENSION) and _RUN_FILENAME_RE.match(name):
                    files.append(os.path.join(root, name))

    # The zero-padded timestamp prefix makes reverse-alphabetical the same as
    # reverse-chronological.
    files.sort(key=os.path.basename, reverse=True)

    _scan_cache[cache_key] = {'files': files, 'ts': now}
    return files


def get_run_indices(force_refresh=False, max_runs=None, selected_dirs=None):
    """Return run descriptors ``[{id, file_path, file_idx}]``, newest first."""
    files = scan_log_folders(force_refresh=force_refresh, selected_dirs=selected_dirs)
    if max_runs:
        files = files[:max_runs]
    return [
        {'id': os.path.splitext(os.path.basename(fp))[0], 'file_path': fp, 'file_idx': i}
        for i, fp in enumerate(files, 1)
    ]


def find_run_index(run_id, indices):
    """Return the index descriptor for ``run_id``, or None."""
    return next((idx for idx in indices if idx['id'] == run_id), None)


def _normalize_usage(usage):
    """Normalize an entry's token usage into a fixed shape with int defaults."""
    usage = usage or {}
    normalized = {
        'model': usage.get('model', ''),
        'requests': usage.get('requests', 0) or 0,
        'prompt_tokens': usage.get('prompt_tokens', 0) or 0,
        # Unknown (null) collapses to 0 for display; the derived hit rate uses
        # hit/(hit+miss), so an all-unknown row reads "N/A" rather than "0%".
        'cache_hit_tokens': usage.get('cache_hit_tokens', 0) or 0,
        'cache_miss_tokens': usage.get('cache_miss_tokens', 0) or 0,
        'completion_tokens': usage.get('completion_tokens', 0) or 0,
        'reasoning_tokens': usage.get('reasoning_tokens', 0) or 0,
        'total_tokens': usage.get('total_tokens', 0) or 0,
    }
    # Logs written before the cost field existed carry model + tokens, so recompute
    # instead of showing N/A; a genuinely unknown model stays None either way.
    normalized['cost'] = usage['cost'] if 'cost' in usage else estimate_cost(
        normalized['model'], normalized['prompt_tokens'],
        usage.get('cache_hit_tokens'), normalized['completion_tokens'],
    )
    # Telemetry-priced logs record the configured price currency; logs from before
    # that field were priced by the built-in USD table. A cost whose currency is
    # unknown cannot be displayed or summed, so it counts as unpriced.
    currency = usage['currency'] if 'currency' in usage else 'USD'
    if normalized['cost'] is None or not isinstance(currency, str) or not currency.strip():
        normalized['cost'], currency = None, None
    normalized['currency'] = currency.strip() if currency else None
    return normalized


def parse_log_data(log_data, file_path=None):
    """Normalize raw log JSON into the structure the viewer renders.

    GenLogger structure: ``{sub_id: [{agent, system, input, messages, output, usage}, ...]}``
    where `messages` is an ordered trace of single-key dicts
    (user / reasoning_content / assistant / tool_call / tool_response). Older logs
    using user/assistant_think/assistant still render via the fallbacks below.
    """
    run_id = os.path.splitext(os.path.basename(file_path))[0] if file_path else 'run'
    sub_ids = {}
    agent_names = set()

    if isinstance(log_data, dict):
        for sub_id, entries in log_data.items():
            if not isinstance(entries, list) or sub_id == TELEMETRY_BUCKET:
                continue
            items = []
            for entry in entries:
                if not isinstance(entry, dict):
                    continue
                agent = entry.get('agent', 'Unknown')
                agent_names.add(agent)
                messages = entry.get('messages', [])
                history = entry.get('history')
                # Older logs stored `history` as a bare int or omitted it, with no
                # real tally, so surface None (-> "N/A") rather than a misleading 0.
                has_history = isinstance(history, dict)
                items.append({
                    'agent': agent,
                    'system': entry.get('system', ''),
                    'input': entry.get('input', entry.get('user', '')),
                    'messages': messages,
                    'reasoning_content': entry.get('reasoning_content', entry.get('assistant_think', '')),
                    'output': entry.get('output', entry.get('assistant', '')),
                    'usage': _normalize_usage(entry.get('usage')),
                    'history_steps': history.get('steps', 0) if has_history else None,
                    'history_turns': history.get('turns', 0) if has_history else None,
                    'output_steps': len(messages),
                })
            if items:
                sub_ids[sub_id] = items

    return {
        'run_id': run_id,
        'sub_ids': sub_ids,
        'agent_names': sorted(agent_names),
        'sub_id_keys': list(sub_ids.keys()),
    }


def _evict_cache_if_needed():
    """Drop the oldest cache entries once the cache grows past its limit."""
    global _log_cache
    if len(_log_cache) > _MAX_LOG_CACHE_SIZE:
        keep = int(_MAX_LOG_CACHE_SIZE * 0.8)
        newest = sorted(_log_cache.items(), key=lambda kv: kv[1]['ts'])[-keep:]
        _log_cache = dict(newest)


def load_log_by_file(file_path, use_cache=True):
    """Load and parse one log file, using an mtime-validated cache."""
    if not os.path.isfile(file_path):
        return None
    try:
        mtime = os.path.getmtime(file_path)
    except OSError:
        return None

    if use_cache:
        cached = _log_cache.get(file_path)
        if cached and cached['mtime'] == mtime:
            return cached['data']

    try:
        with open(file_path, 'r', encoding='utf-8') as f:
            parsed = parse_log_data(json.load(f), file_path)
    except (OSError, json.JSONDecodeError) as e:
        print(f"Error reading file {file_path}: {e}")
        return None

    if use_cache:
        _log_cache[file_path] = {'mtime': mtime, 'data': parsed, 'ts': time.time()}
        _evict_cache_if_needed()
    return parsed


def _matches_agent(entry, selected_agent):
    return selected_agent == 'All' or entry['agent'] == selected_agent


def _matches_subq(sub_id, subq):
    """Segment-aware sub_id filter used by cross-links from the data viewer.

    Sub_ids follow ``{Agent}:{turn}:{candidate_index}[:{attempt}]``; ``subq`` like
    ':0:1' matches sub_ids whose segments right after the agent name are
    ('0', '1') — e.g. ProposeAgent:0:1:3 and BackwardJudgeAgent:0:1, but NOT
    ProposeAgent:0:10:3 (plain substring) or ProposeAgent:0:0:1 (unanchored).
    """
    if not subq:
        return True
    want = [seg for seg in subq.split(':') if seg != '']
    if not want:
        return True
    return sub_id.split(':')[1:1 + len(want)] == want


def find_sample_counterpart(run_id):
    """Data-viewer sample id matching this run, or None.

    QueryGen writes both under the same timestamped basename, so an exact id match
    identifies the counterpart. Imported lazily to avoid a circular import.
    """
    import data_viewer
    try:
        indices = data_viewer.get_sample_indices()
    except OSError:
        return None
    return next((idx['id'] for idx in indices if idx['id'] == run_id), None)


def sub_ids_for_agent(run_data, selected_agent):
    """Sub IDs holding at least one entry for the selected agent (all if 'All').

    Preserves sub_id order.
    """
    return [
        sub_id
        for sub_id, items in run_data.get('sub_ids', {}).items()
        if selected_agent == 'All' or any(_matches_agent(item, selected_agent) for item in items)
    ]


_USAGE_FIELDS = (
    'requests', 'prompt_tokens', 'cache_hit_tokens', 'cache_miss_tokens',
    'completion_tokens', 'reasoning_tokens', 'total_tokens',
)


def _sum_usage(items):
    """Sum the token usage fields across a list of entries."""
    usage = {field: sum(item['usage'].get(field, 0) for item in items) for field in _USAGE_FIELDS}
    usage['costs'] = {}
    usage['cost_unpriced'] = 0
    for item in items:
        cost, currency = item['usage'].get('cost'), item['usage'].get('currency')
        if cost is None or not currency:
            usage['cost_unpriced'] += 1
        else:
            usage['costs'][currency] = usage['costs'].get(currency, 0) + cost
    return usage


def _merge_costs(usages):
    """Per-currency cost totals across already-summed usages; currencies never add together."""
    merged = {}
    for usage in usages:
        for currency, amount in usage['costs'].items():
            merged[currency] = merged.get(currency, 0) + amount
    return merged


def _cache_hit_rate(usage):
    """Aggregate cache-hit rate as a display string, or 'N/A' without cache data.

    Derived from the summed hit/miss so it aggregates correctly; the denominator
    excludes tokens with unknown cache status.
    """
    denom = usage['cache_hit_tokens'] + usage['cache_miss_tokens']
    return f"{round(usage['cache_hit_tokens'] / denom * 100)}%" if denom else "N/A"


def build_run_outline(run_data, selected_sub_id, selected_agent, subq=''):
    """Build a lightweight skeleton (no message bodies) for the selected run.

    Returns ``{sub_id: {agents, count}}`` for sub_ids that survive the
    sub_id/agent/subq filters. Message bodies are fetched lazily from the sub API.
    """
    outline = {}
    for sub_id, items in run_data.get('sub_ids', {}).items():
        if selected_sub_id != 'All' and sub_id != selected_sub_id:
            continue
        if not _matches_subq(sub_id, subq):
            continue
        matched = [item for item in items if _matches_agent(item, selected_agent)]
        if not matched:
            continue
        # Preserve first-seen agent order while de-duplicating.
        agents = list(dict.fromkeys(item['agent'] for item in matched))
        outline[sub_id] = {'agents': agents, 'count': len(matched)}
    return outline


def _with_hit_rate(usage):
    usage['cache_hit_rate'] = _cache_hit_rate(usage)
    # A total is a single amount only within one currency; mixed currencies have none.
    costs = usage['costs']
    usage['currency'], usage['cost'] = next(iter(costs.items())) if len(costs) == 1 else (None, None)
    # An unpriced entry (unknown model) contributes nothing, so mark the total as a floor
    unpriced = usage.get('cost_unpriced', 0)
    if not costs:
        usage['cost_str'] = "N/A"
        return usage
    if len(costs) > 1:
        amount = f"N/A (mixed {'/'.join(sorted(costs))})"
    elif usage['currency'] == 'USD':
        amount = f"${usage['cost']:.4f}"
    else:
        amount = f"{usage['cost']:.4f} {usage['currency']}"
    usage['cost_str'] = amount + (f" (+{unpriced} unpriced)" if unpriced else "")
    return usage

def build_usage_summary(run_data, selected_sub_id, selected_agent, subq=''):
    """Agent-grouped token usage for the run, honoring the sub_id/agent/subq filters.

    Returns ``(groups, overall)`` where groups is
    ``{agent: {'total': usage, 'subs': {sub_id: usage}}}`` and overall is their sum.
    """
    # agent -> sub_id -> [entries]
    buckets = {}
    for sub_id, items in run_data.get('sub_ids', {}).items():
        if selected_sub_id != 'All' and sub_id != selected_sub_id:
            continue
        if not _matches_subq(sub_id, subq):
            continue
        for item in items:
            if _matches_agent(item, selected_agent):
                buckets.setdefault(item['agent'], {}).setdefault(sub_id, []).append(item)

    groups = {}
    for agent, subs in buckets.items():
        groups[agent] = {
            'total': _with_hit_rate(_sum_usage([item for items in subs.values() for item in items])),
            'subs': {sub_id: _with_hit_rate(_sum_usage(items)) for sub_id, items in subs.items()},
        }
    overall = {field: sum(g['total'][field] for g in groups.values()) for field in _USAGE_FIELDS}
    overall['costs'] = _merge_costs(g['total'] for g in groups.values())
    overall['cost_unpriced'] = sum(g['total']['cost_unpriced'] for g in groups.values())
    return groups, _with_hit_rate(overall)


# ---------- Routes ----------
@log_bp.route('/')
def index():
    """Main page: render filters and a lightweight outline for one selected run."""
    selected_run = request.args.get('run', 'All')
    selected_sub_id = request.args.get('sub_id', 'All')
    selected_agent = request.args.get('agent', 'All')
    selected_log_dirs = request.args.getlist('log_dirs')
    subq = request.args.get('subq', '').strip()
    force_refresh = request.args.get('force_refresh', 'false').lower() == 'true'
    max_runs = request.args.get('max_runs', 100, type=int)

    dirs_for_filter = resolve_selected_dirs(selected_log_dirs)
    # Deep links pass only ?run= with no directory selection, which would resolve
    # to "show nothing" — for an explicit run, search every log directory.
    if selected_run != 'All' and not selected_log_dirs:
        dirs_for_filter = None
    indices = get_run_indices(force_refresh=force_refresh, max_runs=max_runs, selected_dirs=dirs_for_filter)
    run_ids = [idx['id'] for idx in indices]

    # Show the requested run if valid, otherwise the most recent one.
    if selected_run not in run_ids:
        selected_run = run_ids[0] if run_ids else None

    sub_ids, agent_names, run_outline = [], [], {}
    usage_groups, usage_total = {}, {}
    sample_counterpart = None
    if selected_run is not None:
        idx = find_run_index(selected_run, indices)
        run_data = load_log_by_file(idx['file_path']) if idx else None
        if run_data:
            agent_names = run_data['agent_names']
            # Agent gates the Sub ID options: reset a stale agent, then narrow the
            # sub_id list to that agent and reset a sub_id it no longer contains.
            if selected_agent != 'All' and selected_agent not in agent_names:
                selected_agent = 'All'
            sub_ids = sub_ids_for_agent(run_data, selected_agent)
            if selected_sub_id != 'All' and selected_sub_id not in sub_ids:
                selected_sub_id = 'All'
            run_outline = build_run_outline(run_data, selected_sub_id, selected_agent, subq)
            usage_groups, usage_total = build_usage_summary(run_data, selected_sub_id, selected_agent, subq)
            sample_counterpart = find_sample_counterpart(selected_run)

    return render_template('log_viewer.html',
                           runs=run_ids,
                           sub_ids=sub_ids,
                           agent_names=agent_names,
                           selected_run=selected_run,
                           selected_sub_id=selected_sub_id,
                           selected_agent=selected_agent,
                           selected_log_dirs=selected_log_dirs,
                           available_log_dirs=get_available_log_directories(),
                           run_outline=run_outline,
                           usage_groups=usage_groups,
                           usage_total=usage_total,
                           subq=subq,
                           sample_counterpart=sample_counterpart)


# ---------- API endpoints ----------
@log_bp.route('/api/runs')
def api_runs():
    """Paginated list of available runs."""
    page = request.args.get('page', 1, type=int)
    per_page = request.args.get('per_page', 20, type=int)
    dirs_for_filter = resolve_selected_dirs(request.args.getlist('log_dirs'))

    indices = get_run_indices(selected_dirs=dirs_for_filter)
    total = len(indices)
    start = (page - 1) * per_page

    return jsonify({
        'runs': indices[start:start + per_page],
        'pagination': {
            'page': page,
            'per_page': per_page,
            'total': total,
            'total_pages': (total + per_page - 1) // per_page,
        },
    })


@log_bp.route('/api/run/<run_id>/sub/<sub_id>')
def api_run_sub(run_id, sub_id):
    """Return one sub_id's entries (optionally filtered by agent) for lazy loading."""
    idx = find_run_index(run_id, get_run_indices())
    if idx is None:
        return jsonify({'error': 'Run not found'}), 404

    run_data = load_log_by_file(idx['file_path'])
    if run_data is None:
        return jsonify({'error': 'Failed to load run'}), 500
    if sub_id not in run_data['sub_ids']:
        return jsonify({'error': f'Sub ID {sub_id} not found'}), 404

    selected_agent = request.args.get('agent', 'All')
    items = [item for item in run_data['sub_ids'][sub_id] if _matches_agent(item, selected_agent)]
    resp = jsonify({'run_id': run_id, 'sub_id': sub_id, 'items': items})
    # Reopening an unchanged sub revalidates to a 304 instead of re-shipping it.
    try:
        resp.set_etag(f"{os.path.getmtime(idx['file_path'])}-{selected_agent}")
    except OSError:
        return resp
    resp.cache_control.no_cache = True
    return resp.make_conditional(request)


@log_bp.route('/api/log-directories')
def api_log_directories():
    """List available log directories."""
    dirs = get_available_log_directories()
    return jsonify({'log_directories': dirs, 'total': len(dirs)})
