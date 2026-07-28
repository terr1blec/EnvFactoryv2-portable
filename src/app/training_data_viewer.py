"""Training-data viewer app: swift SFT rows at /sft, verl RL rows at /rl.

Where viewer.py shows what QueryGen *produced* (logs at /logs, samples at /data),
this app shows what ``src/data/process_data.py`` *made of it* — one row per
training example, rendered as the message stream the trainer actually sees, along
two axes: *position* (replayed history vs. the current turn, which the history
switch hides and shows) and *supervision* (frozen vs. trainable, per message).

The two formats are two blueprints behind a tab toggle, the same way viewer.py
toggles Logs and Data:

* ``/sft`` — MS-Swift agent format (``messages`` + ``tools``), read from ``data/sft``.
* ``/rl``  — verl rollout rows (``prompt`` / ``envs`` / ``reward_model`` /
  ``extra_info``), read from ``data/rl``.

Both share one implementation, parameterized by format, because the two differ
only in their folder, their row parser and their statistics columns. Dataset
files are large (hundreds of MB) and their rows are independent, so the render
path never reads one whole: a byte-offset index gives the row count and random
access, a page parses only the rows it shows, and a row's full message stream is
fetched lazily by the API. The one whole-file pass is the statistics rollup,
which is likewise kept off the render path — the page fetches it from
``stats_api`` and it is cached by mtime.

The supervision axis differs between the two, and the viewer follows the format
rather than flattening them together. An SFT row is supervised per message, so
each block carries a loss badge. An RL row has no supervised messages at all:
the prompt is entirely frozen and everything the trainer scores lives beside it
— the gold tool calls the trace reward matches against, the initial and final
state the state reward compares, and the grade function. Those render as their
own blocks after the prompt rather than as messages.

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

# Each format owns a URL prefix, a folder under ``data/``, a row parser and a
# set of statistics columns. Everything else — routes, filters, pagination,
# lazy loading, the offset index — is shared.
FORMATS = {
    'sft': {
        'key': 'sft',
        'label': 'SFT',
        'title': 'Swift SFT',
        'icon': 'fa-graduation-cap',
        'folder': 'sft',
        'enabled': True,
        'note': 'MS-Swift agent format: a system prompt, the replayed history, and the current turn.',
        'build_flag': '--swift_sft_output_path',
        'build_name': 'toolagent.jsonl',
    },
    'rl': {
        'key': 'rl',
        'label': 'RL',
        'title': 'verl RL',
        'icon': 'fa-dice',
        'folder': 'rl',
        'enabled': True,
        'note': ('verl rollout rows: a frozen prompt, plus the gold tool calls, states '
                 'and grade function the reward is computed from.'),
        'build_flag': '--rl_output_train_path',
        'build_name': 'toolagent_train.jsonl',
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


def _pill(cls, icon, text):
    """One header pill. Formats describe their own, so the template stays shared."""
    return {'cls': cls, 'icon': icon, 'text': text}


def _extra_block(kind, icon, label, content, collapsed=True, position='before'):
    """A non-message block rendered alongside a row's message stream.

    SFT uses one for its tool schemas; RL uses several for the reward inputs that
    sit beside the prompt rather than inside it. ``position`` places the block
    before or after the messages — context ahead of the stream, reward behind it.
    """
    return {'kind': kind, 'icon': icon, 'label': label, 'content': content,
            'collapsed': collapsed, 'position': position}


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
    n_trainable = sum(1 for m in current if m.get('loss'))
    n_tools = len(_as_list(raw.get('tools')))
    n_calls = counts.get('tool_call', 0)

    pills = [_pill('pill-ok', 'fa-fire', f'{n_trainable} trainable')]
    if frozen:
        pills.append(_pill('pill-warn', 'fa-snowflake', f'{frozen} frozen'))
    if history:
        pills.append(_pill('pill-muted', 'fa-clock-rotate-left', f'{history} history'))
    pills.append(_pill('pill-env', 'fa-screwdriver-wrench', f'{n_tools} tools'))

    return {
        'index': index,
        'n_messages': len(current),
        'n_steps': steps,
        'n_tool_call_steps': tool_call_steps,
        'n_tool_calls': n_calls,
        'n_tool_responses': counts.get('tool_response', 0),
        'n_trainable': n_trainable,
        'n_frozen': frozen,
        'n_tools': n_tools,
        'n_history': history,
        'has_history': history > 0,
        'headline': (f"{steps} step{'' if steps == 1 else 's'} · "
                     f"{n_calls} tool calls · {len(current)} messages"),
        'pills': pills,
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

    tools = _as_list(raw.get('tools'))
    extras = []
    if tools:
        names = ', '.join((t.get('function') or {}).get('name') or t.get('name') or '?'
                          for t in tools)
        label = f'Tool Schemas ({len(tools)})'
        if not isinstance(raw.get('tools'), str):
            label += ' — not serialized'
        extras.append(_extra_block(
            'tools', 'fa-toolbox', label,
            names + '\n\n' + json.dumps(tools, ensure_ascii=False, indent=2)))

    return {
        'index': index,
        'messages': messages,
        'extras': extras,
        'summary': summarize_sft_row(raw, index),
    }


# ---------- RL (verl) ----------
def _rl_json(value, default):
    """Parse a verl column carried as a JSON string, tolerating an already-parsed one.

    ``envs``, ``ground_truth``, ``initial_state`` and ``final_state`` are all
    serialized by the converter so that HF ``datasets`` infers a flat string
    column instead of trying to unify one struct schema across every environment.
    """
    if isinstance(value, str):
        try:
            return json.loads(value)
        except (TypeError, ValueError):
            return default
    return default if value is None else value


def _rl_envs(raw):
    """The environment names a row's tools are drawn from."""
    envs = _rl_json(raw.get('envs'), [])
    return [str(e) for e in envs] if isinstance(envs, list) else []


def _rl_gold_calls(raw):
    """The gold tool-call sequence the trace reward matches a rollout against."""
    calls = _rl_json((raw.get('reward_model') or {}).get('ground_truth'), [])
    return calls if isinstance(calls, list) else []


def _rl_history_end(prompt):
    """Index of the user message that opens the current turn.

    A verl row carries earlier turns inside the prompt as frozen history, exactly
    as the SFT rows do — but there is no loss flag to find the boundary with,
    because nothing in an RL prompt is supervised. The row's own query is instead
    the *last* user message: everything between the system prompt and it is
    replay, and everything after it is the rollout the trainer will generate.
    """
    return next((i for i in range(len(prompt) - 1, -1, -1)
                 if prompt[i].get('role') == 'user'), 0)


def _rl_call_name(call):
    """A gold call's tool name, whichever of the two call shapes it arrived in."""
    if not isinstance(call, dict):
        return ''
    return call.get('name') or (call.get('function') or {}).get('name') or ''


def validate_rl_row(raw, prompt, envs, gold_calls, extra_info):
    """Structural problems that would make a row bad RL data.

    These are the invariants ``convert_to_verl_format`` is meant to hold, plus
    the ones ``RLHFDataset`` and ``ToolAgentLoop`` rely on downstream — a row
    whose ``envs`` are unparsable or whose gold calls are not namespaced to them
    trains against a reward that can never fire.
    """
    warnings = []
    if not prompt:
        return ['row has no prompt']
    if prompt[0].get('role') != 'system':
        warnings.append('prompt does not open with a system message')
    if prompt[-1].get('role') != 'user':
        warnings.append(f"prompt ends on a {prompt[-1].get('role')} message rather than the user query")
    if any(not _text_of(m).strip() and not m.get('tool_calls') for m in prompt):
        warnings.append('prompt contains a blank-content message')

    if not isinstance(raw.get('envs'), str):
        warnings.append('envs is not a JSON string — the dataset loader parses it as one')
    if not envs:
        warnings.append('no environments listed — every row is dropped by the tool-config filter')

    if not gold_calls:
        warnings.append('no gold tool calls — the trace reward can never fire')
    prefixes = tuple(f'{env.lower()}_' for env in envs)
    for call in gold_calls:
        name = _rl_call_name(call)
        if not name:
            warnings.append('a gold tool call has no name')
        elif prefixes and not name.startswith(prefixes):
            warnings.append(f'gold call "{name}" is not namespaced to any of this row\'s envs')
        if isinstance(call, dict) and not isinstance(call.get('arguments'), dict):
            warnings.append(f'gold call "{name or "?"}" carries non-object arguments')
        # One warning per row is enough to flag the defect; listing all 19 is noise.
        if warnings and warnings[-1].startswith(('gold call', 'a gold tool call')):
            break

    initial = _rl_json(extra_info.get('initial_state'), None)
    if not isinstance(initial, dict) or not initial:
        warnings.append('initial_state is not a non-empty JSON object')
    elif envs and set(initial) != set(envs):
        warnings.append('envs and initial_state disagree on which environments are present')
    if not isinstance(_rl_json(extra_info.get('final_state'), None), dict):
        warnings.append('final_state is not a JSON object — the state reward has nothing to compare')
    if not extra_info.get('grade_fcn'):
        warnings.append('no grade function — this row is scored by the trace reward alone')

    # The converter stringifies arguments when freezing history, but the chat
    # template serializes them again, so the replayed calls render double-encoded.
    if any(isinstance((c.get('function') or {}).get('arguments'), str)
           for m in prompt for c in (m.get('tool_calls') or [])):
        warnings.append('a history tool call carries arguments as a JSON string, not an object')
    return warnings


def summarize_rl_row(raw, index):
    """Compact header for one verl RL row.

    An RL row has no trainable messages to count, so where the SFT summary
    measures supervision this one measures the reward inputs: how many gold calls
    the trace reward has to match, and what the generator scored on the attempt
    the row was built from.
    """
    prompt = raw.get('prompt') or []
    extra_info = raw.get('extra_info') or {}
    metrics = extra_info.get('metrics') or {}
    envs = _rl_envs(raw)
    gold_calls = _rl_gold_calls(raw)

    history_end = _rl_history_end(prompt)
    # The system prompt is context, not replay; history is what sits between it
    # and the query. Rendered history is one block per call/response, not per
    # message, so count it the way the stream will show it.
    history = sum(1 + len(m.get('tool_calls') or []) if m.get('role') == 'assistant' else 1
                  for m in prompt[1:history_end])
    # A malformed prompt may hold no user message at all, in which case the
    # boundary falls on the system prompt rather than a query worth previewing.
    query = prompt[history_end] if history_end < len(prompt) else None
    if query is not None and query.get('role') != 'user':
        query = None

    judge_acc = float(metrics.get('judge_acc') or 0.0)
    grade_acc = float(metrics.get('grade_acc') or 0.0)
    grade_reward = float(metrics.get('grade_score') or 0.0)

    pills = [_pill('pill-ok' if gold_calls else 'pill-bad', 'fa-bullseye',
                   f'{len(gold_calls)} gold calls')]
    if history:
        pills.append(_pill('pill-muted', 'fa-clock-rotate-left', f'{history} history'))
    pills.append(_pill('pill-mode', 'fa-gavel', f'judge {judge_acc:.2f}'))
    pills.append(_pill('pill-mode', 'fa-star', f'grade {grade_reward:.2f}'))
    pills.extend(_pill('pill-env', 'fa-cube', env) for env in envs)

    return {
        'index': index,
        'n_messages': len(prompt),
        'n_gold_calls': len(gold_calls),
        'n_envs': len(envs),
        'n_history': history,
        'has_history': history > 0,
        'n_graded': 1 if extra_info.get('grade_fcn') else 0,
        'judge_acc': judge_acc,
        'grade_acc': grade_acc,
        'grade_reward': grade_reward,
        'headline': (f'{len(gold_calls)} gold calls · {len(prompt)} prompt messages · '
                     f"{len(envs)} env{'' if len(envs) == 1 else 's'}"),
        'pills': pills,
        'query': _truncate(_text_of(query) if query else ''),
        'warnings': validate_rl_row(raw, prompt, envs, gold_calls, extra_info),
    }


def normalize_rl_row(raw, index):
    """Full render payload for one verl RL row: the prompt, then the reward inputs.

    The prompt is rendered as the same message stream the SFT rows use, so a
    replayed turn looks the same in both tabs; the difference is that no message
    carries a loss flag, because an RL prompt is frozen end to end. What the
    trainer actually scores follows the stream as its own blocks.
    """
    prompt = raw.get('prompt') or []
    extra_info = raw.get('extra_info') or {}
    history_end = _rl_history_end(prompt)

    messages = []

    def add(kind, content, role=None, label=None, history=False):
        messages.append({'index': len(messages), 'role': role or kind, 'kind': kind,
                         'label': label, 'content': content, 'loss': None,
                         'history': history})

    for i, message in enumerate(prompt):
        role = message.get('role', '')
        text = _text_of(message)
        # The system prompt is shared context, never replay; the query opens the
        # current turn, so neither hides with the history switch.
        history = 0 < i < history_end
        if role == 'assistant':
            if text.strip():
                add('assistant', text, history=history)
            for call in message.get('tool_calls') or []:
                fn = call.get('function') or {}
                args = fn.get('arguments')
                # Frozen history stringifies arguments; show the object either way.
                parsed = _rl_json(args, args) if isinstance(args, str) else args
                add('tool_call', json.dumps({'name': fn.get('name', ''), 'arguments': parsed},
                                            ensure_ascii=False, indent=2),
                    label=fn.get('name'), history=history)
        elif role == 'tool':
            add('tool_response', _pretty_json(text), label=message.get('name'), history=history)
        else:
            add(role or 'message', text, history=history)

    gold_calls = _rl_gold_calls(raw)
    initial_state = _rl_json(extra_info.get('initial_state'), {})
    final_state = _rl_json(extra_info.get('final_state'), {})

    extras = []
    if gold_calls:
        names = '\n'.join(f'{i + 1:>3}. {_rl_call_name(c)}' for i, c in enumerate(gold_calls))
        extras.append(_extra_block(
            'gold', 'fa-bullseye', f'Gold Tool Calls ({len(gold_calls)})',
            names + '\n\n' + json.dumps(gold_calls, ensure_ascii=False, indent=2),
            position='after'))
    for kind, label, state in (('initial', 'Initial State', initial_state),
                               ('final', 'Final State', final_state)):
        body = json.dumps(state, ensure_ascii=False, indent=2)
        keys = ', '.join(state) if isinstance(state, dict) else ''
        extras.append(_extra_block(
            'state', 'fa-database', f'{label} ({_human_size(len(body))}{": " + keys if keys else ""})',
            body, position='after'))
    if extra_info.get('grade_fcn'):
        extras.append(_extra_block(
            'grade', 'fa-scale-balanced', 'Grade Function',
            extra_info['grade_fcn'], position='after'))

    return {
        'index': index,
        'messages': messages,
        'extras': extras,
        'summary': summarize_rl_row(raw, index),
    }


_ROW_PARSERS = {
    'sft': {'summarize': summarize_sft_row, 'normalize': normalize_sft_row},
    'rl': {'summarize': summarize_rl_row, 'normalize': normalize_rl_row},
}


# ---------- Statistics ----------
# Each format sums its own per-row keys and derives its own columns from them.
# ``columns`` drives both the table header and its cells, so a format's numbers
# are declared once here rather than duplicated into the template.
def _sft_derived(totals, n_rows):
    return {
        'avg_steps': totals['n_steps'] / n_rows,
        'avg_tool_calls': totals['n_tool_calls'] / n_rows,
        'avg_trainable': totals['n_trainable'] / n_rows,
        'avg_frozen': totals['n_frozen'] / n_rows,
        # Parallelism: calls issued per step that called anything at all.
        'avg_calls_per_step': (totals['n_tool_calls'] / totals['n_tool_call_steps']
                               if totals['n_tool_call_steps'] else 0.0),
    }


def _rl_derived(totals, n_rows):
    return {
        'avg_gold_calls': totals['n_gold_calls'] / n_rows,
        'avg_envs': totals['n_envs'] / n_rows,
        'avg_history': totals['n_history'] / n_rows,
        'avg_judge_acc': totals['judge_acc'] / n_rows,
        'avg_grade_acc': totals['grade_acc'] / n_rows,
        'avg_grade_reward': totals['grade_reward'] / n_rows,
    }


_STATS_SPECS = {
    'sft': {
        'totals': ('n_steps', 'n_tool_call_steps', 'n_tool_calls', 'n_trainable', 'n_frozen'),
        'derive': _sft_derived,
        'columns': [
            {'key': 'n_rows', 'label': 'Rows', 'fmt': 'int',
             'tip': 'The number of training examples in scope. One row is one trainable attempt at one turn, so a row and a turn are the same thing here.'},
            {'key': 'avg_steps', 'label': 'Avg steps', 'fmt': 'avg',
             'tip': "The average number of agent decision steps per turn. A step is one assistant turn — its reasoning, its prose and any parallel tool calls it fires — so a turn's steps are its tool-call rounds plus the final answer."},
            {'key': 'avg_tool_calls', 'label': 'Avg calls', 'fmt': 'avg',
             'tip': 'The average number of tool calls issued per turn. Every call counts, including calls fired in parallel within one step.'},
            {'key': 'avg_calls_per_step', 'label': 'Calls / step', 'fmt': 'avg',
             'tip': 'The average number of tool calls per step that called anything. How parallel the agent is: 1.0 means strictly one call at a time.'},
            {'key': 'avg_trainable', 'label': 'Avg trainable', 'fmt': 'avg',
             'tip': 'The average number of trainable messages per turn — those carrying loss: true, the ones the model is fitted to.'},
            {'key': 'avg_frozen', 'label': 'Avg frozen', 'fmt': 'avg',
             'tip': 'The average number of frozen messages per turn — those carrying loss: false. Inside a turn these are masked tool-call groups, dropped because one call in the group was malformed.'},
            {'key': 'n_with_warnings', 'label': 'Warnings', 'fmt': 'int',
             'tip': 'The number of rows failing at least one structural check: a missing system prompt, a tool_call run with no matching responses, a payload that is not valid JSON.'},
        ],
    },
    'rl': {
        'totals': ('n_gold_calls', 'n_envs', 'n_history', 'n_graded',
                   'judge_acc', 'grade_acc', 'grade_reward'),
        'derive': _rl_derived,
        'columns': [
            {'key': 'n_rows', 'label': 'Rows', 'fmt': 'int',
             'tip': 'The number of rollout prompts in scope. One row is one solvable task at one turn — the task the policy will be asked to solve.'},
            {'key': 'avg_gold_calls', 'label': 'Avg gold calls', 'fmt': 'avg',
             'tip': "The average length of the gold tool-call sequence, taken from the generator's best attempt. This is what the trace reward matches a rollout against."},
            {'key': 'avg_envs', 'label': 'Avg envs', 'fmt': 'avg',
             'tip': "The average number of environments a row's tools are drawn from. Rows naming an environment absent from the tool config are dropped by the dataset loader."},
            {'key': 'avg_history', 'label': 'Avg history', 'fmt': 'avg',
             'tip': 'The average number of replayed blocks per prompt — the earlier turns of the same conversation, frozen ahead of the query. Zero on first turns.'},
            {'key': 'avg_judge_acc', 'label': 'Judge acc', 'fmt': 'avg',
             'tip': "The average judge pass rate across the task's attempts during generation. Low means the task was hard for the generator, which is what makes it worth training on."},
            {'key': 'avg_grade_acc', 'label': 'Grade acc', 'fmt': 'avg',
             'tip': "The average grade reward across the task's attempts during generation."},
            {'key': 'avg_grade_reward', 'label': 'Grade reward', 'fmt': 'avg',
             'tip': 'The average grade reward of the gold attempt each row was built from. Near 1.00 by construction, since the gold attempt is the one that passed.'},
            {'key': 'n_graded', 'label': 'Graded', 'fmt': 'int',
             'tip': 'The number of rows carrying a grade function. A row without one is scored by the trace reward alone.'},
            {'key': 'n_with_warnings', 'label': 'Warnings', 'fmt': 'int',
             'tip': "The number of rows failing at least one structural check: unparsable envs, no gold calls, a gold call not namespaced to the row's environments, a missing state."},
        ],
    },
}


def aggregate_row_stats(format_key, summaries):
    """Roll up row summaries into one scope's statistics.

    Consumes the summaries lazily, so the same function serves a page (a list
    already in hand) and a whole dataset (a stream of thousands of rows that is
    never materialized). Averages are per row — and since a row is exactly one
    turn, per row is per turn in both formats.
    """
    spec = _STATS_SPECS[format_key]
    totals = dict.fromkeys(spec['totals'], 0)
    n_rows = n_warnings = 0

    for summary in summaries:
        n_rows += 1
        for key in spec['totals']:
            totals[key] += summary.get(key, 0)
        n_warnings += 1 if summary.get('warnings') else 0

    if not n_rows:
        return {}
    return {
        'n_rows': n_rows,
        **totals,
        **spec['derive'](totals, n_rows),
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
        stats = aggregate_row_stats(format_key, summaries())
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

        page_stats = aggregate_row_stats(
            format_key, (r for r in rows if not r.get('unreadable')))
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
                           stats_columns=_STATS_SPECS[format_key]['columns'],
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
