"""Regression coverage for post-review Slime fix adoptions, retained-risk closures, and simplifications."""
from __future__ import annotations

import asyncio
import hashlib
import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

import httpx
import litellm
import pytest
from agents import ModelSettings

from src.analysis.ecosystem_atlas import ROOT as REPO_ROOT, snapshot as atlas_snapshot
from src.data.task_bundle import save_plan, save_status
from src.eval.toolagent.core.tasks import freeze_tasks, make_manager
from src.eval.toolagent.runtime.manager import EvaluationToolManager
from src.gen import cleanup_log_and_session
from src.gen.eco_gen.workflow_grade import _finish as finish_workflow_grade
from src.gen.eco_gen.workflow_runner import WorkflowRunner
from src.gen.grade_gen.grade import CheckSpec, GradeSpec, bind_grade_spec
from src.gen.query_gen.query import Attempt, Judge, Phase, Scenario, Task, Turn
from src.gen.query_gen.run import QueryGen, QueryGenConfig, QueryGenContext
from src.gen.task_contract import parse_task_spec, validate_evidence
from src.tools.tool_manager import ToolManager
from src.tools.tool_validation import validate_env_file
from src.utils import provenance
from src.utils.chat_template import _truncate
from src.utils.decorator import ModelOutputValidationError
from src.utils.litellm import DegenGuardLitellmModel
from src.utils.query_sample import _load_task
from src.utils.run_metadata import merge_run_metadata


MINIMAL_ENV_SOURCE = '''from pydantic import BaseModel
from src.utils.decorator import tool


class State(BaseModel):
    value: int = 1


class Env:
    def __init__(self, config: dict):
        self.config = State.model_validate(config or {})

    @tool
    def lookup(self, note: str | None = None) -> dict:
        """Read current value.

        Args:
            note: Optional note text.
        """
        return {"value": self.config.value, "note": note}


TOOL_CLASS = Env
DATABASE_SCHEMA = [State]
'''


def test_pinned_client_rejects_foreign_server_prefix_and_keeps_synthetic_mocks(tmp_path):
    alpha_path = tmp_path / "Alpha.py"
    beta_path = tmp_path / "Beta.py"
    alpha_path.write_text(MINIMAL_ENV_SOURCE, encoding="utf-8")
    beta_path.write_text(MINIMAL_ENV_SOURCE.replace("value: int = 1", "value: int = 99"), encoding="utf-8")
    reg = tmp_path / "registry.json"
    reg.write_text(json.dumps({"Alpha": {"path": str(alpha_path)}, "Beta": {"path": str(beta_path)}}), encoding="utf-8")

    for cls in (ToolManager, EvaluationToolManager):
        mgr = cls(str(reg), builtin_config_path="", check_determinism=False)
        try:
            mgr.get_or_create_client("Alpha-s1", {})
            ok = json.loads(mgr.call_tool("Alpha-s1", "alpha_lookup", {"note": "null"}))
            assert ok == {"value": 1, "note": None}

            rejected = mgr.call_tool("Alpha-s1", "beta_lookup", {})
            assert "unknown tool for environment Alpha" in rejected
            assert "alpha_lookup" in rejected
            assert "beta_lookup" not in rejected.split("Available tools:")[-1]
        finally:
            mgr.shutdown()

    # Synthetic __new__ mocks without "server" in session must remain backward-compatible.
    raw = EvaluationToolManager.__new__(EvaluationToolManager)
    raw._clients = {"client": {"tools": {"add": lambda x: [x, x + 1]}}}
    assert json.loads(raw.call_tool("client", "test_add", {"x": 2}, raise_execution_errors=True)) == [2, 3]


def test_validate_env_file_accepts_verified_in_memory_bytes_without_local_file(tmp_path, monkeypatch):
    data_root = tmp_path / "external_root"
    env_file = data_root / "envs/tools/Alpha.py"
    env_file.parent.mkdir(parents=True)
    source = MINIMAL_ENV_SOURCE.encode("utf-8")
    env_file.write_bytes(source)
    digest = hashlib.sha256(source).hexdigest()

    # Direct in-memory validation when synthetic path does not exist in CWD
    result = validate_env_file("Alpha", "nonexistent_dir/Alpha.py", check_determinism=False, source_code=source)
    assert "lookup" in result.tools

    # ToolManager source-pinned load via TOOLAGENT_ROOT outside CWD
    monkeypatch.setenv("TOOLAGENT_ROOT", str(data_root))
    reg = tmp_path / "pinned_registry.json"
    reg.write_text(json.dumps({"Alpha": {"path": "envs/tools/Alpha.py", "code_sha256": digest}}), encoding="utf-8")
    mgr = ToolManager(str(reg), builtin_config_path="", check_determinism=False)
    try:
        assert "Alpha" in mgr._servers
        assert mgr._servers["Alpha"]["path"] == str(env_file)
    finally:
        mgr.shutdown()


@pytest.mark.asyncio
@pytest.mark.parametrize("exc_factory", [
    lambda: litellm.BadRequestError(
        message='{"error":{"code":"4001","message":"unauthorized_access_rejected: reasoning_content not allowed"}}',
        model="openai/test", llm_provider="openai",
    ),
    lambda: getattr(litellm, "PermissionDeniedError", litellm.exceptions.PermissionDeniedError)(
        message='unauthorized_access_rejected: reasoning_content rejected',
        model="openai/test", llm_provider="openai",
        response=httpx.Response(403, request=httpx.Request("POST", "http://test")),
    ),
])
async def test_litellm_400_and_403_reasoning_replay_rejection_strips_and_retries(monkeypatch, exc_factory):
    calls = []

    async def fake_open(self, system_instructions, inp, settings, args, kwargs, *, traced):
        calls.append(inp)
        if len(calls) == 1:
            raise exc_factory()

        async def empty_stream():
            if False:
                yield None

        return SimpleNamespace(finish=lambda **_: None), SimpleNamespace(), empty_stream()

    monkeypatch.setattr(DegenGuardLitellmModel, "_open", fake_open)
    monkeypatch.setattr(litellm, "stream_chunk_builder", lambda _c: SimpleNamespace(
        choices=[SimpleNamespace(message=SimpleNamespace(content="ok"))],
        usage=SimpleNamespace(prompt_tokens=5, completion_tokens=2),
    ))
    model = DegenGuardLitellmModel(model="openai/test", api_key="dummy")
    history = [{"type": "reasoning", "id": "r1", "summary": []}, {"role": "user", "content": "hi"}]
    resp = await model._fetch_response("sys", history, ModelSettings(max_tokens=128))
    assert resp.choices[0].message.content == "ok"
    assert len(calls) == 2
    assert len(calls[1]) == 1 and calls[1][0]["role"] == "user"


def test_configured_run_id_and_resume_invocation_archival(tmp_path, monkeypatch):
    merge_run_metadata(tmp_path, run_id="configured-batch-1")
    save_status(tmp_path, stage="setup", outcome="running")
    save_plan(tmp_path, {"phases": [{}]})
    assert json.loads((tmp_path / "plan.json").read_text())["run_id"] == "configured-batch-1"
    assert json.loads((tmp_path / "status.json").read_text())["run_id"] == "configured-batch-1"

    monkeypatch.setattr(provenance, "_RECORDS", {})
    monkeypatch.setattr(provenance, "source_state", lambda: {
        "commit": "abc", "worktree_clean": True, "dirty_files": [], "diff_sha256": "",
        "source_provenance": {"status": "known", "require_clean": False},
    })
    merge_run_metadata(tmp_path, stage="scengen", started_at="T0",
                       reason_code="old-interrupt", stage_elapsed_seconds={"generation": 9.5})
    with provenance.recorded("querygen", record_path=tmp_path / "run.json"):
        active = json.loads((tmp_path / "run.json").read_text())
        assert "reason_code" not in active and "stage_elapsed_seconds" not in active
        assert active["attempts"][-1]["reason_code"] == "old-interrupt"
        assert active["attempts"][-1]["stage_elapsed_seconds"] == {"generation": 9.5}


def test_multi_scenario_phase_selection_and_freeze_tasks_hash_check(tmp_path, monkeypatch):
    # 1. Multi-scenario _load_task phase lookup
    bundle = tmp_path / "bundle"
    (bundle / "envs").mkdir(parents=True)
    env_bytes = MINIMAL_ENV_SOURCE.encode("utf-8")
    (bundle / "envs/Alpha.py").write_bytes(env_bytes)
    digest = hashlib.sha256(env_bytes).hexdigest()

    for p_name, idx in (("phase_0", 0), ("phase_1", 1)):
        p_dir = bundle / p_name
        p_dir.mkdir()
        (p_dir / "task.json").write_text(json.dumps({
            "task_id": "b", "previous_phase": None,
            "best_task": {"candidate_index": 0, "covered": [f"p{idx}"], "validity_status": "valid"},
        }))
        (p_dir / "state.json").write_text(json.dumps({"init_state": {"Alpha": {"value": 1}}, "final_state": {}}))
        (p_dir / "construction.json").write_text(json.dumps({"construction": {}, "candidates": []}))
        (p_dir / "task.md").write_text("Check value")
        (p_dir / "reward.py").write_text("def evaluate(t, i, f): return 1.0")

    (bundle / "lifecycle.json").write_text(json.dumps({
        "id": "multi",
        "environment_bindings": {"Alpha": {"path": "envs/Alpha.py", "source_path": "envs_verified/tools/Alpha.py", "sha256": digest}},
        "scenarios": [
            {"phases": [{"id": "p0", "status": "done", "envs": ["Alpha"]}], "turns": ["phase_0"]},
            {"phases": [{"id": "p1", "status": "done", "envs": ["Alpha"]}], "turns": ["phase_1"]},
        ],
    }))

    selected = _load_task(bundle, phase="phase_0")
    assert selected["task_selection"] == {"scenario": 0, "turn": 0}
    assert len(selected["scenarios"][0]["turns"]) == 1
    assert selected["scenarios"][1]["turns"] == []

    # 2. freeze_tasks verifies lifecycle.json sha256 and preserves source_path
    run_dir = tmp_path / "eval_run"
    task = {
        "id": "task-0000", "envs": ["Alpha"], "initial_state": {"Alpha": {"value": 1}},
        "registry_source": str(bundle / "lifecycle.json"), "private": {},
    }
    frozen = freeze_tasks([dict(task)], run_dir)[0]
    assert frozen["registry"]["Alpha"]["source_path"] == "envs_verified/tools/Alpha.py"
    mgr = make_manager(frozen, run_dir)
    try:
        assert mgr._servers["Alpha"]["source_path"] == "envs_verified/tools/Alpha.py"
    finally:
        mgr.shutdown()

    # Tamper with frozen env file -> freeze_tasks must reject
    (bundle / "envs/Alpha.py").write_bytes(env_bytes + b"\n# tampered\n")
    with pytest.raises(ValueError, match="Frozen environment hash mismatch"):
        freeze_tasks([dict(task)], tmp_path / "eval_tampered")


@pytest.mark.asyncio
async def test_querygen_and_cleanup_helper_preserve_primary_interrupts(tmp_path):
    closed = []
    dummy = SimpleNamespace(
        dump_log=AsyncMock(side_effect=OSError("disk full")),
        context_manager=SimpleNamespace(close_session=closed.append),
        logger=SimpleNamespace(logger=SimpleNamespace(exception=lambda *a, **k: None)),
    )
    with pytest.raises(asyncio.CancelledError):
        try:
            raise asyncio.CancelledError("batch timeout")
        finally:
            await cleanup_log_and_session(dummy, "sess-1", "grade")
    assert closed == ["sess-1"]

    # QueryGen.gen preserves CancelledError & SystemExit even if terminate() raises RuntimeError
    cfg = QueryGenConfig(save_folder=tmp_path / "tasks", log_folder=tmp_path / "logs")
    qgen = QueryGen.__new__(QueryGen)
    qgen.config = cfg
    qgen.batch_folder = tmp_path / "batch"
    qgen._task_folders = {}
    qgen.logger = SimpleNamespace(task_logs={}, logger=SimpleNamespace(
        info=lambda *a, **k: None, warning=lambda *a, **k: None, exception=lambda *a, **k: None,
    ))
    closed_q = []
    qgen.context_manager = SimpleNamespace(close_session=closed_q.append)
    qgen._checkpoint_manager = lambda _c: None
    qgen.use_task_folder = lambda cid, folder: qgen._task_folders.__setitem__(cid, folder)
    qgen.task_folder = lambda ctx: tmp_path / "batch"
    qgen._validate_checkpoint_replay = lambda _s: None
    qgen.terminate = AsyncMock(side_effect=RuntimeError("cleanup boom"))

    for interrupt in (asyncio.CancelledError("stop"), SystemExit(143)):
        qgen.construct = AsyncMock(side_effect=interrupt)
        ctx = QueryGenContext(config=cfg, id=f"ctx-{type(interrupt).__name__}")
        ctx.scenarios = [Scenario(phases=[Phase(id="p1", envs=["Alpha"])], state={"Alpha": {}})]
        with pytest.raises(type(interrupt)):
            await qgen.gen(context=ctx)
        assert ctx.id in closed_q


@pytest.mark.asyncio
async def test_multi_round_evolution_walks_back_to_judged_base_parent(tmp_path):
    cfg = QueryGenConfig(save_folder=tmp_path / "tasks", log_folder=tmp_path / "logs", max_task_evolve=2)
    qgen = QueryGen.__new__(QueryGen)
    qgen.config = cfg
    qgen.logger = SimpleNamespace(logger=SimpleNamespace(info=lambda *a, **k: None))
    qgen._save_qualification = lambda *a, **k: None
    committed = []
    qgen._commit_turn = AsyncMock(side_effect=lambda ctx, idx: committed.append(ctx.current_turn.best_task.candidate_index))

    base = Task(candidate_index=0, validity_status="valid",
                reference=Attempt(judge=Judge(decision=True)), construction={"evolution": {"role": "parent"}})
    child1 = Task(candidate_index=1, validity_status="valid",
                  reference=Attempt(judge=Judge(decision=True)),
                  construction={"evolution": {"role": "child", "parent": 0}})
    grandchild2 = Task(candidate_index=2, validity_status="valid",
                       reference=Attempt(judge=Judge(decision=True)),
                       construction={"evolution": {"role": "child", "parent": 1}})

    ctx = QueryGenContext(config=cfg, id="evo-walkback")
    ctx.current_turn = Turn(tasks=[base, child1, grandchild2])
    qgen.construct_task = AsyncMock(return_value=base)

    import src.gen.query_gen.evolve as evolve_mod
    original_evolve = evolve_mod.evolve
    evolve_mod.evolve = AsyncMock(return_value=grandchild2)
    try:
        async def fake_grade(_ctx, candidate):
            candidate.grade_trustworthy = (candidate.candidate_index == 0)
            candidate.grade_status = "successful" if candidate.grade_trustworthy else "failed"
            return candidate

        qgen._grade_for_commit = fake_grade
        winner = await qgen.construct(ctx)
    finally:
        evolve_mod.evolve = original_evolve

    assert winner is base
    assert winner.grade_trustworthy is True
    assert committed == [0]


def test_workflow_grade_unassessed_guard_and_runner_handles_bad_json(tmp_path):
    report = {
        "passages": {"P1": "Mandatory intake"},
        "tool_ledger": [{"id": "E1", "scenario": "S1", "member": "Alpha", "tool": "alpha_lookup",
                         "outcome": "ok", "state_changed": False}],
    }
    finish_workflow_grade(report, {
        "requirements": [{
            "requirement": "Mandatory intake", "passages": ["P1"], "optional": False,
            "status": "unassessed", "reason": "Missing fixture", "evidence": [],
        }],
    }, member_count=2)
    # Mandatory unassessed row must not be masked by a misleading joint-scenario collaboration error
    assert "errors" not in report

    with WorkflowRunner({"Alpha": MINIMAL_ENV_SOURCE.encode("utf-8")}) as runner:
        tool_obj = runner.tools[0]
        res = asyncio.run(tool_obj.on_invoke_tool(None, "{bad-json"))
        assert "error" in json.loads(res)


def test_binding_plan_refs_and_broad_grader_except_rejected():
    spec = parse_task_spec({
        "goal": "Update record", "rationale": "Grounded",
        "levers": [{"lever": "affected_set", "realization": "Filter"},
                   {"lever": "derivation", "realization": "Compute"}],
        "checks": [{"id": "c1", "intent": "Write state", "evidence_kind": "state", "mistake": "Miss write"}],
    }, authoring=True)
    with pytest.raises(ModelOutputValidationError, match=r"\$from"):
        validate_evidence({
            "c1": {
                "task_description": "Update record",
                "binding": {
                    "assertions": [{"id": "a1", "op": "rows_equal", "scope": "rows", "fields": ["id"],
                                    "expected": [{"id": {"$from": {"call": 0, "path": "/id"}}}],
                                    "sources": [{"kind": "tool", "tool": "alpha_lookup"}]}],
                    "allowed_variation": "None",
                },
            },
        }, spec, "Update record", require_bindings=True, tools={"alpha_lookup"})

    gs = GradeSpec(subgoals=[CheckSpec("c1", "Update record")])
    for bad_clause in ("except:\n        return False", "except Exception:\n        return False",
                       "except (ValueError, BaseException):\n        return False"):
        with pytest.raises(ValueError, match="Do not use bare `except:` or blanket `except Exception:`"):
            bind_grade_spec(gs, f"def evaluate(t, i, f):\n    try:\n        return True\n    {bad_clause}\n")

    narrow = bind_grade_spec(gs, "def evaluate(t, i, f):\n    try:\n        return True\n    except (KeyError, ValueError):\n        return False\n")
    assert "def evaluate" in narrow


def test_truncate_edge_cases_and_verified_ecosystem_atlas_snapshot():
    assert _truncate("abcdef", 0, "middle") == "abcdef"
    assert _truncate("abcdef", 1, "middle") == "a...(truncated)..."
    snap = atlas_snapshot(REPO_ROOT)
    assert snap["library"] == "envs_verified"
    rows = {row["name"]: row for row in snap["rows"]}
    assert len(rows) == 98
    for name in ("WarehouseRobotics", "MechanicsLab", "PuzzleArena"):
        assert rows[name]["state"] == "complete"
        assert rows[name]["verified"] is True
        assert rows[name]["workflow_passed"] is True
