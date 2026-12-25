"""One fixed judge configuration: high reasoning, full budgets, provider-checked effort."""
import json

import pytest

from src.grade import (
    DEFAULT_MAX_INPUT_CHARS,
    DEFAULT_MAX_OUTPUT_TOKENS,
    DEFAULT_REASONING_EFFORT,
    DEFAULT_TASK_GRADE_MODEL,
    REASONING_EFFORT_CHOICES,
)
from src.grade.__main__ import build_parser
from src.grade.judge import RUBRICS
from src.grade.report import _model_settings, _reasoning_effort, grade_paths
from tests.test_task_grade_scanner import _bundle, _grade_opts


def _assessed():
    return [{"id": key, "status": "passed", "reason": "Assessed public outcome", "findings": [],
             **({"tier": "high"} if key == "rl_challenge" else {})} for key in RUBRICS]


def test_cli_defaults_are_the_daily_configuration():
    args = build_parser().parse_args(["tasks"])
    assert args.reasoning_effort == DEFAULT_REASONING_EFFORT == "high"
    pro_args = build_parser().parse_args(["tasks", "--provider", "deepseek-pro"])
    assert pro_args.reasoning_effort == DEFAULT_REASONING_EFFORT == "high"
    assert args.model is None
    assert args.max_output_tokens == 131072 == DEFAULT_MAX_OUTPUT_TOKENS
    assert args.max_input_chars == 2_000_000 == DEFAULT_MAX_INPUT_CHARS
    assert set(REASONING_EFFORT_CHOICES) == {"none", "low", "medium", "high", "xhigh", "max"}


def test_task_grade_model_is_pinned_and_ignores_shared_deepseek_model(monkeypatch):
    monkeypatch.setattr("dotenv.load_dotenv", lambda: False)
    monkeypatch.setenv("DEEPSEEK_API_KEY", "fixture-key")
    monkeypatch.setenv("DEEPSEEK_MODEL", "deepseek/deepseek_v41_flash_1017_H100_64card")
    monkeypatch.delenv("TASK_GRADE_MODEL", raising=False)
    config = _model_settings("deepseek", None, "https://example.invalid/v1", None)
    assert config["model"] == DEFAULT_TASK_GRADE_MODEL == "deepseek_v41_flash_1214_B200_32card"


def test_task_grade_model_can_be_overridden_by_env_or_literal(monkeypatch):
    monkeypatch.setattr("dotenv.load_dotenv", lambda: False)
    monkeypatch.setenv("DEEPSEEK_API_KEY", "fixture-key")
    monkeypatch.setenv("TASK_GRADE_MODEL", "deepseek/deepseek_v41_flash_other")
    assert _model_settings("deepseek", None, "https://example.invalid/v1", None)["model"] == "deepseek_v41_flash_other"
    assert _model_settings("deepseek", "literal-model", "https://example.invalid/v1", None)["model"] == "literal-model"


@pytest.mark.parametrize("provider,requested,expected", [
    ("deepseek", None, None),
    ("deepseek", "none", None),
    ("deepseek", "off", None),
    ("deepseek", "high", "high"),
    ("deepseek", "xhigh", "xhigh"),
    ("deepseek", "max", "max"),
    ("deepseek", " MAX ", "max"),
    ("openai", "medium", "medium"),
])
def test_effort_is_normalized_and_unknown_providers_pass_through(provider, requested, expected):
    assert _reasoning_effort(provider, requested) == expected


def test_unknown_provider_does_not_receive_deepseek_default_effort():
    assert build_parser().parse_args(['tasks', '--provider', 'vllm']).reasoning_effort is None


@pytest.mark.parametrize("requested", ["medium", "minimal", "highest"])
@pytest.mark.parametrize("provider", ["deepseek", "deepseek-pro"])
def test_effort_the_gateway_refuses_is_rejected(provider, requested):
    with pytest.raises(ValueError, match="must be one of low, high, xhigh, max"):
        _reasoning_effort(provider, requested)


@pytest.mark.asyncio
async def test_daily_defaults_reach_the_judge(tmp_path, monkeypatch):
    root = _bundle(tmp_path / "task", phases=1)
    seen = {}

    async def judged(*args, **kwargs):
        seen.update(kwargs)
        return {"rubrics": _assessed(), "errors": {}, "confirmation": None, "usage": {}}

    monkeypatch.setattr("src.grade.report.judge_task", judged)
    await grade_paths([root], **_grade_opts(monkeypatch))
    assert seen["reasoning_effort"] == "high"
    assert seen["max_output_tokens"] == DEFAULT_MAX_OUTPUT_TOKENS
    assert seen["max_input_chars"] == DEFAULT_MAX_INPUT_CHARS
    saved = json.loads((root / "phase_0" / "grade.json").read_text(encoding="utf-8"))
    assert saved["model"] == "fixture"
    assert saved["reasoning_effort"] == "high"


@pytest.mark.asyncio
async def test_rejected_effort_fails_before_any_request(tmp_path, monkeypatch):
    root = _bundle(tmp_path / "task", phases=1)

    async def should_not_call(*args, **kwargs):
        raise AssertionError("a rejected effort must never reach the judge")

    monkeypatch.setattr("src.grade.report.judge_task", should_not_call)
    with pytest.raises(ValueError, match="reasoning_effort must be one of"):
        await grade_paths([root], reasoning_effort="medium", **_grade_opts(monkeypatch))


@pytest.mark.asyncio
async def test_effort_none_omits_the_parameter(tmp_path, monkeypatch):
    root = _bundle(tmp_path / "task", phases=1)
    seen = {}

    async def judged(*args, **kwargs):
        seen.update(kwargs)
        return {"rubrics": _assessed(), "errors": {}, "confirmation": None, "usage": {}}

    monkeypatch.setattr("src.grade.report.judge_task", judged)
    await grade_paths([root], reasoning_effort="none", **_grade_opts(monkeypatch))
    assert seen["reasoning_effort"] is None


@pytest.mark.asyncio
async def test_skip_dependencies_leaves_ancestor_grades_untouched(tmp_path, monkeypatch):
    root = _bundle(tmp_path / "task", phases=2)
    calls = []

    async def judged(*args, **kwargs):
        calls.append(1)
        return {"rubrics": _assessed(), "errors": {}, "confirmation": None, "usage": {}}

    monkeypatch.setattr("src.grade.report.judge_task", judged)
    await grade_paths([root / "phase_0"], **_grade_opts(monkeypatch))
    assert len(calls) == 1
    phase_0_grade = root / "phase_0" / "grade.json"
    assert json.loads(phase_0_grade.read_text(encoding="utf-8"))["decision"]["status"] == "passed"
    before = phase_0_grade.read_bytes()

    calls.clear()
    await grade_paths([root / "phase_1"], skip_dependencies=True, **_grade_opts(monkeypatch))
    assert len(calls) == 1
    assert phase_0_grade.read_bytes() == before
    saved = json.loads((root / "phase_1" / "grade.json").read_text(encoding="utf-8"))
    assert saved["decision"]["status"] == "passed"
    assert saved["history_review"] == []
