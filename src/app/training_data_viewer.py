"""Training-data viewer app: swift SFT rows at /sft, verl RL rows at /rl.

Where viewer.py shows what QueryGen *produced* (logs at /logs, samples at /data),
this app shows what ``src/data/process_data.py`` *made of it* — one row per
training example, rendered as the message stream the trainer actually sees, along
two axes: *position* (replayed history vs. the current turn, which the history
switch hides and shows) and *supervision* (frozen vs. trainable, per message).

The two formats are two blueprints behind a tab toggle, the same way viewer.py
toggles Logs and Data:

* ``/sft`` — MS-Swift agent format (``messages`` + ``tools``), read from ``data/sft``.
* ``/rl``  — verl rollout rows, read from ``data/rl``. Registered and browsable,
  but rows are not parsed yet; the page renders a placeholder.

Both share one implementation, parameterized by format, because the two differ
only in their folder and their row parser. Dataset files are large (hundreds of
MB) and their rows are independent, so the render path never reads one whole: a
byte-offset index gives the row count and random access, a page parses only the
rows it shows, and a row's full message stream is fetched lazily by the API.
The one whole-file pass is the statistics rollup, which is likewise kept off the
render path — the page fetches it from ``stats_api`` and it is cached by mtime.

Run with the toolagent conda env:
    python src/app/training_data_viewer.py      # http://localhost:5003
"""
import gzip
import json
import os
import re
import time
from collections import Counter

from flask import Blueprint, Flask, jsonify, redirect, render_template, request

_BASE_DIR = os.path.dirname(os.path.dirname(os.path.dirname(__file__)))
_DATA_ROOT = os.path.join(_BASE_DIR, "data")

DATASET_FILE_EXTENSION = ".jsonl"

# Each format owns a URL prefix, a folder under ``data/`` and a row parser.
# Turning RL on is a matter of filling in ``summarize_rl_row`` /
# ``normalize_rl_row`` below and flipping ``enabled`` — the routes, filters,
# pagination and lazy loading are already shared.
FORMATS = {
    'sft': {
        'key': 'sft',
        'label': 'SFT',
        'title': 'Swift SFT',
        'icon': 'fa-graduation-cap',
        'folder': 'sft',
        'enabled': True,
        'note': 'MS-Swift agent format: a system prompt, the replayed history, and the current turn.',
    },
    'rl': {
        'key': 'rl',
        'label': 'RL',
        'title': 'verl RL',
        'icon': 'fa-dice',
        'folder': 'rl',
        'enabled': False,
        'note': 'verl rollout rows (prompt / reward_model / extra_info). Not parsed yet.',
    },
}
DEFAULT_FORMAT = 'sft'

PER_PAGE_OPTIONS = [5, 10, 25, 50]
DEFAULT_PER_PAGE = 10

# Caches: a short-lived directory scan per format, and an mtime-validated
# byte-offset index per file. The offset index is the expensive one to build
# (a full byte scan), but it is only a few thousand ints once built.
_scan_cache = {}              # format key -> {'files': [rel paths], 'ts': float}
_SCAN_CACHE_TTL_SECONDS = 10

_offset_cache = {}            # file_path -> {'mtime', 'starts', 'ts'}
_MAX_OFFSET_CACHE_SIZE = 16

_stats_cache = {}             # file_path -> {'mtime', 'stats'}
_MAX_STATS_CACHE_SIZE = 8

_THINK_RE = re.compile(r'^\s*<think>\s*(.*?)\s*</think>\s*$', re.DOTALL)


# ---------- Dataset discovery ----------
def _format_root(format_key):
    """Absolute path of a format's dataset folder (it need not exist)."""
    return os.path.join(_DATA_ROOT, FORMATS[format_key]['folder'])


def get_dataset_files(format_key, force_refresh=False):
    """Return a format's dataset paths, relative to its folder, sorted.

    Cached per format so switching tabs back and forth doesn't rescan.
    ``force_refresh`` drops every cached scan.
    """
    now = time.time()
    if force_refresh:
        _scan_cache.clear()
    entry = _scan_cache.get(format_key)
    if entry is not None and now - entry['ts'] < _SCAN_CACHE_TTL_SECONDS:
        return entry['files']

    root = _format_root(format_key)
    files = []
    for dirpath, _dirs, names in os.walk(root):
        for name in names:
            if name.endswith(DATASET_FILE_EXTENSION):
                files.append(os.path.relpath(os.path.join(dirpath, name), root))
    files.sort()

    _scan_cache[format_key] = {'files': files, 'ts': now}
    return files


def resolve_dataset_path(format_key, dataset):
    """Absolute path of ``dataset`` within a format's folder, or None.

    ``dataset`` arrives from a query parameter, so the resolved path is confined
    to the format's own folder — a traversing name resolves outside it and is
    rejected rather than read.
    """
    if not dataset:
        return None
    root = os.path.realpath(_format_root(format_key))
    path = os.path.realpath(os.path.join(root, dataset))
    if path != root and not path.startswith(root + os.sep):
        return None
    return path if os.path.isfile(path) else None


# ---------- Byte-offset index & row access ----------
def _scan_line_starts(file_path):
    """Byte offset of the first character of every line in a JSONL file."""
    starts, pos = [0], 0
    with open(file_path, 'rb') as f:
        while True:
            chunk = f.read(1 << 20)
            if not chunk:
                break
            cursor = 0
            while True:
                found = chunk.find(b'\n', cursor)
                if found == -1:
                    break
                starts.append(pos + found + 1)
                cursor = found + 1
            pos += len(chunk)
    # A trailing newline leaves a phantom start one past the end of the file.
    while starts and starts[-1] >= pos:
        starts.pop()
    return starts


def load_line_index(file_path):
    """Line-offset index for a dataset file, using an mtime-validated cache."""
    try:
        mtime = os.path.getmtime(file_path)
    except OSError:
        return None

    cached = _offset_cache.get(file_path)
    if cached and cached['mtime'] == mtime:
        cached['ts'] = time.time()
        return cached['starts']

    try:
        starts = _scan_line_starts(file_path)
    except OSError as e:
        print(f"Error indexing dataset {file_path}: {e}")
        return None

    _offset_cache[file_path] = {'mtime': mtime, 'starts': starts, 'ts': time.time()}
    if len(_offset_cache) > _MAX_OFFSET_CACHE_SIZE:
        keep = int(_MAX_OFFSET_CACHE_SIZE * 0.8)
        newest = dict(sorted(_offset_cache.items(), key=lambda kv: kv[1]['ts'])[-keep:])
        _offset_cache.clear()
        _offset_cache.update(newest)
    return starts


def read_rows(file_path, indices):
    """Read and parse the given row indices, as ``{index: row_or_None}``.

    One file handle serves the whole page; a row that fails to parse maps to
    None so the caller can surface it instead of dropping the page.
    """
    starts = load_line_index(file_path)
    if starts is None:
        return {}

    rows = {}
    try:
        with open(file_path, 'rb') as f:
            for index in indices:
                if not 0 <= index < len(starts):
                    continue
                f.seek(starts[index])
                line = f.readline().decode('utf-8', 'replace').strip()
                if not line:
                    rows[index] = None
                    continue
                try:
                    rows[index] = json.loads(line)
                except json.JSONDecodeError as e:
                    print(f"Bad JSON at row {index} of {file_path}: {e}")
                    rows[index] = None
    except OSError as e:
        print(f"Error reading dataset {file_path}: {e}")
    return rows


# ---------- Shared helpers ----------
def _as_list(value):
    """Coerce a ``tools`` field to a list; swift accepts a JSON string or a list."""
    if isinstance(value, str):
        try:
            parsed = json.loads(value)
        except json.JSONDecodeError:
            return []
        return parsed if isinstance(parsed, list) else [parsed]
    return list(value or [])


def _pretty_json(text):
    """Re-indent a JSON string for display, or return it untouched if it isn't JSON."""
    try:
        return json.dumps(json.loads(text), ensure_ascii=False, indent=2)
    except (TypeError, ValueError):
        return text


def _is_json(text):
    """Whether a string parses as JSON — swift requires this of tool payloads."""
    try:
        json.loads(text)
    except (TypeError, ValueError):
        return False
    return True


def _text_of(message):
    """A message's content as a string, whatever shape it arrived in."""
    content = message.get('content')
    if isinstance(content, str):
        return content
    if content is None:
        return ''
    return json.dumps(content, ensure_ascii=False)


def _truncate(text, limit=400):
    """Shorten a preview string on a word boundary where possible."""
    text = ' '.join((text or '').split())
    return text if len(text) <= limit else text[:limit].rsplit(' ', 1)[0] + ' …'


def _human_size(n_bytes):
    """Byte count as a short human-readable string."""
    size = float(n_bytes)
    for unit in ('B', 'KB', 'MB', 'GB'):
        if size < 1024 or unit == 'GB':
            return f'{size:.0f} {unit}' if unit == 'B' else f'{size:.1f} {unit}'
        size /= 1024


# ---------- SFT (MS-Swift agent format) ----------
def _tool_call_blocks(messages):
    """Yield ``(n_calls, n_responses)`` for each tool-call round in a row.

    Swift renders parallel calls as a run of ``tool_call`` messages followed by
    the matching run of ``tool_response`` messages, so the two runs must be the
    same length for the trajectory to be well formed.
    """
    i, n = 0, len(messages)
    while i < n:
        if messages[i].get('role') != 'tool_call':
            i += 1
            continue
        call_end = i
        while call_end < n and messages[call_end].get('role') == 'tool_call':
            call_end += 1
        resp_end = call_end
        while resp_end < n and messages[resp_end].get('role') == 'tool_response':
            resp_end += 1
        yield call_end - i, resp_end - call_end
        i = resp_end


def _history_end(messages):
    """Index one past the history — the turns replayed ahead of the current one.

    A row carries two independent axes, and they must not be confused. *Position*
    is history vs. current turn, which is what this boundary marks. *Supervision*
    is frozen (``loss: false``) vs. trainable. All history is frozen, but not all
    frozen messages are history: a masked tool call sits in the current turn at
    ``loss: false``, and belongs on screen with the turn it was made in.

    So the boundary is a span, not the set of ``loss: false`` messages. It ends
    at the user query that opens the current turn — the last user message before
    the first trainable one — rather than at that trainable message, which would
    swallow the query. Taking a span also keeps a replayed turn's tool responses,
    which carry no loss flag at all, with the assistant turns they answer.
    """
    first_trainable = next((i for i, m in enumerate(messages) if m.get('loss') is True), None)
    if first_trainable is None:
        return 0
    return next(
        (i for i in range(first_trainable - 1, -1, -1) if messages[i].get('role') == 'user'),
        first_trainable,
    )


def _is_history(index, message, history_end):
    """Whether a message is replayed history (the system prompt never is)."""
    return message.get('role') != 'system' and index < history_end


def _count_steps(messages):
    """``(steps, tool_calling_steps)`` for one turn's messages.

    An agent step renders as a run of consecutive assistant/tool_call messages —
    its ``<think>`` block, its prose, then its parallel tool calls — closed by
    the tool_response run that answers it. Counting those runs reproduces the
    converter's own ``_count_steps`` exactly, verified against every row of the
    corpus, which is what makes a per-step statistic recoverable from the SFT
    file alone.
    """
    steps = call_steps = 0
    in_step = counted_call = False
    for message in messages:
        role = message.get('role')
        if role in ('assistant', 'tool_call'):
            if not in_step:
                steps += 1
                in_step, counted_call = True, False
            if role == 'tool_call' and not counted_call:
                call_steps += 1
                counted_call = True
        else:
            in_step = False
    return steps, call_steps


def validate_sft_row(raw, messages):
    """Structural problems that would make a row bad training data.

    These mirror the invariants ``convert_to_swift_format`` is meant to hold, so
    a regression in the converter shows up here as a warning pill instead of a
    silently malformed example.
    """
    warnings = []
    if not isinstance(raw.get('tools'), str):
        warnings.append('tools is not a JSON string — swift expects a serialized list')
    if not _as_list(raw.get('tools')):
        warnings.append('no tool schemas attached')
    if not messages:
        return warnings + ['row has no messages']

    if messages[0].get('role') != 'system':
        warnings.append('does not open with a system message')
    last_role = messages[-1].get('role')
    if last_role != 'assistant':
        warnings.append(f'ends on a {last_role} message rather than an assistant reply')
    if not any(m.get('loss') for m in messages):
        warnings.append('no trainable message (every loss is false)')
    if any(not _text_of(m).strip() for m in messages):
        warnings.append('contains a blank-content message')

    if any(calls != responses for calls, responses in _tool_call_blocks(messages)):
        warnings.append('a tool_call run is not matched by an equal-length tool_response run')
    if any(m.get('role') in ('tool_call', 'tool_response') and not _is_json(_text_of(m))
           for m in messages):
        warnings.append('a tool_call/tool_response payload is not a JSON string')
    return warnings


def summarize_sft_row(raw, index):
    """Compact header for one SFT row — everything the outline needs, no bodies.

    Every count except ``n_history`` is scoped to the **current turn**: the
    replayed history is context the trainer never learns from, so folding it into
    "tool calls per row" would inflate the figure with another turn's work. The
    history contributes exactly one number, its own size.
    """
    messages = raw.get('messages') or []
    history_end = _history_end(messages)
    current = messages[history_end:]

    counts = Counter(m.get('role', '') for m in current)
    steps, tool_call_steps = _count_steps(current)
    # Frozen inside the current turn means masked: the converter drops a whole
    # parallel group when one of its calls was malformed. Today every such
    # message is a tool_call, but keying off the loss flag rather than the role
    # keeps the count honest if anything else is ever masked.
    frozen = sum(1 for m in current if m.get('loss') is False)
    history = sum(1 for i, m in enumerate(messages) if _is_history(i, m, history_end))
    # The turn opens on its own query; anything else is a mid-trajectory note.
    query = current[0] if current and current[0].get('role') == 'user' else None

    return {
        'index': index,
        'n_messages': len(current),
        'n_steps': steps,
        'n_tool_call_steps': tool_call_steps,
        'n_tool_calls': counts.get('tool_call', 0),
        'n_tool_responses': counts.get('tool_response', 0),
        'n_trainable': sum(1 for m in current if m.get('loss')),
        'n_frozen': frozen,
        'n_tools': len(_as_list(raw.get('tools'))),
        'n_history': history,
        'has_history': history > 0,
        'query': _truncate(_text_of(query) if query else ''),
        'warnings': validate_sft_row(raw, messages),
    }


def normalize_sft_row(raw, index):
    """Full render payload for one SFT row: message blocks plus tool schemas.

    Reasoning is split out of the assistant stream: the converter emits it as its
    own ``<think>``-wrapped assistant message, and the viewer tints it separately.
    Each message also carries whether it is replayed history, which is what the
    viewer's hide-history switch acts on.
    """
    raw_messages = raw.get('messages') or []
    history_end = _history_end(raw_messages)

    messages = []
    for i, message in enumerate(raw_messages):
        role = message.get('role', '')
        text = _text_of(message)
        entry = {
            'index': i,
            'role': role,
            'kind': role,
            'label': None,
            'content': text,
            'loss': message.get('loss'),
            'history': _is_history(i, message, history_end),
        }
        if role == 'assistant':
            think = _THINK_RE.match(text)
            if think:
                entry['kind'] = 'reasoning'
                entry['content'] = think.group(1)
        elif role in ('tool_call', 'tool_response'):
            entry['content'] = _pretty_json(text)
            entry['valid_json'] = _is_json(text)
            if role == 'tool_call':
                try:
                    entry['label'] = (json.loads(text) or {}).get('name')
                except (TypeError, ValueError, AttributeError):
                    entry['label'] = None
        messages.append(entry)

    return {
        'index': index,
        'messages': messages,
        'tools': _as_list(raw.get('tools')),
        'tools_serialized': isinstance(raw.get('tools'), str),
        'summary': summarize_sft_row(raw, index),
    }


# ---------- RL (verl) — placeholder ----------
def summarize_rl_row(raw, index):
    """Compact header for one verl RL row. Not implemented yet."""
    raise NotImplementedError('verl RL rows are not parsed yet')


def normalize_rl_row(raw, index):
    """Full render payload for one verl RL row. Not implemented yet."""
    raise NotImplementedError('verl RL rows are not parsed yet')


_ROW_PARSERS = {
    'sft': {'summarize': summarize_sft_row, 'normalize': normalize_sft_row},
    'rl': {'summarize': summarize_rl_row, 'normalize': normalize_rl_row},
}


# ---------- Statistics ----------
_STATS_TOTAL_KEYS = (
    'n_steps', 'n_tool_call_steps', 'n_tool_calls', 'n_trainable', 'n_frozen',
)


def aggregate_row_stats(summaries):
    """Roll up row summaries into one scope's statistics.

    Consumes the summaries lazily, so the same function serves a page (a list
    already in hand) and a whole dataset (a stream of thousands of rows that is
    never materialized). Averages are per row — and since a row is exactly one
    turn's trainable attempt, per row is per turn.
    """
    totals = dict.fromkeys(_STATS_TOTAL_KEYS, 0)
    n_rows = n_warnings = 0

    for summary in summaries:
        n_rows += 1
        for key in _STATS_TOTAL_KEYS:
            totals[key] += summary.get(key, 0)
        n_warnings += 1 if summary.get('warnings') else 0

    if not n_rows:
        return {}
    per_row = lambda key: totals[key] / n_rows
    return {
        'n_rows': n_rows,
        **totals,
        'avg_steps': per_row('n_steps'),
        'avg_tool_calls': per_row('n_tool_calls'),
        'avg_trainable': per_row('n_trainable'),
        'avg_frozen': per_row('n_frozen'),
        # Parallelism: calls issued per step that called anything at all.
        'avg_calls_per_step': (
            totals['n_tool_calls'] / totals['n_tool_call_steps']
            if totals['n_tool_call_steps'] else 0.0
        ),
        'n_with_warnings': n_warnings,
    }


def compute_dataset_stats(format_key, file_path):
    """Whole-file statistics for one dataset, cached against its mtime.

    This is the only pass that touches every row, so it is kept off the render
    path: the page ships without it and fetches it from ``stats_api``. Rows are
    streamed and summarized one at a time; a row that will not parse is counted
    rather than aborting the rollup.
    """
    try:
        mtime = os.path.getmtime(file_path)
    except OSError:
        return None

    cached = _stats_cache.get(file_path)
    if cached and cached['mtime'] == mtime:
        return cached['stats']

    summarize = _ROW_PARSERS[format_key]['summarize']
    unreadable = 0

    def summaries():
        nonlocal unreadable
        with open(file_path, 'rb') as f:
            for index, line in enumerate(f):
                if not line.strip():
                    continue
                try:
                    yield summarize(json.loads(line), index)
                except (json.JSONDecodeError, KeyError, TypeError, ValueError,
                        NotImplementedError, UnicodeDecodeError):
                    unreadable += 1

    started = time.time()
    try:
        stats = aggregate_row_stats(summaries())
    except OSError as e:
        print(f"Error rolling up dataset {file_path}: {e}")
        return None
    stats['n_unreadable'] = unreadable
    stats['elapsed'] = round(time.time() - started, 2)

    _stats_cache[file_path] = {'mtime': mtime, 'stats': stats}
    while len(_stats_cache) > _MAX_STATS_CACHE_SIZE:
        _stats_cache.pop(next(iter(_stats_cache)))
    return stats


# ---------- Page assembly ----------


def build_dataset_meta(path, dataset, total_rows):
    """Header facts for the selected dataset file."""
    try:
        size = os.path.getsize(path)
        mtime = os.path.getmtime(path)
    except OSError:
        size, mtime = 0, 0
    return {
        'name': dataset,
        'size': _human_size(size),
        'total_rows': total_rows,
        'modified': time.strftime('%Y-%m-%d %H:%M', time.localtime(mtime)) if mtime else '',
    }


# ---------- Views, shared by both format blueprints ----------
def render_index(format_key):
    """One page of training rows, as headers only.

    Each row's message stream is fetched on demand by ``row_api`` when it is
    expanded, so the initial render stays small no matter how heavy the rows are.
    """
    fmt = FORMATS[format_key]
    selected_dataset = request.args.get('dataset', '')
    page = request.args.get('page', 1, type=int)
    per_page = request.args.get('per_page', DEFAULT_PER_PAGE, type=int)
    if per_page not in PER_PAGE_OPTIONS:
        per_page = DEFAULT_PER_PAGE
    focus_row = request.args.get('row', type=int)
    force_refresh = request.args.get('force_refresh', 'false').lower() == 'true'

    datasets = get_dataset_files(format_key, force_refresh=force_refresh)
    if selected_dataset not in datasets:
        selected_dataset = datasets[0] if datasets else None

    rows, page_stats, dataset_meta = [], {}, None
    total_rows, total_pages, load_error = 0, 0, None

    path = resolve_dataset_path(format_key, selected_dataset) if selected_dataset else None
    if fmt['enabled'] and path:
        if force_refresh:
            _offset_cache.pop(path, None)
            _stats_cache.pop(path, None)
        starts = load_line_index(path)
        total_rows = len(starts or [])
        total_pages = max(1, (total_rows + per_page - 1) // per_page)

        # A ?row= deep link wins over ?page=, so a linked row lands on screen.
        if focus_row is not None and 0 <= focus_row < total_rows:
            page = focus_row // per_page + 1
        page = max(1, min(page, total_pages))

        start = (page - 1) * per_page
        indices = range(start, min(start + per_page, total_rows))
        summarize = _ROW_PARSERS[format_key]['summarize']
        for index, raw in sorted(read_rows(path, indices).items()):
            if raw is None:
                rows.append({'index': index, 'unreadable': True,
                             'warnings': ['row is not valid JSON']})
                continue
            try:
                rows.append(summarize(raw, index))
            except (KeyError, TypeError, ValueError, NotImplementedError) as e:
                rows.append({'index': index, 'unreadable': True,
                             'warnings': [f'could not summarize: {e}']})

        page_stats = aggregate_row_stats(r for r in rows if not r.get('unreadable'))
        dataset_meta = build_dataset_meta(path, selected_dataset, total_rows)
    elif fmt['enabled'] and selected_dataset:
        load_error = f'Dataset "{selected_dataset}" could not be opened.'

    return render_template('training_data_viewer.html',
                           formats=list(FORMATS.values()),
                           selected_format=format_key,
                           format_meta=fmt,
                           datasets=datasets,
                           selected_dataset=selected_dataset,
                           dataset_root=os.path.relpath(_format_root(format_key), _BASE_DIR),
                           dataset_meta=dataset_meta,
                           rows=rows,
                           page_stats=page_stats,
                           page=page,
                           per_page=per_page,
                           per_page_options=PER_PAGE_OPTIONS,
                           total_rows=total_rows,
                           total_pages=total_pages,
                           focus_row=focus_row,
                           load_error=load_error)


def render_row_api(format_key, index):
    """Return one row's full render payload for lazy loading."""
    if not FORMATS[format_key]['enabled']:
        return jsonify({'error': f'{FORMATS[format_key]["title"]} rows are not parsed yet'}), 501

    dataset = request.args.get('dataset', '')
    path = resolve_dataset_path(format_key, dataset)
    if path is None:
        return jsonify({'error': 'Dataset not found'}), 404

    raw = read_rows(path, [index]).get(index)
    if raw is None:
        return jsonify({'error': f'Row {index} not found or not valid JSON'}), 404

    try:
        payload = _ROW_PARSERS[format_key]['normalize'](raw, index)
    except NotImplementedError as e:
        return jsonify({'error': str(e)}), 501
    except (KeyError, TypeError, ValueError) as e:
        return jsonify({'error': f'Could not parse row {index}: {e}'}), 500

    resp = jsonify({'format': format_key, 'dataset': dataset, **payload})
    # Conditional GET: reopening an unchanged row revalidates to a 304 instead
    # of re-shipping the whole message stream.
    try:
        resp.set_etag(f'{os.path.getmtime(path)}-{index}')
    except OSError:
        return resp
    resp.cache_control.no_cache = True
    return resp.make_conditional(request)


def render_stats_api(format_key):
    """Return whole-dataset statistics, computed on first request and cached."""
    if not FORMATS[format_key]['enabled']:
        return jsonify({'error': f'{FORMATS[format_key]["title"]} rows are not parsed yet'}), 501

    dataset = request.args.get('dataset', '')
    path = resolve_dataset_path(format_key, dataset)
    if path is None:
        return jsonify({'error': 'Dataset not found'}), 404

    stats = compute_dataset_stats(format_key, path)
    if stats is None:
        return jsonify({'error': f'Could not roll up "{dataset}"'}), 500
    return jsonify({'format': format_key, 'dataset': dataset, 'stats': stats})


def render_datasets_api(format_key):
    """List the dataset files available to one format."""
    return jsonify({
        'format': format_key,
        'enabled': FORMATS[format_key]['enabled'],
        'root': os.path.relpath(_format_root(format_key), _BASE_DIR),
        'datasets': get_dataset_files(format_key),
    })


def make_format_blueprint(format_key):
    """Build the blueprint for one training format.

    SFT and RL differ only in their folder and row parser, so both tabs are the
    same routes over the shared views above.
    """
    bp = Blueprint(f'training_{format_key}', __name__)

    @bp.route('/')
    def index():
        return render_index(format_key)

    @bp.route('/api/row/<int:index>')
    def row_api(index):
        return render_row_api(format_key, index)

    @bp.route('/api/stats')
    def stats_api():
        return render_stats_api(format_key)

    @bp.route('/api/datasets')
    def datasets_api():
        return render_datasets_api(format_key)

    return bp


sft_bp = make_format_blueprint('sft')
rl_bp = make_format_blueprint('rl')


# ---------- App ----------
_GZIP_MIN_BYTES = 16 * 1024
_GZIP_MIMETYPES = ('application/json', 'text/html')


def _gzip_response(resp):
    """Gzip large HTML/JSON responses; message streams compress ~10x."""
    if (resp.status_code == 200
            and resp.mimetype in _GZIP_MIMETYPES
            and not resp.direct_passthrough
            and (resp.content_length or 0) > _GZIP_MIN_BYTES
            and 'gzip' in request.headers.get('Accept-Encoding', '').lower()):
        resp.set_data(gzip.compress(resp.get_data(), compresslevel=5))
        resp.headers['Content-Encoding'] = 'gzip'
        resp.headers.add('Vary', 'Accept-Encoding')
    return resp


def create_app():
    app = Flask(__name__)
    app.register_blueprint(sft_bp, url_prefix='/sft')
    app.register_blueprint(rl_bp, url_prefix='/rl')
    app.after_request(_gzip_response)

    @app.route('/')
    def home():
        return redirect(f'/{DEFAULT_FORMAT}/')

    return app


if __name__ == '__main__':
    create_app().run(debug=True, host='0.0.0.0', port=5003)
