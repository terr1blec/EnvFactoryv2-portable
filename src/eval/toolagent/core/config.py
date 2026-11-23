"""Resolve one experiment before any attempts run; never persist credentials."""
import os
import re
from pathlib import Path

import yaml
from dotenv import load_dotenv

PACKAGE_DIR = Path(__file__).resolve().parents[1]
ROOT = PACKAGE_DIR.parents[2]
CONFIG_DIR = ROOT / 'configs/eval'
OUTPUT_DIR = ROOT / 'outputs/eval'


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


def load(path, *, input_path=None, query_json_path=None, row=None, samples=None, judge_modes=None):
    load_dotenv(ROOT / '.env')
    raw = yaml.safe_load(Path(path).read_text())
    query_defaults = raw.pop('query_defaults', {})
    if query_json_path is not None:
        raw.update(query_defaults)
    if input_path is not None and query_json_path is not None:
        raise ValueError('Choose one input: RL JSONL or QueryGen JSON')
    if input_path is not None:
        raw['tasks'] = [{'rl_jsonl': str(input_path), **({'row': row} if row is not None else {})}]
    elif query_json_path is not None:
        raw['tasks'] = [{'checkpoint': str(query_json_path), 'committed_only': True}]
    if judge_modes is not None:
        raw['judge_modes'] = judge_modes
    cfg = expand(raw)
    for selection in cfg['tasks']:
        for field in ('rl_jsonl', 'checkpoint', 'environment_config'):
            if field in selection:
                selection[field] = str(ROOT / selection[field])
    if samples is not None:
        for model in cfg['solvers']:
            model['n_samples'] = samples
    runtime = cfg.setdefault('runtime', {})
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
