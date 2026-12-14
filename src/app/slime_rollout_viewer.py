"""Rollout viewer app: slime training rollouts at /train, evaluation ones at /eval.

Reads the ``.pt`` dumps slime writes under ``--save-debug-rollout-data``, one per
rollout step. The dump is written before ``post_process_rewards``, so its rewards
are raw rather than group-relative advantages.

A dump is immutable once written, so its summaries are cached per dump — in memory
and as a ``.viewer_summary_cache/*.json`` sidecar (``ROLLOUT_VIEWER_DISK_CACHE=0``
disables it), which makes the whole-run rollup incremental.

Run with the toolagent conda env (torch is needed to read the dumps):
    python src/app/slime_rollout_viewer.py     # http://localhost:5004
"""
import gzip
import json
import os
import re
import statistics
import sys
import time
from collections import Counter

from flask import Blueprint, Flask, jsonify, redirect, render_template, request

_BASE_DIR = os.path.dirname(os.path.dirname(os.path.dirname(__file__)))
# Running this file directly puts src/app on sys.path, not the project root, which
# src.tools.tool_parser is imported from.
if _BASE_DIR not in sys.path:
    sys.path.insert(0, _BASE_DIR)
from src.app import slime_critic_viewer  # noqa: E402
_ROLLOUT_ROOT = os.environ.get('ROLLOUT_LOG_ROOT') or os.path.join(_BASE_DIR, 'log_rollout')

DUMP_FILE_EXTENSION = '.pt'
EVAL_PREFIX = 'eval_'

# Decides how a flat response is segmented back into turns for display.
TOOL_FORMAT = os.environ.get('ROLLOUT_TOOL_FORMAT', 'qwen3_coder')

KINDS = {
    'train': {
        'key': 'train',
        'label': 'Train',
        'title': 'Training Rollouts',
        'icon': 'fa-dumbbell',
        'note': 'One dump per rollout step, the batch the actor was updated on.',
    },
    'eval': {
        'key': 'eval',
        'label': 'Eval',
        'title': 'Evaluation Rollouts',
        'icon': 'fa-flask',
        'note': 'One dump per eval interval, generated at the eval sampling settings.',
    },
}
DEFAULT_KIND = 'train'

PER_PAGE_OPTIONS = [5, 10, 25, 50]
DEFAULT_PER_PAGE = 10
DEFAULT_GROUP_SIZE = 8

SORTS = {
    'index': 'Sample order',
    'score_desc': 'Score (high first)',
    'score_asc': 'Score (low first)',
    'length_desc': 'Longest first',
}
FILTERS = {
    'all': 'All samples',
    'success': 'Successful only',
    'zero': 'Zero score only',
    'removed': 'Removed from training',
    'problem': 'Failed / truncated / aborted',
    'warn': 'With warnings',
}

# The counters generate() records on metadata['rollout_stats'], in display order.
STAT_KEYS = [
    ('num_turns', 'turns'),
    ('num_tool_calls', 'tool calls'),
    ('num_parse_failures', 'parse failures'),
    ('num_content_after_tool_call', 'content after call'),
    ('num_hallucinated_tool_responses', 'hallucinated responses'),
]

_run_cache = {}               # kind -> {'runs': [...], 'ts': float}
_RUN_CACHE_TTL_SECONDS = 10

_dump_cache = {}              # path -> {'mtime', 'samples', 'rollout_id', 'ts'}
_MAX_DUMP_CACHE_SIZE = 3      # a dump is a whole batch of trajectories; keep few

_rollup_cache = {}            # (kind, run) -> {'sig', 'payload'}
_MAX_ROLLUP_CACHE_SIZE = 8

_summary_cache = {}           # path -> {'mtime', 'group_size', 'rollout_id', 'summaries', 'ts'}
_MAX_SUMMARY_CACHE_SIZE = 256
_SIDECAR_DIR = '.viewer_summary_cache'
_DISK_CACHE = os.environ.get('ROLLOUT_VIEWER_DISK_CACHE', '1') != '0'
# Bump whenever summarize_sample's output changes: a sidecar is keyed by the dump's
# mtime, which cannot notice that the code writing it has moved on.
_SUMMARY_SCHEMA = 2

_THINK_RE = re.compile(r'<think>(.*?)</think>', re.DOTALL)


# ---------- Dump discovery ----------
def _is_kind(name, kind):
    """Whether a dump file belongs to the training or the evaluation tab."""
    return name.startswith(EVAL_PREFIX) == (kind == 'eval')


def _rollout_sort_key(name):
    """Order dumps by their rollout id, which is embedded in the file name."""
    found = re.search(r'(\d+)', name)
    return (int(found.group(1)) if found else -1, name)


def get_runs(kind, force_refresh=False):
    """Directories under the rollout root that hold dumps of this kind.

    The dump path is a user-set template, so any directory holding ``.pt`` files
    counts as a run, not only ``log_rollout/<experiment>/rollout_data/``.
    """
    now = time.time()
    if force_refresh:
        _run_cache.clear()
    entry = _run_cache.get(kind)
    if entry is not None and now - entry['ts'] < _RUN_CACHE_TTL_SECONDS:
        return entry['runs']

    runs = []
    for dirpath, _dirs, names in os.walk(_ROLLOUT_ROOT):
        # train_data dumps have a different schema and get their own /critic tab.
        if os.path.basename(dirpath) == slime_critic_viewer.TRAIN_DATA_DIR:
            continue
        if any(n.endswith(DUMP_FILE_EXTENSION) and _is_kind(n, kind) for n in names):
            runs.append(os.path.relpath(dirpath, _ROLLOUT_ROOT))
    runs.sort()

    _run_cache[kind] = {'runs': runs, 'ts': now}
    return runs


def resolve_run_dir(run):
    """Absolute path of ``run`` under the rollout root, or None.

    ``run`` arrives from a query parameter, so a traversing name is rejected.
    """
    if not run:
        return None
    root = os.path.realpath(_ROLLOUT_ROOT)
    path = os.path.realpath(os.path.join(root, run))
    if path != root and not path.startswith(root + os.sep):
        return None
    return path if os.path.isdir(path) else None


def get_dumps(kind, run):
    """The dump file names of one run, ordered by rollout id."""
    run_dir = resolve_run_dir(run)
    if run_dir is None:
        return []
    names = [n for n in os.listdir(run_dir)
             if n.endswith(DUMP_FILE_EXTENSION) and _is_kind(n, kind)]
    return sorted(names, key=_rollout_sort_key)


def load_dump(path):
    """Read one dump, using an mtime-validated cache.

    A dump is a whole batch of trajectories with their token ids, so only a couple
    are held at once — enough to page through one rollout without re-reading it.
    """
    try:
        mtime = os.path.getmtime(path)
    except OSError:
        return None

    cached = _dump_cache.get(path)
    if cached and cached['mtime'] == mtime:
        cached['ts'] = time.time()
        return cached

    try:
        import torch  # imported here so the app still starts without it
    except ImportError as e:
        raise RuntimeError('torch is required to read rollout dumps: ' + str(e)) from e

    try:
        blob = torch.load(path, weights_only=False)
    except (OSError, RuntimeError, EOFError, ValueError) as e:
        print(f'Error reading rollout dump {path}: {e}')
        return None

    entry = {'mtime': mtime, 'rollout_id': blob.get('rollout_id'),
             'samples': blob.get('samples') or [], 'ts': time.time()}
    _dump_cache[path] = entry
    if len(_dump_cache) > _MAX_DUMP_CACHE_SIZE:
        oldest = min(_dump_cache, key=lambda k: _dump_cache[k]['ts'])
        _dump_cache.pop(oldest, None)
    return entry


# ---------- Shared helpers ----------
def _pill(cls, icon, text):
    """One header pill, described server-side so the template stays shared."""
    return {'cls': cls, 'icon': icon, 'text': text}


def _extra_block(kind, icon, label, content, collapsed=True, position='after'):
    """A non-message block rendered alongside a trajectory (reward, state, stats)."""
    return {'kind': kind, 'icon': icon, 'label': label, 'content': content,
            'collapsed': collapsed, 'position': position}


def _truncate(text, limit=400):
    """Shorten a preview string on a word boundary where possible."""
    text = ' '.join((text or '').split())
    return text if len(text) <= limit else text[:limit].rsplit(' ', 1)[0] + ' …'


def _pretty(value):
    """A value as indented JSON, whatever shape it arrived in."""
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except (TypeError, ValueError):
            return value
    try:
        return json.dumps(value, ensure_ascii=False, indent=2, default=str)
    except (TypeError, ValueError):
        return str(value)


def _human_size(n_bytes):
    """Byte count as a short human-readable string."""
    size = float(n_bytes)
    for unit in ('B', 'KB', 'MB', 'GB'):
        if size < 1024 or unit == 'GB':
            return f'{size:.0f} {unit}' if unit == 'B' else f'{size:.1f} {unit}'
        size /= 1024


def _text_of(message):
    """A message's content as a string, whatever shape it arrived in."""
    content = message.get('content')
    if isinstance(content, str):
        return content
    if content is None:
        return ''
    return json.dumps(content, ensure_ascii=False)


def sample_reward(sample):
    """``sample.reward`` as a dict; our custom rm returns one, slime allows a float."""
    reward = sample.get('reward')
    if isinstance(reward, dict):
        return {k: v for k, v in reward.items()}
    return {'score': float(reward or 0.0)}


def sample_stats(sample):
    """The per-trajectory counters, defaulted so a missing dump key reads as zero."""
    metadata = sample.get('metadata') or {}
    stats = metadata.get('rollout_stats') or {}
    return {key: float(stats.get(key, 0) or 0) for key, _label in STAT_KEYS}


def sample_group(sample, position, group_size):
    """Group id for GRPO siblings, falling back to positional chunks."""
    group = sample.get('group_index')
    if group is not None:
        return int(group)
    return position // max(1, group_size)


def _mask_runs(loss_mask, response_length):
    """The loss mask as alternating ``(trainable, length)`` runs, for the ribbon.

    A trajectory alternates generated tokens (trainable) with tool observations
    (masked), so the run lengths are the shape of the episode.
    """
    if not loss_mask:
        return [{'trainable': True, 'length': int(response_length or 0)}] if response_length else []
    runs, current, length = [], int(bool(loss_mask[0])), 0
    for flag in loss_mask:
        flag = int(bool(flag))
        if flag == current:
            length += 1
        else:
            runs.append({'trainable': bool(current), 'length': length})
            current, length = flag, 1
    runs.append({'trainable': bool(current), 'length': length})
    return runs


# ---------- Per-sample summaries ----------
def validate_sample(sample, reward, stats):
    """Failure modes of the rollout, each a reason the reward means less than it says."""
    warnings = []
    metadata = sample.get('metadata') or {}
    status = str(sample.get('status', ''))

    if reason := metadata.get('failure_reason'):
        warnings.append(f'rollout failed: {reason}')
    if status == 'truncated':
        warnings.append('truncated — the trajectory ran out of response or context budget')
    elif status == 'aborted':
        warnings.append('aborted — generation was stopped before the trajectory finished')
    if sample.get('remove_sample'):
        warnings.append('removed from training — this sample carries no gradient')

    if not metadata.get('rollout_state'):
        warnings.append('no rollout_state — the grade function scored the trace alone')
    if float(reward.get('grader_error', 0.0)):
        warnings.append('grade function crashed on this rollout — scored 0')
    elif not float(reward.get('graded', 0.0)) and metadata.get('grade_fcn'):
        warnings.append('grade function present but the reward is not marked graded')
    if stats['num_parse_failures']:
        warnings.append(f"{stats['num_parse_failures']:.0f} malformed tool call(s)")
    if stats['num_hallucinated_tool_responses']:
        warnings.append(f"{stats['num_hallucinated_tool_responses']:.0f} hallucinated tool response(s)")
    if stats['num_content_after_tool_call']:
        warnings.append(f"{stats['num_content_after_tool_call']:.0f} turn(s) with prose after a tool call")
    if not stats['num_tool_calls']:
        warnings.append('no tool call was ever issued')
    return warnings


def summarize_sample(sample, position, group_size):
    """Compact header for one trajectory — everything the outline needs, no bodies."""
    reward = sample_reward(sample)
    stats = sample_stats(sample)
    metadata = sample.get('metadata') or {}
    score = float(reward.get('score', 0.0) or 0.0)
    success = float(reward.get('success', 0.0) or 0.0) > 0
    penalty = float(reward.get('penalty', 0.0) or 0.0)
    status = str(sample.get('status', 'unknown'))

    response_length = int(sample.get('response_length') or 0)
    loss_mask = sample.get('loss_mask') or []
    trainable = int(sum(loss_mask)) if loss_mask else response_length
    prompt_length = max(0, len(sample.get('tokens') or []) - response_length)

    score_cls = 'pill-ok' if score >= 0.999 else ('pill-mode' if score > 0 else 'pill-bad')
    status_cls = {'completed': 'pill-ok', 'truncated': 'pill-warn',
                  'aborted': 'pill-bad', 'failed': 'pill-bad'}.get(status, 'pill-muted')

    pills = [_pill(score_cls, 'fa-star', f'score {score:.3f}')]
    if success:
        pills.append(_pill('pill-ok', 'fa-flag-checkered', 'success'))
    if penalty:
        pills.append(_pill('pill-warn', 'fa-scale-unbalanced', f'penalty {penalty:.2f}'))
    pills.append(_pill(status_cls, 'fa-circle-half-stroke', status))
    if sample.get('remove_sample'):
        pills.append(_pill('pill-bad', 'fa-ban', 'removed'))
    pills.append(_pill('pill-muted', 'fa-layer-group', f'group {sample_group(sample, position, group_size)}'))
    pills.append(_pill('pill-env', 'fa-screwdriver-wrench', f"{stats['num_tool_calls']:.0f} calls"))
    if float(reward.get('grader_error', 0.0)):
        pills.append(_pill('pill-bad', 'fa-bug', 'grader crashed'))
    elif not float(reward.get('graded', 0.0)):
        pills.append(_pill('pill-muted', 'fa-scale-balanced', 'rule reward'))

    query = ''
    prompt = sample.get('prompt')
    if isinstance(prompt, list):
        user = next((m for m in reversed(prompt) if m.get('role') == 'user'), None)
        query = _text_of(user) if user else ''
    elif isinstance(prompt, str):
        query = prompt[-800:]

    return {
        'index': position,
        'sample_index': sample.get('index'),
        'group': sample_group(sample, position, group_size),
        'score': score,
        'success': 1.0 if success else 0.0,
        'penalty': penalty,
        'graded': float(reward.get('graded', 0.0) or 0.0),
        'status': status,
        'removed': 1 if sample.get('remove_sample') else 0,
        'response_length': response_length,
        'trainable_tokens': trainable,
        'prompt_length': prompt_length,
        'has_state': 1 if metadata.get('rollout_state') else 0,
        **{key: stats[key] for key, _label in STAT_KEYS},
        'headline': (f"{stats['num_turns']:.0f} turns · {stats['num_tool_calls']:.0f} tool calls · "
                     f'{prompt_length:,} input + {response_length:,} response tokens '
                     f'({trainable:,} trainable)'),
        'pills': pills,
        'query': _truncate(query),
        'warnings': validate_sample(sample, reward, stats),
    }


def normalize_sample(sample, position, group_size):
    """Full render payload for one trajectory: the prompt, the episode, the reward.

    The response is segmented back into turns with the same parser the reward
    function grades with, so a call missing here was missing for the grader too.
    """
    from src.tools.tool_parser import get_tool_parser

    metadata = sample.get('metadata') or {}
    messages = []

    def add(kind, content, role=None, label=None, history=False):
        messages.append({'index': len(messages), 'role': role or kind, 'kind': kind,
                         'label': label, 'content': content, 'loss': None, 'history': history})

    # The prompt is frozen history. The one part worth leaving on screen is the task,
    # the last user turn — anything earlier is seeded conversation and hides with it.
    prompt = sample.get('prompt')
    if isinstance(prompt, list):
        task_at = max((i for i, m in enumerate(prompt) if m.get('role') == 'user'), default=-1)
        for at, message in enumerate(prompt):
            role = message.get('role', '')
            add(role if role in ('system', 'user', 'assistant') else 'tool_response',
                _text_of(message), history=(at != task_at))
    elif isinstance(prompt, str) and prompt.strip():
        add('system', prompt, label='rendered prompt', history=True)

    response = sample.get('response') or ''
    try:
        trajectory = get_tool_parser(TOOL_FORMAT).reconstruct_trajectory(response)
    except (ValueError, AttributeError):
        trajectory = []
    if trajectory:
        for turn in trajectory:
            if turn.get('role') == 'assistant':
                text = turn.get('content') or ''
                if think := _THINK_RE.search(text):
                    add('reasoning', think.group(1).strip())
                    text = _THINK_RE.sub('', text).strip()
                if text:
                    add('assistant', text)
                for call in turn.get('tools') or []:
                    add('tool_call', _pretty(call), label=call.get('name'))
            else:
                for response_item in turn.get('tools') or []:
                    add('tool_response', response_item.get('result', ''),
                        label=response_item.get('name'))
    elif response:
        add('assistant', response)

    reward = sample_reward(sample)
    stats = sample_stats(sample)
    extras = [
        _extra_block('gold', 'fa-star', 'Reward', _pretty(reward), collapsed=False),
        _extra_block('tools', 'fa-chart-simple', 'Rollout Stats', _pretty(stats)),
    ]
    if raw_response := response:
        extras.append(_extra_block('grade', 'fa-file-lines',
                                   f'Raw Response ({_human_size(len(raw_response))})', raw_response))
    state = metadata.get('rollout_state') or {}
    keys = ', '.join(state) if isinstance(state, dict) else ''
    extras.append(_extra_block('state', 'fa-database',
                               f'Final State{": " + keys if keys else " (empty)"}', _pretty(state)))
    if label := sample.get('label'):
        extras.append(_extra_block('gold', 'fa-bullseye', 'Gold Tool Calls', _pretty(label)))
    if grade_fcn := metadata.get('grade_fcn'):
        extras.append(_extra_block('grade', 'fa-scale-balanced', 'Grade Function', grade_fcn))

    return {
        'index': position,
        'messages': messages,
        'extras': extras,
        'mask_runs': _mask_runs(sample.get('loss_mask'), sample.get('response_length')),
        'summary': summarize_sample(sample, position, group_size),
    }


# ---------- Statistics ----------
STATS_COLUMNS = [
    {'key': 'n_samples', 'label': 'Samples', 'fmt': 'int',
     'tip': 'The number of trajectories in scope. One sample is one rollout of one prompt; a prompt is rolled out n_samples_per_prompt times.'},
    {'key': 'avg_score', 'label': 'Avg score', 'fmt': 'avg',
     'tip': 'The mean raw reward, before group normalization. It includes the success bonus and has the length/format penalty already subtracted, and is clamped at zero.'},
    {'key': 'std_score', 'label': 'Score std', 'fmt': 'avg',
     'tip': 'The spread of raw rewards across all samples in scope. Not what GRPO uses — the advantage comes from the spread within each group, reported separately.'},
    {'key': 'avg_penalty', 'label': 'Avg penalty', 'fmt': 'avg',
     'tip': 'The mean penalty subtracted before the score was clamped: 0.05 per surplus tool call beyond the gold count (past a tolerance of 2) and 0.05 per malformed call, each capped at 0.5. It is a positive magnitude that was taken away, so rising here means scores are being eaten by verbosity or bad syntax rather than by the task.'},
    {'key': 'penalized_pct', 'label': 'Penalized %', 'fmt': 'pct',
     'tip': 'The share of trajectories carrying any penalty at all. Read it beside the average: a small mean spread over many samples is ordinary overshoot, while the same mean concentrated in a few is a handful of runaway episodes.'},
    {'key': 'success_pct', 'label': 'Success %', 'fmt': 'pct',
     'tip': 'The share of trajectories the grade function marked successful: every constraint held and every core subgoal passed. Secondary subgoals affect reward only.'},
    {'key': 'zero_pct', 'label': 'Zero %', 'fmt': 'pct',
     'tip': 'The share scoring exactly zero. A zero conflates three cases — a violated constraint, no subgoal passed, or the grader itself erroring — so it is a rate to watch, not a diagnosis.'},
    {'key': 'group_std', 'label': 'Group std', 'fmt': 'avg',
     'tip': 'The mean within-group spread of scores. This is the signal GRPO actually learns from, so it matters more than the overall std beside it.'},
    {'key': 'removed_pct', 'label': 'Removed %', 'fmt': 'pct',
     'tip': 'The share marked remove_sample — rollouts that failed outright and are masked out of the loss.'},
    {'key': 'truncated_pct', 'label': 'Truncated %', 'fmt': 'pct',
     'tip': 'The share that ran out of budget mid-episode, hitting --rollout-max-response-len or --rollout-max-context-len. The trace is cut wherever it stood, so its reward grades an unfinished task and reads low for a reason the policy cannot fix by acting better.'},
    {'key': 'aborted_pct', 'label': 'Aborted %', 'fmt': 'pct',
     'tip': 'The share stopped from outside rather than by the model: generation was cancelled before the trajectory finished, which happens when the rollout batch is already full or the engine is reclaimed for a weight update. Their rewards say nothing about the policy.'},
    {'key': 'avg_turns', 'label': 'Avg turns', 'fmt': 'avg',
     'tip': 'The mean number of assistant turns per trajectory.'},
    {'key': 'avg_calls', 'label': 'Avg calls', 'fmt': 'avg',
     'tip': 'The mean number of tool calls per trajectory, counting parallel calls individually.'},
    {'key': 'parse_fail_pct', 'label': 'Parse fail %', 'fmt': 'pct',
     'tip': 'The share of trajectories containing at least one malformed tool call. With stop_on_malformed_tool_calls the first one ends the episode.'},
    {'key': 'avg_prompt', 'label': 'Avg input', 'fmt': 'int',
     'tip': 'The mean prompt length in tokens: the system block with every tool schema the sample\'s envs resolved to, plus the user query. It is the same for each sibling in a group and is fixed for the whole episode — the context beyond it is the response.'},
    {'key': 'avg_response', 'label': 'Avg response', 'fmt': 'int',
     'tip': 'The mean response length in tokens, observations and reasoning included. The budget it spends is the trainable part alone, so compare the trainable share against --rollout-max-response-len; input + response is the peak context.'},
    {'key': 'trainable_pct', 'label': 'Trainable %', 'fmt': 'pct',
     'tip': 'The share of response tokens carrying loss. The remainder is tool output fed back into the context, which is masked out.'},
    {'key': 'n_with_warnings', 'label': 'Warnings', 'fmt': 'int',
     'tip': 'The number of trajectories with at least one flag: truncated, aborted, removed, malformed calls, a hallucinated tool response, or no environment state.'},
]


def aggregate_samples(summaries):
    """Roll up sample summaries into one scope's statistics.

    Consumes summaries lazily, so one function serves a page, a rollout and a run.
    """
    scores, lengths, trainable, prompts, groups = [], [], [], [], {}
    penalties = []
    totals = Counter()
    n = warnings = 0

    for summary in summaries:
        n += 1
        scores.append(summary['score'])
        lengths.append(summary['response_length'])
        trainable.append(summary['trainable_tokens'])
        prompts.append(summary['prompt_length'])
        penalties.append(summary.get('penalty', 0.0) or 0.0)
        groups.setdefault(summary['group'], []).append(summary['score'])
        totals['success'] += 1 if summary['success'] else 0
        totals['zero'] += 1 if summary['score'] <= 0 else 0
        totals['removed'] += summary['removed']
        totals['truncated'] += 1 if summary['status'] == 'truncated' else 0
        totals['aborted'] += 1 if summary['status'] == 'aborted' else 0
        totals['turns'] += summary['num_turns']
        totals['calls'] += summary['num_tool_calls']
        totals['parse_fail'] += 1 if summary['num_parse_failures'] else 0
        totals['no_state'] += 0 if summary['has_state'] else 1
        warnings += 1 if summary['warnings'] else 0

    if not n:
        return {}
    group_stds = [statistics.pstdev(v) if len(v) > 1 else 0.0 for v in groups.values()]
    return {
        'n_samples': n,
        'n_groups': len(groups),
        'avg_score': statistics.fmean(scores),
        'std_score': statistics.pstdev(scores) if n > 1 else 0.0,
        'min_score': min(scores),
        'max_score': max(scores),
        'avg_penalty': statistics.fmean(penalties),
        'penalized_pct': 100.0 * sum(1 for p in penalties if p) / n,
        'success_pct': 100.0 * totals['success'] / n,
        'zero_pct': 100.0 * totals['zero'] / n,
        'removed_pct': 100.0 * totals['removed'] / n,
        'truncated_pct': 100.0 * totals['truncated'] / n,
        'aborted_pct': 100.0 * totals['aborted'] / n,
        'group_std': statistics.fmean(group_stds) if group_stds else 0.0,
        'avg_turns': totals['turns'] / n,
        'avg_calls': totals['calls'] / n,
        'parse_fail_pct': 100.0 * totals['parse_fail'] / n,
        'no_state_pct': 100.0 * totals['no_state'] / n,
        'avg_prompt': statistics.fmean(prompts),
        'max_prompt': max(prompts),
        'avg_response': statistics.fmean(lengths),
        'max_response': max(lengths),
        # The high-water mark of one sequence, which is what the context budget caps.
        'max_context': max(p + r for p, r in zip(prompts, lengths)),
        'trainable_pct': 100.0 * sum(trainable) / sum(lengths) if sum(lengths) else 0.0,
        'n_with_warnings': warnings,
    }


def _sidecar_path(path):
    """Where the summaries of one dump are kept on disk, beside the run's dumps."""
    return os.path.join(os.path.dirname(path), _SIDECAR_DIR, os.path.basename(path) + '.json')


def _read_summary_sidecar(path, mtime, group_size):
    """A dump's summaries from disk, if they match the file as it is now."""
    if not _DISK_CACHE:
        return None
    try:
        with open(_sidecar_path(path), encoding='utf-8') as f:
            payload = json.load(f)
    except (OSError, ValueError):
        return None
    if (payload.get('mtime') != mtime or payload.get('group_size') != group_size
            or payload.get('schema') != _SUMMARY_SCHEMA):
        return None
    return payload


def _write_summary_sidecar(path, payload):
    """Persist one dump's summaries; best-effort, a read-only mount just skips it."""
    if not _DISK_CACHE:
        return
    sidecar = _sidecar_path(path)
    try:
        os.makedirs(os.path.dirname(sidecar), exist_ok=True)
        with open(sidecar, 'w', encoding='utf-8') as f:
            json.dump({k: v for k, v in payload.items() if k != 'ts'}, f, ensure_ascii=False)
    except (OSError, TypeError, ValueError):
        pass


def _forget_summaries(path):
    """Drop one dump's cached summaries, memory and sidecar both."""
    _summary_cache.pop(path, None)
    try:
        os.remove(_sidecar_path(path))
    except OSError:
        pass


def summarize_dump(path, group_size):
    """Every sample summary of one dump, in file order.

    The torch.load happens only the first time a given dump is summarized.
    """
    try:
        mtime = os.path.getmtime(path)
    except OSError:
        return None, []

    cached = _summary_cache.get(path)
    if cached and cached['mtime'] == mtime and cached['group_size'] == group_size:
        cached['ts'] = time.time()
        return cached, cached['summaries']

    payload = _read_summary_sidecar(path, mtime, group_size)
    if payload is None:
        entry = load_dump(path)
        if entry is None:
            return None, []
        payload = {
            'schema': _SUMMARY_SCHEMA,
            'mtime': mtime,
            'group_size': group_size,
            'rollout_id': entry['rollout_id'],
            'summaries': [summarize_sample(s, i, group_size) for i, s in enumerate(entry['samples'])],
        }
        _write_summary_sidecar(path, payload)

    payload['ts'] = time.time()
    _summary_cache[path] = payload
    while len(_summary_cache) > _MAX_SUMMARY_CACHE_SIZE:
        oldest = min(_summary_cache, key=lambda k: _summary_cache[k]['ts'])
        _summary_cache.pop(oldest, None)
    return payload, payload['summaries']


def _run_signature(run_dir, names):
    """Cache key for a whole-run rollup: the dumps present and their mtimes."""
    stamps = []
    for name in names:
        try:
            stamps.append((name, os.path.getmtime(os.path.join(run_dir, name))))
        except OSError:
            stamps.append((name, 0))
    return tuple(stamps)


def compute_run_rollup(kind, run, group_size):
    """Whole-run statistics and the per-rollout trend series.

    Both come from the same pass over every dump, so they are computed together
    and cached against the run's file mtimes.
    """
    run_dir = resolve_run_dir(run)
    names = get_dumps(kind, run)
    if run_dir is None or not names:
        return None

    signature = _run_signature(run_dir, names)
    cached = _rollup_cache.get((kind, run))
    if cached and cached['sig'] == signature and cached['payload']['group_size'] == group_size:
        return cached['payload']

    started = time.time()
    series, every = [], []
    for name in names:
        entry, summaries = summarize_dump(os.path.join(run_dir, name), group_size)
        if entry is None:
            continue
        stats = aggregate_samples(summaries)
        if not stats:
            continue
        # The positional fallback (eval dumps carry no group_index) restarts its
        # ids per dump, so run-level groups are keyed by dump to keep them apart.
        every.extend({**summary, 'group': f"{name}:{summary['group']}"} for summary in summaries)
        series.append({'rollout_id': entry['rollout_id'], 'file': name, **stats})

    payload = {
        'group_size': group_size,
        'series': series,
        'stats': aggregate_samples(every),
        'n_dumps': len(series),
        'elapsed': round(time.time() - started, 2),
    }
    _rollup_cache[(kind, run)] = {'sig': signature, 'payload': payload}
    while len(_rollup_cache) > _MAX_ROLLUP_CACHE_SIZE:
        _rollup_cache.pop(next(iter(_rollup_cache)))
    return payload


# ---------- Page assembly ----------
def _order_and_filter(summaries, sort, row_filter):
    """Apply the sort and filter selects, keeping the original positions intact."""
    kept = summaries
    if row_filter == 'success':
        kept = [s for s in kept if s['success']]
    elif row_filter == 'zero':
        kept = [s for s in kept if s['score'] <= 0]
    elif row_filter == 'removed':
        kept = [s for s in kept if s['removed']]
    elif row_filter == 'problem':
        kept = [s for s in kept if s['status'] in ('failed', 'truncated', 'aborted')]
    elif row_filter == 'warn':
        kept = [s for s in kept if s['warnings']]

    if sort == 'score_desc':
        kept = sorted(kept, key=lambda s: -s['score'])
    elif sort == 'score_asc':
        kept = sorted(kept, key=lambda s: s['score'])
    elif sort == 'length_desc':
        kept = sorted(kept, key=lambda s: -s['response_length'])
    return kept


def build_dump_meta(path, name, rollout_id, n_samples, n_groups):
    """Header facts for the selected dump."""
    try:
        size = os.path.getsize(path)
        mtime = os.path.getmtime(path)
    except OSError:
        size, mtime = 0, 0
    return {
        'name': name,
        'rollout_id': rollout_id,
        # The stats table indexes its rows by step, so it wants the bare number.
        'label': str(rollout_id) if rollout_id is not None else name[:-len(DUMP_FILE_EXTENSION)],
        'size': _human_size(size),
        'n_samples': n_samples,
        'n_groups': n_groups,
        'modified': time.strftime('%Y-%m-%d %H:%M', time.localtime(mtime)) if mtime else '',
    }


# ---------- Views, shared by both kind blueprints ----------
def render_index(kind):
    """One page of trajectories, as headers only; bodies load on demand."""
    meta = KINDS[kind]
    selected_run = request.args.get('run', '')
    selected_dump = request.args.get('dump', '')
    page = request.args.get('page', 1, type=int)
    per_page = request.args.get('per_page', DEFAULT_PER_PAGE, type=int)
    if per_page not in PER_PAGE_OPTIONS:
        per_page = DEFAULT_PER_PAGE
    sort = request.args.get('sort', 'index')
    row_filter = request.args.get('filter', 'all')
    group_size = request.args.get('group_size', DEFAULT_GROUP_SIZE, type=int) or DEFAULT_GROUP_SIZE
    focus_row = request.args.get('row', type=int)
    force_refresh = request.args.get('force_refresh', 'false').lower() == 'true'
    if sort not in SORTS:
        sort = 'index'
    if row_filter not in FILTERS:
        row_filter = 'all'

    runs = get_runs(kind, force_refresh=force_refresh)
    if selected_run not in runs:
        selected_run = runs[0] if runs else None
    dumps = get_dumps(kind, selected_run) if selected_run else []
    if selected_dump not in dumps:
        # A run is watched while it grows, so default to its latest step.
        selected_dump = dumps[-1] if dumps else None

    rows, page_stats, dump_stats, dump_meta = [], {}, {}, None
    scores, total_rows, total_pages, load_error = [], 0, 0, None

    run_dir = resolve_run_dir(selected_run) if selected_run else None
    path = os.path.join(run_dir, selected_dump) if run_dir and selected_dump else None
    if path:
        if force_refresh:
            _dump_cache.pop(path, None)
            _rollup_cache.pop((kind, selected_run), None)
            _forget_summaries(path)
        try:
            entry, summaries = summarize_dump(path, group_size)
        except RuntimeError as e:          # torch missing
            entry, summaries, load_error = None, [], str(e)

        if entry is None and load_error is None:
            load_error = f'Dump "{selected_dump}" could not be read.'
        elif entry is not None:
            dump_stats = aggregate_samples(summaries)
            scores = [s['score'] for s in summaries]
            kept = _order_and_filter(summaries, sort, row_filter)
            total_rows = len(kept)
            total_pages = max(1, (total_rows + per_page - 1) // per_page)

            if focus_row is not None:
                position = next((i for i, s in enumerate(kept) if s['index'] == focus_row), None)
                if position is not None:
                    page = position // per_page + 1
            page = max(1, min(page, total_pages))

            start = (page - 1) * per_page
            rows = kept[start:start + per_page]
            page_stats = aggregate_samples(rows)
            dump_meta = build_dump_meta(path, selected_dump, entry['rollout_id'],
                                        len(summaries), dump_stats.get('n_groups', 0))

    return render_template('slime_rollout_viewer.html',
                           kinds=list(KINDS.values()),
                           selected_kind=kind,
                           kind_meta=meta,
                           runs=runs,
                           selected_run=selected_run,
                           dumps=dumps,
                           selected_dump=selected_dump,
                           rollout_root=os.path.relpath(_ROLLOUT_ROOT, _BASE_DIR),
                           dump_meta=dump_meta,
                           rows=rows,
                           scores=scores,
                           page_stats=page_stats,
                           dump_stats=dump_stats,
                           stats_columns=STATS_COLUMNS,
                           sorts=SORTS,
                           selected_sort=sort,
                           filters=FILTERS,
                           selected_filter=row_filter,
                           group_size=group_size,
                           page=page,
                           per_page=per_page,
                           per_page_options=PER_PAGE_OPTIONS,
                           total_rows=total_rows,
                           total_pages=total_pages,
                           focus_row=focus_row,
                           load_error=load_error)


def _selected_path(kind):
    """Resolve ``?run=&dump=`` to a dump path, or an error response."""
    run_dir = resolve_run_dir(request.args.get('run', ''))
    dump = request.args.get('dump', '')
    if run_dir is None or dump not in get_dumps(kind, request.args.get('run', '')):
        return None, (jsonify({'error': 'Rollout dump not found'}), 404)
    return os.path.join(run_dir, dump), None


def render_sample_api(kind, index):
    """Return one trajectory's full render payload for lazy loading."""
    path, error = _selected_path(kind)
    if error:
        return error
    group_size = request.args.get('group_size', DEFAULT_GROUP_SIZE, type=int) or DEFAULT_GROUP_SIZE

    try:
        entry = load_dump(path)
    except RuntimeError as e:
        return jsonify({'error': str(e)}), 500
    if entry is None:
        return jsonify({'error': 'Rollout dump could not be read'}), 500
    if not 0 <= index < len(entry['samples']):
        return jsonify({'error': f'Sample {index} not found'}), 404

    try:
        payload = normalize_sample(entry['samples'][index], index, group_size)
    except (KeyError, TypeError, ValueError) as e:
        return jsonify({'error': f'Could not parse sample {index}: {e}'}), 500

    resp = jsonify({'kind': kind, **payload})
    try:
        resp.set_etag(f'{os.path.getmtime(path)}-{index}')
    except OSError:
        return resp
    resp.cache_control.no_cache = True
    return resp.make_conditional(request)


def render_run_api(kind):
    """Whole-run statistics plus the per-rollout trend series."""
    run = request.args.get('run', '')
    if resolve_run_dir(run) is None:
        return jsonify({'error': 'Run not found'}), 404
    group_size = request.args.get('group_size', DEFAULT_GROUP_SIZE, type=int) or DEFAULT_GROUP_SIZE

    try:
        payload = compute_run_rollup(kind, run, group_size)
    except RuntimeError as e:
        return jsonify({'error': str(e)}), 500
    if payload is None:
        return jsonify({'error': f'Could not roll up "{run}"'}), 500
    return jsonify({'kind': kind, 'run': run, **payload})


def render_runs_api(kind):
    """List the runs, and each one's dumps, available to one tab."""
    runs = get_runs(kind)
    return jsonify({
        'kind': kind,
        'root': os.path.relpath(_ROLLOUT_ROOT, _BASE_DIR),
        'runs': [{'run': run, 'dumps': get_dumps(kind, run)} for run in runs],
    })


def make_kind_blueprint(kind):
    """Build the blueprint for one dump kind; both tabs are the same routes."""
    bp = Blueprint(f'rollout_{kind}', __name__)

    @bp.route('/')
    def index():
        return render_index(kind)

    @bp.route('/api/sample/<int:index>')
    def sample_api(index):
        return render_sample_api(kind, index)

    @bp.route('/api/run')
    def run_api():
        return render_run_api(kind)

    @bp.route('/api/runs')
    def runs_api():
        return render_runs_api(kind)

    return bp


train_bp = make_kind_blueprint('train')
eval_bp = make_kind_blueprint('eval')


# ---------- App ----------
_GZIP_MIN_BYTES = 16 * 1024
_GZIP_MIMETYPES = ('application/json', 'text/html')


def _gzip_response(resp):
    """Gzip large HTML/JSON responses; trajectories compress ~10x."""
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
    app.register_blueprint(train_bp, url_prefix='/train')
    app.register_blueprint(eval_bp, url_prefix='/eval')
    app.config['CRITIC_ROLLOUT_ROOT'] = _ROLLOUT_ROOT
    app.register_blueprint(slime_critic_viewer.critic_bp, url_prefix='/critic')
    app.after_request(_gzip_response)

    @app.route('/')
    def home():
        return redirect(f'/{DEFAULT_KIND}/')

    return app


if __name__ == '__main__':
    create_app().run(debug=True, host='0.0.0.0', port=5004)
