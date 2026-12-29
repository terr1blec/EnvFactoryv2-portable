"""DeepSeek V4.1 Flash evaluation always runs at a supported reasoning effort."""
import pytest

from src.eval.toolagent.core.config import (
    CONFIG_DIR,
    REASONING_EFFORT_DEFAULT,
    REASONING_EFFORT_VALUES,
    load,
)

TEMPLATE = """
tasks:
- rl_jsonl: /tmp/example.jsonl
sampling:
  n_samples: 8
solvers:
- name: deepseek41
  backend: api
  model: deepseek_v41_flash_1017_H100_64card
  endpoint: http://127.0.0.1:1/v1
  api_key_env: TASK_EVAL_TEST_KEY
  generation:
    temperature: 1.0
    extra_body:
      thinking:
        type: enabled
judge:
  backend: api
  model: deepseek_v41_flash_1017_H100_64card
  endpoint: http://127.0.0.1:1/v1
  api_key_env: TASK_EVAL_TEST_KEY
  generation:
    temperature: 0.0
"""


def _load_text(tmp_path, text):
    path = tmp_path / "eval.yaml"
    path.write_text(text)
    return load(path)


def test_flash_solver_and_judge_default_to_high(tmp_path):
    cfg = _load_text(tmp_path, TEMPLATE)
    assert cfg['solvers'][0]['generation']['extra_body']['reasoning_effort'] == REASONING_EFFORT_DEFAULT == 'high'
    assert cfg['judge']['generation']['extra_body']['reasoning_effort'] == 'high'
    # The preset's own thinking switch must survive alongside the effort.
    assert cfg['solvers'][0]['generation']['extra_body']['thinking'] == {'type': 'enabled'}


@pytest.mark.parametrize("effort", sorted(REASONING_EFFORT_VALUES))
def test_supported_effort_is_preserved(tmp_path, effort):
    cfg = _load_text(tmp_path, TEMPLATE.replace("        type: enabled\n",
                                                f"        type: enabled\n      reasoning_effort: {effort}\n", 1))
    assert cfg['solvers'][0]['generation']['extra_body']['reasoning_effort'] == effort


@pytest.mark.parametrize("effort", ["medium", "minimal"])
def test_effort_the_gateway_refuses_fails_at_load(tmp_path, effort):
    with pytest.raises(ValueError, match="reasoning_effort must be one of low, high, xhigh, max"):
        _load_text(tmp_path, TEMPLATE.replace("        type: enabled\n",
                                              f"        type: enabled\n      reasoning_effort: {effort}\n", 1))


def test_responses_mode_uses_the_reasoning_effort_field(tmp_path):
    text = TEMPLATE.replace("  api_key_env: TASK_EVAL_TEST_KEY\n  generation:\n    temperature: 1.0",
                            "  api_key_env: TASK_EVAL_TEST_KEY\n  api_mode: responses\n"
                            "  generation:\n    temperature: 1.0", 1)
    cfg = _load_text(tmp_path, text)
    extra = cfg['solvers'][0]['generation']['extra_body']
    assert extra['reasoning'] == {'effort': 'high'}
    assert 'reasoning_effort' not in extra


def test_responses_mode_moves_generation_effort_into_reasoning_field(tmp_path):
    text = TEMPLATE.replace(
        "  api_key_env: TASK_EVAL_TEST_KEY\n  generation:\n    temperature: 1.0",
        "  api_key_env: TASK_EVAL_TEST_KEY\n  api_mode: responses\n"
        "  generation:\n    reasoning_effort: LOW\n    temperature: 1.0",
        1,
    )
    cfg = _load_text(tmp_path, text)
    generation = cfg['solvers'][0]['generation']
    assert generation['extra_body']['reasoning'] == {'effort': 'low'}
    assert 'reasoning_effort' not in generation


def test_chat_mode_normalizes_generation_effort_and_avoids_duplicate_field(tmp_path):
    text = TEMPLATE.replace(
        "    temperature: 1.0\n",
        "    reasoning_effort: HIGH\n    temperature: 1.0\n",
        1,
    )
    cfg = _load_text(tmp_path, text)
    generation = cfg['solvers'][0]['generation']
    assert generation['extra_body']['reasoning_effort'] == 'high'
    assert 'reasoning_effort' not in generation


def test_non_flash_solver_is_left_alone(tmp_path):
    text = TEMPLATE.replace('deepseek_v41_flash_1017_H100_64card', 'Qwen3.5-9B-base-TP1')
    cfg = _load_text(tmp_path, text)
    assert 'reasoning_effort' not in cfg['solvers'][0]['generation']['extra_body']
    assert 'reasoning' not in cfg['judge']['generation'].get('extra_body', {})


def test_repo_preset_carries_the_high_effort(monkeypatch):
    monkeypatch.setenv('EVAL_DEEPSEEK_MODEL', 'deepseek_v41_flash_1017_H100_64card')
    monkeypatch.setenv('DEEPSEEK_OFFICIAL_BASE_URL', 'http://127.0.0.1:1/v1')
    monkeypatch.setenv('DEEPSEEK_OFFICIAL_API_KEY', 'unused')
    cfg = load(CONFIG_DIR / 'eval_ds41.yaml', input_path='/tmp/example.jsonl')
    assert cfg['solvers'][0]['generation']['extra_body']['reasoning_effort'] == 'high'
    assert cfg['judge']['generation']['extra_body']['reasoning_effort'] == 'high'
