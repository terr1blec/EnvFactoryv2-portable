import json
import os
import time

from flask import Flask, render_template, request, jsonify

app = Flask(__name__)

LOG_FILE_EXTENSION = ".json"
_BASE_DIR = os.path.dirname(os.path.dirname(os.path.dirname(__file__)))

# Caches: a short-lived directory scan and an mtime-validated per-file parse cache.
_scan_cache = None            # {'_key': cache_key, 'files': [paths], 'ts': float}
_SCAN_CACHE_TTL_SECONDS = 10

_log_cache = {}               # file_path -> {'mtime', 'data', 'ts'}
_MAX_LOG_CACHE_SIZE = 500


# ---------- Log directory discovery ----------
def get_available_log_directories():
    """Return names of workspace directories starting with 'log', sorted."""
    try:
        return sorted(
            name for name in os.listdir(_BASE_DIR)
            if name.startswith('log') and os.path.isdir(os.path.join(_BASE_DIR, name))
        )
    except OSError as e:
        print(f"Error scanning for log directories: {e}")
        return []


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
    folders = [os.path.join(_BASE_DIR, name) for name in names]
    return [os.path.abspath(f) for f in folders if os.path.isdir(f)]


# ---------- Scanning & loading ----------
def scan_log_folders(force_refresh=False, selected_dirs=None):
    """Return JSON log file paths under the selected dirs, newest first (cached)."""
    global _scan_cache

    now = time.time()
    cache_key = 'all' if selected_dirs is None else tuple(sorted(selected_dirs))
    folders = _selected_log_folders(selected_dirs)

    if (not force_refresh and _scan_cache is not None
            and _scan_cache['_key'] == cache_key
            and now - _scan_cache['ts'] < _SCAN_CACHE_TTL_SECONDS):
        return _scan_cache['files']

    files = []
    for folder in folders:
        for root, _dirs, names in os.walk(folder):
            for name in names:
                if name.endswith(LOG_FILE_EXTENSION):
                    files.append(os.path.join(root, name))

    # Newest first: the zero-padded YYYYMMDD_HHMMSS filename prefix makes
    # reverse-alphabetical order the same as reverse-chronological.
    files.sort(key=os.path.basename, reverse=True)

    _scan_cache = {'_key': cache_key, 'files': files, 'ts': now}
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
    return {
        'model': usage.get('model', ''),
        'requests': usage.get('requests', 0) or 0,
        'prompt_tokens': usage.get('prompt_tokens', 0) or 0,
        # Prompt-cache split. Unknown (null) collapses to 0 for display/summing; the derived
        # hit rate uses hit/(hit+miss), so an all-unknown row reads "N/A" rather than "0%".
        'cache_hit_tokens': usage.get('cache_hit_tokens', 0) or 0,
        'cache_miss_tokens': usage.get('cache_miss_tokens', 0) or 0,
        'completion_tokens': usage.get('completion_tokens', 0) or 0,
        'reasoning_tokens': usage.get('reasoning_tokens', 0) or 0,
        'total_tokens': usage.get('total_tokens', 0) or 0,
    }


def parse_log_data(log_data, file_path=None):
    """Normalize raw log JSON into the structure the viewer renders.

    GenLogger structure: ``{sub_id: [{agent, system, input, messages, output, usage}, ...]}``
    where `messages` is an ordered trace of single-key dicts
    (reasoning_content / assistant / tool_call / tool_response). Older logs using
    user/assistant_think/assistant still render via the fallbacks below.
    """
    run_id = os.path.splitext(os.path.basename(file_path))[0] if file_path else 'run'
    sub_ids = {}
    agent_names = set()

    if isinstance(log_data, dict):
        for sub_id, entries in log_data.items():
            if not isinstance(entries, list):
                continue
            items = []
            for entry in entries:
                if not isinstance(entry, dict):
                    continue
                agent = entry.get('agent', 'Unknown')
                agent_names.add(agent)
                messages = entry.get('messages', [])
                items.append({
                    'agent': agent,
                    'system': entry.get('system', ''),
                    'input': entry.get('input', entry.get('user', '')),
                    'messages': messages,
                    'reasoning_content': entry.get('reasoning_content', entry.get('assistant_think', '')),
                    'output': entry.get('output', entry.get('assistant', '')),
                    'usage': _normalize_usage(entry.get('usage')),
                    'history_steps': entry.get('history', 0) or 0,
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


def sub_ids_for_agent(run_data, selected_agent):
    """Sub IDs holding at least one entry for the selected agent (all if 'All').

    Drives the cascade: the Sub ID dropdown only offers ids that actually
    contain the chosen agent, keeping the list short. Preserves sub_id order.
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
    return {field: sum(item['usage'].get(field, 0) for item in items) for field in _USAGE_FIELDS}


def _cache_hit_rate(usage):
    """Aggregate cache-hit rate as a display string, or 'N/A' when there is no cache data.

    Derived from the summed hit/miss (not the per-entry rate string) so it aggregates
    correctly; the denominator excludes tokens with unknown cache status.
    """
    denom = usage['cache_hit_tokens'] + usage['cache_miss_tokens']
    return f"{round(usage['cache_hit_tokens'] / denom * 100)}%" if denom else "N/A"


def build_run_outline(run_data, selected_sub_id, selected_agent):
    """Build a lightweight skeleton (no message bodies) for the selected run.

    Returns ``{sub_id: {agents, count}}`` for sub_ids that survive the
    sub_id/agent filters. Message bodies are fetched lazily from the sub API.
    """
    outline = {}
    for sub_id, items in run_data.get('sub_ids', {}).items():
        if selected_sub_id != 'All' and sub_id != selected_sub_id:
            continue
        matched = [item for item in items if _matches_agent(item, selected_agent)]
        if not matched:
            continue
        # Preserve first-seen agent order while de-duplicating.
        agents = list(dict.fromkeys(item['agent'] for item in matched))
        outline[sub_id] = {'agents': agents, 'count': len(matched)}
    return outline


def build_usage_summary(run_data, selected_sub_id, selected_agent):
    """Per-sub_id and overall token usage for the run, honoring the sub_id/agent filters.

    Mirrors ``build_run_outline``'s filtering: keep only the selected sub_id (or all),
    and within each sub_id sum only the entries matching the selected agent, dropping
    sub_ids with no matching entry. The Overall row is the sum over the surviving rows,
    i.e. the total of the filtered log. Returns ``(rows, total)`` where rows is ``{sub_id: usage}``.
    """
    rows = {}
    for sub_id, items in run_data.get('sub_ids', {}).items():
        if selected_sub_id != 'All' and sub_id != selected_sub_id:
            continue
        matched = [item for item in items if _matches_agent(item, selected_agent)]
        if not matched:
            continue
        rows[sub_id] = _sum_usage(matched)
    total = {field: sum(row[field] for row in rows.values()) for field in _USAGE_FIELDS}
    # Attach the derived cache-hit rate to each row and the overall total.
    for usage in rows.values():
        usage['cache_hit_rate'] = _cache_hit_rate(usage)
    total['cache_hit_rate'] = _cache_hit_rate(total)
    return rows, total


# ---------- Routes ----------
@app.route('/')
def index():
    """Main page: render filters and a lightweight outline for one selected run."""
    selected_run = request.args.get('run', 'All')
    selected_sub_id = request.args.get('sub_id', 'All')
    selected_agent = request.args.get('agent', 'All')
    selected_log_dirs = request.args.getlist('log_dirs')
    force_refresh = request.args.get('force_refresh', 'false').lower() == 'true'
    max_runs = request.args.get('max_runs', 100, type=int)

    dirs_for_filter = resolve_selected_dirs(selected_log_dirs)
    indices = get_run_indices(force_refresh=force_refresh, max_runs=max_runs, selected_dirs=dirs_for_filter)
    run_ids = [idx['id'] for idx in indices]

    # Show the requested run if valid, otherwise the most recent one.
    if selected_run not in run_ids:
        selected_run = run_ids[0] if run_ids else None

    sub_ids, agent_names, run_outline = [], [], {}
    usage_rows, usage_total = {}, {}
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
            run_outline = build_run_outline(run_data, selected_sub_id, selected_agent)
            usage_rows, usage_total = build_usage_summary(run_data, selected_sub_id, selected_agent)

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
                           usage_rows=usage_rows,
                           usage_total=usage_total)


# ---------- API endpoints ----------
@app.route('/api/runs')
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


@app.route('/api/run/<run_id>/sub/<sub_id>')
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
    return jsonify({'run_id': run_id, 'sub_id': sub_id, 'items': items})


@app.route('/api/log-directories')
def api_log_directories():
    """List available log directories."""
    dirs = get_available_log_directories()
    return jsonify({'log_directories': dirs, 'total': len(dirs)})


if __name__ == '__main__':
    app.run(debug=True, host='0.0.0.0', port=5002)
