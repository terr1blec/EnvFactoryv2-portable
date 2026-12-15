import asyncio
import json
import subprocess
import sys
from dataclasses import asdict, replace
from pathlib import Path

import pytest

from src.eval.task_calibration import (
    AttemptRecord, CalibrationConfig, aggregate, calibrate, identity,
    validate_endpoint, verify_served_model, vllm_request, vllm_response,
)

ROOT = Path(__file__).resolve().parents[1]


def config(**kwargs):
    return CalibrationConfig(dataset="rows.jsonl", model="local-qwen", endpoint="http://127.0.0.1:30000", **kwargs)


@pytest.mark.parametrize("url", ["https://api.openai.com", "http://example.com", "http://127.0.0.1:80?key=x", "http://x@localhost:80", "http://127.0.0.1.evil.com"])
def test_reject_remote_or_credentialed_endpoint(url):
    with pytest.raises(ValueError):
        validate_endpoint(url)


def test_vllm_requires_actual_ids_and_logprobs():
    payload = {"input_ids": [8, 9], "sampling_params": config().sampling()}
    request = vllm_request(payload, "local")
    assert request["prompt"] == [8, 9] and request["return_tokens_as_token_ids"]
    assert request["logprobs"] == 1 and request["repetition_penalty"] == 1
    assert request["skip_special_tokens"] is False
    response = {"choices": [{"text": "ok", "finish_reason": "stop", "logprobs": {
        "tokens": ["token_id:8", "token_id:9"], "token_logprobs": [-.2, -.4]}}]}
    converted = vllm_response(response)
    assert converted["meta_info"]["output_token_logprobs"] == [[-.2, 8, None], [-.4, 9, None]]
    response["choices"][0]["logprobs"]["tokens"] = ["o", "k"]
    with pytest.raises(ValueError, match="retokenization is forbidden"):
        vllm_response(response)


def test_infrastructure_never_counts_as_policy_zero():
    row = {"id": "task:p1", "metadata": {"phase_id": "p1"}, "label": {"ground_truth": "[]"}}
    good = AttemptRecord("run", 0, "task:p1", identity(row), 0, "policy", None, {"score": 1.3, "success": 1}, {})
    bad = replace(good, repetition=1, outcome="infrastructure_error", failure="timeout", reward={})
    summary = aggregate([row], [good, bad], 2)
    stage = summary["stages"][0]
    assert stage["success_rate"] is None
    assert stage["valid_success_rate_diagnostic"] == 1
    assert stage["valid"] == 1 and stage["completed"] == 2
    assert stage["failure_histogram"] == {"timeout": 1}
    assert summary["groups"]["phase"]["p1"]["success_rate"] is None
    assert summary["distribution"]["unknown_stages"] == 1
    assert summary["student_diagnostic"]["complete_groups"] == 0
    assert summary["distribution"]["all_correct"]["percent"] is None
    complete = aggregate([row], [good, replace(good, repetition=1)], 2)
    assert complete["distribution"]["all_correct"] == {"count": 1, "percent": 100}
    mixed = aggregate([row], [good, replace(good, repetition=1, reward={"score": 0, "success": 0})], 2)
    assert mixed["distribution"]["intermediate_10_to_90"] == {"count": 1, "percent": 100}


def test_shadow_support_is_not_an_informative_group_by_itself():
    from src.eval.task_calibration import probe_metrics

    def record(rep, score):
        data = {"metadata": {"step_credit": {"status": "ok", "active": True, "relative_l1": .01,
                                             "seconds": .4, "prerequisite_gain": .02},
                             "rollout_stats": {"num_generated_tokens": rep + 10}}}
        return AttemptRecord("run", 0, "x", "sha", rep, "policy", None, {"score": score, "success": score}, data)

    stats = probe_metrics([[record(0, 0), record(1, 1)], [record(0, 1), record(1, 1)], [record(0, 1)]], 2)
    assert stats["complete_groups"] == 2 and stats["attempts"] == 4
    assert stats["all_pass"] == stats["nonflat"] == stats["supported_nonflat"] == 1
    assert stats["prerequisite_nonflat"] == 1 and stats["linked_nonflat"] == 0
    assert stats["tokens_per_pass"] == 14 and stats["tokens_p95"] == 11
    assert stats["step_statuses"] == {"ok": 4} and stats["median_supported_relative_l1"] == .01
    assert stats["planned_groups"] == 3 and stats["step_eligible"] == 4
    assert stats["supported_per_million"] == stats["nonflat_per_million"] == 1e6 / 42


def test_shadow_health_separates_expected_abstention_and_partial_telemetry():
    from src.eval.task_calibration import probe_metrics

    def record(rep, score, status):
        md = dict(rollout_stats=dict(num_generated_tokens=30))
        if status:
            md["step_credit"] = dict(status=status, seconds=.2, active=status == "ok",
                                     relative_l1=.02, link_gain=.01)
        return AttemptRecord("r", 0, "x", "d", rep, "policy", None, dict(score=score, success=0),
                             dict(metadata=md))

    reports = [record(0, 0, "zero"), record(1, 0, "hard_gate"), record(2, .5, "ok"), record(3, .1, "timeout")]
    result = probe_metrics([reports], 4)
    assert result["all_miss_nonflat"] == result["linked_nonflat"] == 1
    assert result["step_fallback"] == .25 and result["step_fallback_eligible"] == .5
    assert result["tokens_per_pass"] is None and result["step_missing"] == 0
    reports[-1] = record(3, .1, None)
    partial = probe_metrics([reports], 4)
    assert partial["step_missing"] == 1 and "supported_per_million" not in partial
    assert partial["nonflat_per_million"] == 1e6 / 120
    abstained = probe_metrics([reports[:2]], 2)
    assert abstained["step_eligible"] == 0 and abstained["step_fallback_eligible"] is None


@pytest.mark.parametrize("override", [{"row_index": -1}, {"row_index": False}, {"repetition": True},
                                       {"reward": {"score": float("nan"), "success": 0}},
                                       {"reward": {"score": 0, "success": 2}},
                                       {"reward": {"score": 0, "success": 0, "graded": 0}}])
def test_archive_does_not_accept_negative_index_aliases_or_ungraded_policy(tmp_path, override):
    from scripts.analysis.audit_student_credit import archive_records

    row = {"id": "x"}
    record = AttemptRecord("r", 0, "x", identity(row), 0, "policy", None, dict(score=0, success=0), {})
    path = tmp_path / "attempts.jsonl"
    path.write_text(json.dumps({**asdict(record), **override}) + "\n")
    with pytest.raises(ValueError):
        list(archive_records(tmp_path, "r", {"k": 2}, [row]))
    path.write_text((json.dumps(asdict(record)) + "\n") * 2)
    with pytest.raises(ValueError, match="Duplicate"):
        list(archive_records(tmp_path, "r", {"k": 2}, [row]))


def test_call_exposure_excludes_observation_reply_and_overlapping_penalties():
    from types import SimpleNamespace
    from scripts.analysis.audit_student_credit import call_exposure

    args = SimpleNamespace(reward_repetition_penalty_per_call=.02)
    events = [dict(name="get", ok=True, result={"success": False}),
              dict(name="get", ok=True, result={"id": "found"}), dict(name="final_reply")]
    positions = [(1, 6), (8, 10), (12, 14)]
    mask = [1] * 6 + [0, 0, 1, 1, 0, 0, 1, 1]
    meta = dict(malformed_tool_call_spans=[(1, 3)], repetition_tool_call_spans=[(2, 5)],
                step_credit_spans=[(8, 10, .5), (12, 14, .5)])
    assert call_exposure(args, events, positions, mask, meta) == dict(
        calls=2, failed_calls=1, call_tokens=7, failed_tokens=5,
        unpenalized_tokens=3, unpenalized_failed_tokens=1)
    args.reward_repetition_penalty_per_call = 0.
    assert call_exposure(args, events, positions, mask, meta)["unpenalized_failed_tokens"] == 3
    assert call_exposure(args, events, None, mask, {}) is None
    assert call_exposure(args, events, positions[:-1], mask, {}) is None
    with pytest.raises(ValueError, match="failed or locally"):
        call_exposure(args, events, positions, mask, {"step_credit_spans": [(1, 6, .1)]})
    with pytest.raises(ValueError, match="distinct generated"):
        call_exposure(args, events, [(1, 7), *positions[1:]], mask, {})
    with pytest.raises(ValueError, match="executed decisions"):
        call_exposure(args, events, positions, mask, {"step_credit_spans": [(1, 5, .1)]})
    with pytest.raises(ValueError, match="aligned decisions"):
        call_exposure(args, events, None, mask, meta)


def test_paired_student_report_excludes_partial_groups_and_neutral_samples():
    from scripts.analysis.audit_student_credit import group_report

    def row(tid, rep, score, *, active=True):
        step = dict(status="ok", active=active)
        proof = dict(score=score, coarse_score=0., reason="exact", apply=step, archive_score_matches=True,
                     linked_apply=dict(step, link_gain=.01))
        return dict(task_id=tid, rep=rep, run_id="run", parser="schema-v2", rollout=proof, generated=42,
                    completed=True, status="verified", success=False)

    planned = ["hit", "drift", "mean", "half", "empty", "stale"]
    receipts = [row(tid, i, i / 4, active=tid != "mean" or i == 1) for tid in planned[:-1]
                for i in range(3 if tid != "half" else 1) if tid != "empty"]
    receipts[3]["rollout"]["reason"] = "prefix_changed"
    receipts += [row("stale", i, .4) for i in range(3)]
    receipts[-1]["rollout"]["archive_score_matches"] = False

    report = group_report(planned, receipts, 3, linked=True)
    assert report["missing"] == 5 and report["excluded_groups"] == 4
    assert report["reasons"] == {"exact": 11, "archive_score_changed": 1, "prefix_changed": 1}
    counts = report["exact"]
    assert counts["exact_groups"] == counts["gained_nonflat"] == counts["all_miss_nonflat"] == 2
    assert counts["generated"] == 252
    assert counts["direct_supported_groups"] == counts["linked_supported_groups"] == 1
    assert counts["direct_protected_samples"] == counts["direct_boosted_samples"] == 1
    assert counts["read_transfer_groups"] == 1 and report["health_on_exact"]["linked"]["step_eligible"] == 6
    assert report["call_exposure"] is None
    for receipt in receipts:
        receipt["rollout"]["call_exposure"] = dict(unpenalized_tokens=23, unpenalized_failed_tokens=4)
    # One exact group lacks an alignment. Keep its reward comparison, but
    # exclude the whole group from both call exposure denominators.
    receipts[7]["rollout"]["call_exposure"] = None
    pressure = group_report(planned, receipts, 3, linked=True)
    assert pressure["exact"] == counts
    assert pressure["call_exposure"] == dict(
        aligned_groups=1, unpenalized_tokens=69, unpenalized_failed_tokens=12,
        coarse_positive_samples=0, coarse_positive_call_tokens=0, coarse_positive_failed_tokens=0,
        coarse_positive_call_mass=0., coarse_positive_failed_mass=0.,
        shaped_positive_samples=1, shaped_positive_call_tokens=23, shaped_positive_failed_tokens=4,
        shaped_positive_call_mass=5.75, shaped_positive_failed_mass=1.)
    assert group_report(planned, receipts[:2], 3, linked=False)["exact"] is None
    for wrong in ({"task_id": "other"}, {"run_id": "other"}, {"rep": False}, {"parser": "historical"}, {}):
        with pytest.raises(ValueError, match="duplicate"):
            group_report(planned, receipts + [dict(receipts[0], **wrong)], 3, linked=True)


def test_planned_overlap_does_not_turn_separate_partial_runs_into_one_exact_group():
    from scripts.analysis.audit_student_credit import planned_coverage

    runs = [dict(planned_groups=2, attempted=3, exact=dict(exact_groups=1)),
            dict(planned_groups=1, attempted=1, exact=None)]
    plans = {"a": ("input-a", 2), "b": ("input-b", 2)}
    seen = {("a", 0), ("a", 1), ("b", 0), ("b", 1)}
    assert planned_coverage(plans, seen, runs) == dict(
        unique_tasks=2, duplicate_plans=1, attempted=4, missing_unique_slots=0, exact_within_run=1)
    with pytest.raises(ValueError, match="Coverage"):
        planned_coverage(plans, seen - {("b", 0)}, runs)


def test_served_model_identity_must_match():
    import httpx
    async def check():
        for backend in ("sglang", "vllm"):
            correct = {"model_path": str(Path("local-qwen").resolve())} if backend == "sglang" else {"data": [{"id": "local-qwen"}]}
            wrong = {"model_path": "/wrong/model"} if backend == "sglang" else {"data": [{"id": "other-model"}]}
            for info in (correct, wrong):
                def respond(request):
                    assert request.url.path == ("/model_info" if backend == "sglang" else "/v1/models")
                    return httpx.Response(200, json=info)
                async with httpx.AsyncClient(transport=httpx.MockTransport(respond), trust_env=False) as client:
                    if info is correct:
                        assert await verify_served_model(config(backend=backend), client) == info
                    else:
                        with pytest.raises(ValueError, match="identity mismatch"):
                            await verify_served_model(config(backend=backend), client)
    asyncio.run(check())


def test_retry_preserves_policy_misses_and_archives_unresolved(tmp_path, monkeypatch):
    import src.eval.task_calibration as calibration

    calls = []

    async def record(cfg, runtime, row, i, rep, run):
        error = rep == 1 and len(calls) == 1
        calls.append(rep)
        return AttemptRecord(run, i, row["id"], identity(row), rep, "grader_error" if error else "policy",
                             "timeout" if error else None, {} if error else {"score": 0, "success": 0}, {})

    monkeypatch.setattr(calibration, "run_attempt", record)
    bundle = [{"id": "example"}]
    settings = config(k=2, concurrency=1)
    assert asyncio.run(calibrate(settings, bundle, tmp_path, None))["unresolved"] == 1
    log = tmp_path / "attempts.jsonl"
    before = log.read_bytes()
    with pytest.raises(ValueError, match="Retry"):
        asyncio.run(calibrate(settings, bundle, tmp_path, None, retry_unresolved=True))
    assert asyncio.run(calibrate(settings, bundle, tmp_path, None, resume=True))["unresolved"] == 1
    after = asyncio.run(calibrate(settings, bundle, tmp_path, None, resume=True, retry_unresolved=True))
    assert after["unresolved"] == 0 and calls == [0, 1, 1]
    assert after["stages"][0]["success_rate"] == 0
    assert next(tmp_path.glob("before-retry-*.jsonl")).read_bytes() == before
    assert len(log.read_text().splitlines()) == 2
    manifest = json.loads((tmp_path / "manifest.json").read_text())
    assert manifest["config"]["protocol"] == "schema-v2/record-v4/report-v1/positive-v1"
    sources = manifest["sources"]
    assert len(sources["rewards/step_credit.py"]) == 64
    monkeypatch.setattr(calibration, "calibration_sources", lambda: {**sources, "tools/tool_parser.py": "new"})
    with pytest.raises(ValueError, match="identical.*code"):
        asyncio.run(calibrate(settings, bundle, tmp_path, None, resume=True))
    assert calls == [0, 1, 1]


def test_grade_mode_is_part_of_the_student_receipt():
    from types import SimpleNamespace
    from scripts.analysis.audit_student_credit import matches_grade

    report = SimpleNamespace(error=False, success=False, reward=.4, shaped_reward=.6)
    legacy = {"grade_reward": .4, "raw_success": 0}
    assert matches_grade(report, legacy, False) and not matches_grade(report, legacy, True)
    shaped = dict(legacy, grade_reward=.6, coarse_reward=.4, shaped_reward=.6)
    assert matches_grade(report, shaped, True)
    assert not matches_grade(report, dict(shaped, coarse_reward=.1), True)


def test_recorded_runtime_never_guesses_after_observation_or_prompt_drift():
    from types import SimpleNamespace
    from scripts.analysis.audit_student_credit import RecordedRuntime

    tape = RecordedRuntime(dict(tokens=[91, 2, 3, 99, 8], response_length=4, loss_mask=[1, 1, 0, 1],
                                rollout_log_probs=[-.2, -.3, 0, -.4]),
                           SimpleNamespace(decode=lambda ids, **kw: str(ids)))

    def play(prefix):
        return asyncio.run(tape.post("", {"input_ids": prefix, "sampling_params": {"max_new_tokens": 2}}))

    with pytest.raises(AssertionError, match="prompt_changed"):
        play([92])
    assert play([91])["meta_info"]["output_token_logprobs"] == [[-.2, 2, None], [-.3, 3, None]]
    with pytest.raises(AssertionError, match="prefix_changed"):
        play([91, 2, 3, 77])
    assert tape.used == 1
    assert play([91, 2, 3, 99])["text"] == "[8]"
    with pytest.raises(AssertionError, match="extra_turn"):
        play([])


INTEGRATION = r'''
import asyncio, hashlib, json, sys
from pathlib import Path
sys.path.insert(0, str(Path.cwd() / "slime"))
from src.eval.task_calibration import CalibrationConfig, calibrate

class Tokenizer:
    eos_token = "<eos>"
    def apply_chat_template(self, messages, *, add_generation_prompt, **kwargs):
        return "".join(f"{m['role']}:{m['content']}<eos>" for m in messages) + ("assistant:" if add_generation_prompt else "")
    def __call__(self, text, **kwargs):
        result = {"input_ids": list(map(ord, text))}
        if kwargs.get("return_offsets_mapping"):
            result["offset_mapping"] = [(i, i+1) for i in range(len(text))]
        return result
    def decode(self, ids, **kwargs):
        return "".join(map(chr, ids))

class Runtime:
    tokenizer = Tokenizer()
    aborted = False
    def __init__(self, scenario):
        self.scenario, self.calls = scenario, 0
    async def post(self, url, payload, headers=None):
        self.calls += 1
        assert payload["sampling_params"]["repetition_penalty"] == 1
        if self.scenario == "transport":
            raise ConnectionError("offline")
        prompt = self.tokenizer.decode(payload["input_ids"])
        if self.scenario == "malformed":
            text = '<tool_call>broken</tool_call>'
        elif "tool:" in prompt:
            text = "Done<eos>"
        else:
            amount = -1 if self.scenario == "business" else 1
            text = '<tool_call>\n<function=desk_increment>\n<parameter=amount>\n' + str(amount) + '\n</parameter>\n</function>\n</tool_call>'
        return {"text":text, "meta_info":{"finish_reason":{"type":"stop"}, "output_token_logprobs":[[-.1,ord(c),None] for c in text]}}

async def main():
    folder, scenario = Path(sys.argv[1]), sys.argv[2]
    folder.mkdir(parents=True, exist_ok=True)
    source = b\'''from pydantic import BaseModel
from src.utils.decorator import tool
class State(BaseModel):
    count: int = 0
class Desk:
    def __init__(self, config: dict):
        self.config = State(**config)
    @tool
    def increment(self, amount: int = 1) -> dict:
        """Increment the counter.

        Args:
            amount: Amount to add.
        """
        if amount < 0:
            raise ValueError("negative amount")
        self.config.count += amount
        return {"count": self.config.count}
DATABASE_SCHEMA = [State]
TOOL_CLASS = Desk
\'''
    path = folder / "Desk.py"
    path.write_bytes(source)
    grade = 'CONSTRAINTS=[]\nSUBGOALS=[{"id":"counter","description":"Increment counter"}]\ndef evaluate(trajectory, initial_state, final_state):\n    return {"constraints":[],"subgoals":[{"id":"counter","passed":final_state["Desk"]["count"]==1,"evidence":{}}]}\n'
    if scenario == "grader":
        grade = grade.replace('return {"constraints":[]', 'raise RuntimeError("broken grader"); return {"constraints":[]')
    row = {"id":"example:p1", "prompt":[{"role":"user","content":"Increment once"}], "label":{"ground_truth":"[]"}, "metadata":{
        "phase_id":"p1", "grade_fcn":grade,
        "envs":{"Desk":{"path":str(path),"sha256":hashlib.sha256(source).hexdigest()}},
        "initial_state":{"Desk":{"count":0}}, "difficulty":{"reference_calls":1},
        "calibration_stage":{"eco":"counter"}}}
    import yaml
    settings = yaml.safe_load(Path("configs/slime/slime_config.yaml").read_text())
    settings = {k:v for k,v in settings.items() if not k.startswith("eval_") and k != "n_samples_per_eval_prompt"}
    settings["tool_manager_in_thread"] = False
    settings["reward_step_mode"] = "shadow"
    settings["reward_use_shaped"] = True
    config = CalibrationConfig(dataset="test",model="fake",endpoint="http://127.0.0.1:1",k=2,concurrency=2,
        training_settings=tuple(sorted(settings.items())))
    runtime = Runtime(scenario)
    out = folder / "out"
    summary = await calibrate(config,[row],out,runtime)
    records = [json.loads(line) for line in (out/"attempts.jsonl").read_text().splitlines()]
    if scenario in {"transport","grader"}:
        assert summary["unresolved"] == 2, summary
        assert summary["stages"][0]["success_rate"] is None
        assert all(r["outcome"] == ("infrastructure_error" if scenario=="transport" else "grader_error") for r in records)
    else:
        assert summary["unresolved"] == 0, records
        assert summary["stages"][0]["success_rate"] == (1 if scenario == "success" else 0), records
        assert all(r["sample"]["metadata"]["rollout_state"]["Desk"]["count"] == (1 if scenario=="success" else 0) for r in records)
    if scenario in {"success", "malformed", "business"}:
        category = {"success": None, "malformed": "format_failure", "business": "business_rule_failure"}[scenario]
        assert all(r["failure"] == category for r in records), records
        assert summary["stages"][0]["failure_histogram"] == ({category:2} if category else {})
    if scenario == "success":
        assert all(r["sample"]["metadata"]["executed_trajectory"] for r in records)
        assert all(r["reward"]["graded"] == 1 for r in records)
        assert all(r["sample"]["metadata"]["step_credit"]["status"] == "ok" for r in records), records
        assert all("step_credit_spans" not in r["sample"]["train_metadata"] for r in records)
        assert row["metadata"]["initial_state"] == {"Desk":{"count":0}}
    if scenario == "malformed":
        assert all(r["sample"]["metadata"]["rollout_stats"]["num_parse_failures"] == 1 for r in records)
    before = runtime.calls
    resumed = await calibrate(config,[row],out,runtime,resume=True)
    assert runtime.calls == before and resumed == summary
    from dataclasses import replace
    changed_row = json.loads(json.dumps(row))
    changed_row["id"] = "other:p1"
    for next_config, next_rows in ((replace(config,model="changed"), [row]),
                                   (replace(config,temperature=.5), [row]),
                                   (config, [changed_row])):
        try:
            await calibrate(next_config,next_rows,out,runtime,resume=True)
        except ValueError:
            pass
        else:
            raise AssertionError("Resume accepted changed model/config/dataset")
    print(json.dumps({"scenario":scenario,"valid":summary["valid"],"unresolved":summary["unresolved"]}))

asyncio.run(main())
'''.replace("b\\'''", "b'''").replace("\\'''", "'''")


@pytest.mark.parametrize("scenario", ["success", "malformed", "business", "transport", "grader"])
def test_real_training_rollout_reward_and_resume(tmp_path, scenario):
    result = subprocess.run([sys.executable, "-c", INTEGRATION, str(tmp_path), scenario], cwd=ROOT,
                            capture_output=True, text=True, timeout=90)
    assert result.returncode == 0, result.stdout + result.stderr
    assert json.loads(result.stdout.splitlines()[-1])["scenario"] == scenario
