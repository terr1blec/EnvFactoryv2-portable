"""Resolve one experiment before any attempts run; never persist credentials."""
import os
import re
import tempfile
from pathlib import Path

import yaml
from dotenv import load_dotenv

PACKAGE_DIR = Path(__file__).resolve().parents[1]
ROOT = PACKAGE_DIR.parents[2]
CONFIG_DIR = ROOT / 'configs/eval'

# DeepSeek V4.1 Flash is evaluated at high reasoning. The gateway rejects
# "medium" outright, so a config that pins an unusable effort fails at load
# time instead of after paid requests.
REASONING_EFFORT_MODELS = ('deepseek_v41_flash',)
REASONING_EFFORT_DEFAULT = 'high'
REASONING_EFFORT_VALUES = ('low', 'high', 'xhigh', 'max')


def default_run_root():
    """Execution scratch root; canonical eval evidence stays in each task phase."""
    configured = os.environ.get('TOOLAGENT_EVAL_WORK_DIR')
    if configured:
        return Path(configured).expanduser().resolve()
    return Path(tempfile.gettempdir()) / 'toolagent-eval-runs'


def expand(value):
    if isinstance(value, dict):
        return {k: expand(v) for k, v in value.items()}
    if isinstance(value, list):
        return [expand(v) for v in value]
    if not isinstance(value, str):
        return value
    def replace(match):
        name = match[1]
        if not os.environ.get(name):
            raise ValueError(f'Missing environment variable: {name}')
        return os.environ[name]
    return re.sub(r'\$\{([^}]+)\}', replace, value)


def _as_str_list(value):
    return [str(value)] if isinstance(value, (str, Path)) else [str(item) for item in value]


def _apply_reasoning_effort(model):
    """Pin DeepSeek V4.1 Flash to a supported reasoning effort, defaulting to high."""
    if not any(marker in str(model.get('model', '')) for marker in REASONING_EFFORT_MODELS):
        return
    generation = model.setdefault('generation', {})
    extra = generation.setdefault('extra_body', {})
    if model.get('api_mode') == 'responses':
        # The Responses API names the field reasoning.effort.
        holder = extra.setdefault('reasoning', {})
        legacy_extra = extra.pop('reasoning_effort', None)
        legacy_generation = generation.pop('reasoning_effort', None)
        effort = holder.get('effort')
        if effort is None:
            effort = legacy_extra if legacy_extra is not None else legacy_generation
        effort = REASONING_EFFORT_DEFAULT if effort is None else str(effort).strip().lower()
        if effort not in REASONING_EFFORT_VALUES:
            raise ValueError(
                f"reasoning.effort must be one of {', '.join(REASONING_EFFORT_VALUES)} "
                f"for {model.get('model')}; received {effort}"
            )
        holder['effort'] = effort
        return
    legacy_generation = generation.pop('reasoning_effort', None)
    effort = extra.get('reasoning_effort', legacy_generation)
    effort = REASONING_EFFORT_DEFAULT if effort is None else str(effort).strip().lower()
    if effort not in REASONING_EFFORT_VALUES:
        raise ValueError(
            f"reasoning_effort must be one of {', '.join(REASONING_EFFORT_VALUES)} "
            f"for {model.get('model')}; received {effort}"
        )
    extra['reasoning_effort'] = effort


def load(path, *, input_path=None, query_json_path=None, task_dir_paths=None, task_roots=None,
         bind_tasks=None, require_grade=None, ignore_grade=None, row=None, samples=None, judge_modes=None,
         solver_backend=None, tool_protocol=None, output_dir=None):
    load_dotenv(ROOT / '.env')
    raw = yaml.safe_load(Path(path).read_text())
    sglang_solver = raw.pop('sglang_solver', None)
    if solver_backend == 'sglang':
        if sglang_solver is None:
            raise ValueError('This evaluation preset does not define an SGLang solver')
        raw['solvers'] = [sglang_solver]
    query_defaults = raw.pop('query_defaults', {})
    if query_json_path is not None:
        raw.update(query_defaults)
    if sum(x is not None for x in (input_path, query_json_path, task_dir_paths)) > 1:
        raise ValueError('Choose one input: RL JSONL, QueryGen JSON, or task_dir')
    if input_path is not None:
        raw['tasks'] = [{'rl_jsonl': str(input_path), **({'row': row} if row is not None else {})}]
    elif query_json_path is not None:
        raw['tasks'] = [{'checkpoint': str(query_json_path), 'committed_only': True}]
    elif task_dir_paths is not None:
        raw['tasks'] = [{'task_dir': item} for item in _as_str_list(task_dir_paths)]
    if task_roots is not None:
        raw['task_roots'] = _as_str_list(task_roots)
    for flag, value in (('bind_tasks', bind_tasks), ('require_grade', require_grade), ('ignore_grade', ignore_grade)):
        if value is not None:
            raw[flag] = bool(value)
    if judge_modes is not None:
        raw['judge_modes'] = judge_modes
    if output_dir is not None:
        raw['output_dir'] = str(output_dir)
    cfg = expand(raw)
    for selection in cfg['tasks']:
        for field in ('rl_jsonl', 'checkpoint', 'task_dir', 'environment_config'):
            if field in selection:
                selection[field] = str(ROOT / selection[field])
    if 'task_roots' in cfg:
        cfg['task_roots'] = [str(ROOT / item) for item in _as_str_list(cfg['task_roots'])]
    if cfg.get('output_dir') is not None:
        cfg['output_dir'] = str((ROOT / cfg['output_dir']).resolve())
    cfg.setdefault('bind_tasks', True)
    cfg.setdefault('require_grade', False)
    cfg.setdefault('ignore_grade', False)
    if cfg['require_grade'] and cfg['ignore_grade']:
        raise ValueError('require_grade and ignore_grade cannot both be true')
    if samples is not None:
        for model in cfg['solvers']:
            model['n_samples'] = samples
    runtime = cfg.setdefault('runtime', {})
    if tool_protocol is not None:
        runtime['tool_protocol'] = tool_protocol
    if runtime.get('tool_protocol', 'direct') not in ('direct', 'hierarchical'):
        raise ValueError('tool_protocol must be direct or hierarchical')
    if 'profile' in runtime:
        raise ValueError('ToolAgent evaluation runtime is independent; set overrides in this config instead of using a training profile')
    defaults = yaml.safe_load(Path(__file__).with_name('runtime_defaults.yaml').read_text())
    cfg['runtime'] = {**defaults, **runtime}
    cfg['runtime']['profile_overrides'] = {k: value for k, value in runtime.items()
                                           if k in defaults and value != defaults[k]}
    if not cfg.get('solvers'):
        raise ValueError('Select at least one solver')
    names = set()
    for model in cfg['solvers']:
        if not re.fullmatch(r'[a-zA-Z0-9_-]+', model['name']) or model['name'] in names:
            raise ValueError('Solver names must be unique simple path components')
        names.add(model['name'])
        model.setdefault('n_samples', cfg.get('sampling', {}).get('n_samples', 8))
        for field in ('n_samples', 'concurrency'):
            model.setdefault(field, 1)
            if not isinstance(model[field], int) or model[field] < 1:
                raise ValueError(f'{field} must be positive')
        if model['backend'] not in ('api', 'sglang'):
            raise ValueError('backend must be api or sglang')
        model.setdefault('generation', {})
        if model['backend'] == 'sglang':
            model['generation'].setdefault('skip_special_tokens', False)
            model['generation'].setdefault('spaces_between_special_tokens', False)
            model['generation']['no_stop_trim'] = True
        model.setdefault('timeout_seconds', 180)
        model.setdefault('max_request_retries', 2)
    for model in cfg['solvers'] + [cfg['judge']]:
        if 'api_key' in model or 'Authorization' in model:
            raise ValueError('Use api_key_env, never literal credentials in configs')
        model.setdefault('concurrency', 1)
        model.setdefault('max_request_retries', 2)
        model.setdefault('timeout_seconds', 180)
        if model.get('backend', 'api') == 'api':
            model.setdefault('api_mode', 'chat_completions')
            if model['api_mode'] not in ('chat_completions', 'responses'):
                raise ValueError('api_mode must be chat_completions or responses')
        _apply_reasoning_effort(model)
    from ..evaluation.prompts import JUDGE_PROMPT
    judge = cfg['judge']
    judge['prompt'] = (ROOT / judge['prompt_path']).read_text() if judge.get('prompt_path') else JUDGE_PROMPT
    cfg.setdefault('judge_modes', ['llm'])
    if not cfg['judge_modes'] or len(set(cfg['judge_modes'])) != len(cfg['judge_modes']) or any(m not in ('llm', 'grade') for m in cfg['judge_modes']):
        raise ValueError('judge_modes must select llm, grade, or both without duplicates')
    cfg.setdefault('retries', {'attempts': 0, 'judgments': 1})
    if any(not isinstance(v, int) or v < 0 for v in cfg['retries'].values()):
        raise ValueError('Retry counts must be nonnegative integers')
    if cfg['runtime']['max_tool_response_length'] < 0:
        raise ValueError('max_tool_response_length must be nonnegative; 0 means full observations')
    for key in ('max_interaction_turns', 'rollout_max_context_len', 'rollout_max_response_len'):
        if cfg['runtime'][key] <= 0:
            raise ValueError(f'{key} must be positive')
    return cfg
