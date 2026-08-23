"""Critic diagnostics blueprint, mounted at /critic by the rollout viewer app.

Reads the ``.pt`` dumps slime writes under ``--save-debug-train-data`` (format
version 2), which carry the full per-token ``values`` / ``returns`` per sample.
Everything here answers one question the scalar critic loss cannot: is the
value function actually learning, and where does its error sit?

Per dump it computes explained variance (1 - Var(V-R)/Var(R), loss-masked),
signed bias (mean V-R, invisible to EV), terminal-token residuals (where
GAE-propagated bias concentrates), the |residual| position profile, and how
well the terminal value separates successful from failed trajectories. Per run
it renders the trend of those numbers across rollout steps.

Dumps live in a ``train_data/`` directory beside ``rollout_data/`` (the name
is the discovery convention); summaries are cached in memory and as
``.critic_summary_cache/*.json`` sidecars so the run trend stays incremental.
"""
import json
import math
import os
import pickle
import re
import time

from flask import Blueprint, current_app, jsonify, render_template, request

TRAIN_DATA_DIR = 'train_data'

_SIDECAR_DIR = '.critic_summary_cache'
_DISK_CACHE = os.environ.get('ROLLOUT_VIEWER_DISK_CACHE', '1') != '0'
# Bump whenever the summary payload changes; sidecars are keyed by dump mtime.
_SUMMARY_SCHEMA = 2

# A trajectory scoring at least this is treated as a success when splitting
# terminal values by outcome (matches the rollout viewer's score pill).
SUCCESS_THRESHOLD = 0.999

PER_PAGE_OPTIONS = [10, 25, 50]
DEFAULT_PER_PAGE = 25
POSITION_BUCKETS = 10
SPARKLINE_POINTS = 240

SORTS = {
    'index': 'Sample order',
    'terminal_abs_desc': '|Terminal residual| (high first)',
    'residual_abs_desc': 'Mean |residual| (high first)',
    'reward_asc': 'Reward (low first)',
    'length_desc': 'Longest first',
}

_dump_cache = {}     # path -> {'mtime', 'payload', 'ts'}
_MAX_DUMP_CACHE_SIZE = 2

_summary_cache = {}  # path -> {'mtime', 'summary', 'ts'}
_MAX_SUMMARY_CACHE_SIZE = 512


# ---------- Discovery ----------
def rollout_root():
    """The same rollout root the host app scans; set at registration time."""
    return current_app.config['CRITIC_ROLLOUT_ROOT']


def get_runs():
    """Experiments with a ``train_data`` dump directory, as root-relative paths."""
    root = rollout_root()
    runs = []
    for dirpath, _dirs, names in os.walk(root):
        if os.path.basename(dirpath) != TRAIN_DATA_DIR:
            continue
        if any(n.endswith('.pt') for n in names):
            runs.append(os.path.relpath(os.path.dirname(dirpath), root))
    return sorted(runs)


def resolve_dump_dir(run):
    """Absolute ``train_data`` path of ``run``; rejects traversal like the host app."""
    if not run:
        return None
    root = os.path.realpath(rollout_root())
    path = os.path.realpath(os.path.join(root, run, TRAIN_DATA_DIR))
    if not path.startswith(root + os.sep):
        return None
    return path if os.path.isdir(path) else None


def get_dumps(run):
    """Dump file names of one run, ordered by embedded rollout id."""
    dump_dir = resolve_dump_dir(run)
    if dump_dir is None:
        return []

    def sort_key(name):
        found = re.search(r'\d+', name)
        return (int(found.group()) if found else -1, name)

    return sorted((n for n in os.listdir(dump_dir) if n.endswith('.pt')), key=sort_key)


def load_dump(path):
    """One train dump, mtime-cached; a dump holds a whole batch so keep few."""
    try:
        mtime = os.path.getmtime(path)
    except OSError:
        return None
    cached = _dump_cache.get(path)
    if cached and cached['mtime'] == mtime:
        cached['ts'] = time.time()
        return cached['payload']

    try:
        import torch  # imported here so the app still starts without it
    except ImportError as e:
        raise RuntimeError('torch is required to read train dumps: ' + str(e)) from e
    try:
        payload = torch.load(path, weights_only=True, map_location='cpu')
    except (OSError, RuntimeError, EOFError, ValueError, pickle.UnpicklingError) as e:
        print(f'Error reading train dump {path}: {e}')
        return None
    if not isinstance(payload, dict):
        print(f'Error reading train dump {path}: expected a dict, got {type(payload).__name__}')
        return None

    _dump_cache[path] = {'mtime': mtime, 'payload': payload, 'ts': time.time()}
    while len(_dump_cache) > _MAX_DUMP_CACHE_SIZE:
        oldest = min(_dump_cache, key=lambda k: _dump_cache[k]['ts'])
        _dump_cache.pop(oldest, None)
    return payload


# ---------- Per-sample / per-dump analysis ----------
def _sample_tensors(sample):
    """(values, returns, mask) as aligned 1D float tensors, or None if absent."""
    import torch

    values, returns = sample.get('values'), sample.get('returns')
    if not (torch.is_tensor(values) and torch.is_tensor(returns)):
        return None
    values = values.flatten().float()
    returns = returns.flatten().float()
    mask = sample.get('loss_masks')
    mask = mask.flatten().bool() if torch.is_tensor(mask) else torch.ones_like(values, dtype=torch.bool)
    n = min(values.numel(), returns.numel(), mask.numel())
    return values[:n], returns[:n], mask[:n]


def summarize_sample(sample, position):
    """Small-float record for one trajectory; drives the table and aggregates."""
    reward = float(sample.get('rewards') or 0.0)
    record = {
        'index': position,
        'sample_index': sample.get('sample_index'),
        'reward': reward,
        'success': reward >= SUCCESS_THRESHOLD,
        'response_length': int(sample.get('response_lengths') or 0),
        'has_values': False,
    }
    tensors = _sample_tensors(sample)
    if tensors is None:
        return record
    values, returns, mask = tensors
    trainable = mask.nonzero(as_tuple=True)[0]
    record['trainable_tokens'] = int(trainable.numel())
    if not trainable.numel():
        return record
    first, last = int(trainable[0]), int(trainable[-1])
    residual = (values - returns)[mask]
    record.update({
        'has_values': True,
        'value_terminal': values[last].item(),
        'return_terminal': returns[last].item(),
        'terminal_residual': (values[last] - returns[last]).item(),
        'first_residual': (values[first] - returns[first]).item(),
        'residual_mean': residual.mean().item(),
        'residual_abs': residual.abs().mean().item(),
        'residual_std': residual.std(correction=0).item() if residual.numel() > 1 else 0.0,
        'value_mean': values[mask].mean().item(),
        'return_mean': returns[mask].mean().item(),
    })
    return record


def _auc(pos, neg):
    """Mann-Whitney AUC of ``pos`` scores ranking above ``neg`` scores."""
    if not pos or not neg:
        return None
    wins = sum((p > n) + 0.5 * (p == n) for p in pos for n in neg)
    return wins / (len(pos) * len(neg))


def _position_profile(samples):
    """Mean |V-R| per relative-position bucket over the trainable tokens."""
    sums = [0.0] * POSITION_BUCKETS
    counts = [0] * POSITION_BUCKETS
    for sample in samples:
        tensors = _sample_tensors(sample)
        if tensors is None:
            continue
        values, returns, mask = tensors
        residual = (values - returns)[mask].abs().tolist()
        n = len(residual)
        if n < 2:
            continue
        for i, r in enumerate(residual):
            bucket = min(int(i * POSITION_BUCKETS / n), POSITION_BUCKETS - 1)
            sums[bucket] += r
            counts[bucket] += 1
    return [s / c if c else 0.0 for s, c in zip(sums, counts)]


def aggregate_dump(samples, summaries):
    """Dump-level critic stats: EV, bias, terminal residuals, outcome separation."""
    import torch

    def explained_variance(ret_parts, res_parts):
        if not ret_parts:
            return None
        returns = torch.cat(ret_parts)
        if returns.numel() < 2:
            return None
        ret_var = returns.var(correction=0).item()
        if ret_var <= 1e-8:
            return 0.0
        return 1.0 - torch.cat(res_parts).var(correction=0).item() / ret_var

    ret_parts, res_parts, val_parts = [], [], []
    grouped = {True: ([], []), False: ([], [])}  # success -> (ret, res)
    for sample, summary in zip(samples, summaries):
        tensors = _sample_tensors(sample)
        if tensors is None or not summary.get('has_values'):
            continue
        values, returns, mask = tensors
        ret_parts.append(returns[mask])
        res_parts.append((values - returns)[mask])
        val_parts.append(values[mask])
        group = grouped[bool(summary['success'])]
        group[0].append(returns[mask])
        group[1].append((values - returns)[mask])
    if not ret_parts:
        return {'n_samples': len(summaries), 'has_values': False}

    returns = torch.cat(ret_parts)
    residual = torch.cat(res_parts)
    values = torch.cat(val_parts)
    ret_var = returns.var(correction=0).item() if returns.numel() > 1 else 0.0

    terminal = [s for s in summaries if s.get('has_values')]
    terminal_residuals = [s['terminal_residual'] for s in terminal]
    success_terminals = [s['value_terminal'] for s in terminal if s['success']]
    failure_terminals = [s['value_terminal'] for s in terminal if not s['success']]

    rewards = [s['reward'] for s in terminal]
    v_terms = [s['value_terminal'] for s in terminal]
    corr = None
    if len(terminal) > 1:
        r = torch.tensor(rewards)
        v = torch.tensor(v_terms)
        denom = r.std(correction=0) * v.std(correction=0)
        if denom > 1e-12:
            corr = (((r - r.mean()) * (v - v.mean())).mean() / denom).item()

    return {
        'n_samples': len(summaries),
        'has_values': True,
        'explained_variance': 1.0 - residual.var(correction=0).item() / ret_var if ret_var > 1e-8 else 0.0,
        'ev_success': explained_variance(*grouped[True]),
        'ev_failure': explained_variance(*grouped[False]),
        'value_bias': residual.mean().item(),
        'value_std': values.std(correction=0).item() if values.numel() > 1 else 0.0,
        'return_std': math.sqrt(ret_var),
        'terminal_residual_mean': sum(terminal_residuals) / len(terminal_residuals) if terminal_residuals else 0.0,
        'terminal_residual_abs': (sum(abs(t) for t in terminal_residuals) / len(terminal_residuals)
                                  if terminal_residuals else 0.0),
        'success_pct': 100.0 * len(success_terminals) / len(terminal) if terminal else 0.0,
        'terminal_success_mean': (sum(success_terminals) / len(success_terminals)) if success_terminals else None,
        'terminal_failure_mean': (sum(failure_terminals) / len(failure_terminals)) if failure_terminals else None,
        'terminal_auc': _auc(success_terminals, failure_terminals),
        'terminal_reward_corr': corr,
        'position_profile': _position_profile(samples),
        'avg_reward': sum(rewards) / len(rewards) if rewards else 0.0,
    }


# ---------- Summary caching ----------
def _sidecar_path(path):
    return os.path.join(os.path.dirname(path), _SIDECAR_DIR, os.path.basename(path) + '.json')


def summarize_dump(path):
    """Sample summaries + dump stats, cached in memory and as a json sidecar."""
    try:
        mtime = os.path.getmtime(path)
    except OSError:
        return None

    cached = _summary_cache.get(path)
    if cached and cached['mtime'] == mtime:
        cached['ts'] = time.time()
        return cached['summary']

    summary = None
    if _DISK_CACHE:
        try:
            with open(_sidecar_path(path), encoding='utf-8') as f:
                payload = json.load(f)
            if payload.get('mtime') == mtime and payload.get('schema') == _SUMMARY_SCHEMA:
                summary = payload
        except (OSError, ValueError):
            pass

    if summary is None:
        dump = load_dump(path)
        if dump is None:
            return None
        samples = dump.get('samples') or []
        summaries = [summarize_sample(s, i) for i, s in enumerate(samples)]
        summary = {
            'schema': _SUMMARY_SCHEMA,
            'mtime': mtime,
            'rollout_id': dump.get('rollout_id'),
            'summaries': summaries,
            'stats': aggregate_dump(samples, summaries),
        }
        if _DISK_CACHE:
            try:
                os.makedirs(os.path.dirname(_sidecar_path(path)), exist_ok=True)
                with open(_sidecar_path(path), 'w', encoding='utf-8') as f:
                    json.dump(summary, f, ensure_ascii=False)
            except (OSError, TypeError, ValueError):
                pass

    _summary_cache[path] = {'mtime': mtime, 'summary': summary, 'ts': time.time()}
    while len(_summary_cache) > _MAX_SUMMARY_CACHE_SIZE:
        oldest = min(_summary_cache, key=lambda k: _summary_cache[k]['ts'])
        _summary_cache.pop(oldest, None)
    return summary


def compute_trend(run):
    """Per-dump stat series across a run, for the trend charts."""
    dump_dir = resolve_dump_dir(run)
    if dump_dir is None:
        return []
    series = []
    for name in get_dumps(run):
        summary = summarize_dump(os.path.join(dump_dir, name))
        if summary is None or not summary['stats'].get('has_values'):
            continue
        series.append({'rollout_id': summary['rollout_id'], 'file': name, **summary['stats']})
    return series


# ---------- SVG helpers (server-rendered, no client JS dependencies) ----------
def _downsample(points, limit):
    if len(points) <= limit:
        return points
    stride = len(points) / limit
    return [points[min(int(i * stride), len(points) - 1)] for i in range(limit)]


def _polyline(series, width, height, lo, hi):
    """SVG polyline points for one series inside a fixed viewBox."""
    if not series:
        return ''
    span = (hi - lo) or 1.0
    step = width / max(len(series) - 1, 1)
    return ' '.join(
        f'{i * step:.1f},{height - (v - lo) / span * height:.1f}' for i, v in enumerate(series)
    )


def sample_sparkline(sample, width=340, height=56):
    """Value and return curves of one trajectory, shared scale, masked-token only."""
    tensors = _sample_tensors(sample)
    if tensors is None:
        return None
    values, returns, mask = tensors
    v = _downsample(values[mask].tolist(), SPARKLINE_POINTS)
    r = _downsample(returns[mask].tolist(), SPARKLINE_POINTS)
    if not v:
        return None
    lo, hi = min(min(v), min(r)), max(max(v), max(r))
    zero_y = None
    if lo <= 0.0 <= hi:
        zero_y = height - (0.0 - lo) / ((hi - lo) or 1.0) * height
    return {
        'width': width, 'height': height,
        'values': _polyline(v, width, height, lo, hi),
        'returns': _polyline(r, width, height, lo, hi),
        'zero_y': zero_y, 'lo': lo, 'hi': hi,
    }


def trend_chart(series, key, width=560, height=110):
    """One run-level metric as an SVG line with a zero axis."""
    points = [s.get(key) for s in series if s.get(key) is not None]
    if len(points) < 1:
        return None
    lo, hi = min(points + [0.0]), max(points + [0.0])
    span = (hi - lo) or 1.0
    return {
        'width': width, 'height': height,
        'line': _polyline(points, width, height, lo, hi),
        'zero_y': height - (0.0 - lo) / span * height,
        'lo': lo, 'hi': hi, 'last': points[-1],
        'labels': [s['rollout_id'] for s in series],
    }


# ---------- Views ----------
critic_bp = Blueprint('critic', __name__)

TREND_METRICS = [
    ('explained_variance', 'Explained variance', 'Healthy: climbs from deeply negative toward 0/positive. '
     'EV > 0 means the critic beats predicting the batch mean.'),
    ('value_bias', 'Value bias (mean V−R)', 'The level error EV is blind to; a monotonic drift here is the '
     'critic-level-bias failure even when EV looks fine.'),
    ('terminal_residual_mean', 'Terminal residual (V−R at last trainable token)', 'Where GAE(λ<1) concentrates '
     'bias and what silently steers stop/continue.'),
    ('terminal_auc', 'Terminal-value AUC (success vs failure)', 'Does V at the terminal token separate '
     'successful from failed trajectories? 0.5 = no signal.'),
]


@critic_bp.route('/')
def index():
    runs = get_runs()
    selected_run = request.args.get('run', '')
    if selected_run not in runs:
        selected_run = runs[0] if runs else None
    dumps = get_dumps(selected_run) if selected_run else []
    selected_dump = request.args.get('dump', '')
    if selected_dump not in dumps:
        selected_dump = dumps[-1] if dumps else None

    sort = request.args.get('sort', 'index')
    if sort not in SORTS:
        sort = 'index'
    page = request.args.get('page', 1, type=int)
    per_page = request.args.get('per_page', DEFAULT_PER_PAGE, type=int)
    if per_page not in PER_PAGE_OPTIONS:
        per_page = DEFAULT_PER_PAGE

    stats, rows, trend, charts, load_error = {}, [], [], [], None
    total_rows = total_pages = 0
    dump_dir = resolve_dump_dir(selected_run) if selected_run else None
    if dump_dir and selected_dump:
        path = os.path.join(dump_dir, selected_dump)
        try:
            summary = summarize_dump(path)
        except RuntimeError as e:  # torch missing
            summary, load_error = None, str(e)
        if summary is None and load_error is None:
            load_error = f'Dump "{selected_dump}" could not be read.'
        elif summary is not None:
            stats = summary['stats']
            kept = list(summary['summaries'])
            if sort == 'terminal_abs_desc':
                kept.sort(key=lambda s: -abs(s.get('terminal_residual') or 0.0))
            elif sort == 'residual_abs_desc':
                kept.sort(key=lambda s: -(s.get('residual_abs') or 0.0))
            elif sort == 'reward_asc':
                kept.sort(key=lambda s: s.get('reward') or 0.0)
            elif sort == 'length_desc':
                kept.sort(key=lambda s: -(s.get('response_length') or 0))
            total_rows = len(kept)
            total_pages = max(1, (total_rows + per_page - 1) // per_page)
            page = max(1, min(page, total_pages))
            page_rows = kept[(page - 1) * per_page:(page - 1) * per_page + per_page]

            # Sparklines come from the raw dump, only for the visible page.
            dump = load_dump(path)
            samples = (dump or {}).get('samples') or []
            for row in page_rows:
                spark = sample_sparkline(samples[row['index']]) if row['index'] < len(samples) else None
                rows.append({**row, 'sparkline': spark})

            trend = compute_trend(selected_run)
            charts = [
                {'key': key, 'label': label, 'tip': tip, 'chart': trend_chart(trend, key)}
                for key, label, tip in TREND_METRICS
            ]

    return render_template('slime_critic_viewer.html',
                           runs=runs,
                           selected_run=selected_run,
                           dumps=dumps,
                           selected_dump=selected_dump,
                           stats=stats,
                           position_buckets=POSITION_BUCKETS,
                           rows=rows,
                           charts=charts,
                           trend=trend,
                           sorts=SORTS,
                           selected_sort=sort,
                           page=page,
                           per_page=per_page,
                           per_page_options=PER_PAGE_OPTIONS,
                           total_rows=total_rows,
                           total_pages=total_pages,
                           success_threshold=SUCCESS_THRESHOLD,
                           load_error=load_error)


@critic_bp.route('/api/trend')
def trend_api():
    run = request.args.get('run', '')
    if resolve_dump_dir(run) is None:
        return jsonify({'error': 'Run not found'}), 404
    try:
        return jsonify({'run': run, 'series': compute_trend(run)})
    except RuntimeError as e:
        return jsonify({'error': str(e)}), 500
