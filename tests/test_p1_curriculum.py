import asyncio
from copy import deepcopy
import json
from types import SimpleNamespace

import pytest

from scripts.sft import build_teacher_sft as sft
from scripts.sft.audit_swift_loader import check_content
from scripts.sft.pair_exposure import review_holds, schedules
from scripts.sft.plan_teacher import freeze, keys, plan_wave, stable_students, write
from scripts.sft.preflight_teacher import matches_evidence
from scripts.sft.pin_legacy_menus import merge
from scripts.sft.prepare_curriculum import check, consistent_replay, prepare, recovery_suffix, rotation
from scripts.sft.audit_native_swift import call_boundaries
from scripts.sft.reweight_reasoning import verify_pair, weighted
from scripts.sft.screen_reasoning import screen
from scripts.analysis.replay_teacher_budget import allocate, cohort, forward_check, report
from src.tools.frozen_menu import MenuMismatch, enum_order, pinned_menu
from src.tools.argument_schema import reference_schema_error
from src.utils.hashing import sha256_json


def test_cold_split_minimizes_union_and_requires_unseen_names_and_sources():
    from scripts.analysis.audit_env_split import Task, compare, plan

    def task(i, names, sources):
        return Task("hard", i, frozenset(names), frozenset(sources), frozenset())

    train = {k: task(k, [k], [k]) for k in "abcde"}
    dev = {"p": task("p", "ab", "ab"), "q": task("q", "xy", "ab"),
           "r": task("r", "cd", "cd"), "s": task("s", "c", "z"),
           "t": task("t", "f", "f")}
    stats = compare(train, dev)
    assert stats["identical_source_sets"] == 0
    assert stats["all_sources_seen"] == 3 and stats["no_sources_seen"] == 2 and stats["cold"] == 1
    split = plan(train, dev, {"hard": 2}, require_seen=True)
    assert split["selected"] == ["p", "q"]
    assert split["excluded_train"] == ["a", "b"]
    assert split["after"]["cold"] == 2
    assert plan(train, dev, {"hard": 1})["selected"] == ["t"]
    with pytest.raises(ValueError, match="certified"):
        plan(train, dev, {"hard": 4}, require_seen=True)
    with pytest.raises(ValueError, match="quotas"):
        plan(train, dev, {"hard": True})


def test_env_overlap_joins_measurements_by_task_and_checks_snapshot(tmp_path):
    from scripts.analysis.audit_env_split import bundle
    from src.utils.hashing import sha256_file

    (tmp_path / "envs").mkdir()
    path = tmp_path / "envs" / "a.py"
    path.write_text("# frozen")
    envs = {"A": dict(path="envs/a.py", sha256=sha256_file(path))}
    prompts = [dict(id=t, metadata=dict(envs=envs, initial_state={"A": {"v": t}},
                                      difficulty={"level": "easy"}, input_identity={"digest": t})) for t in "ab"]
    for row in prompts:
        md = row["metadata"]
        md["input_identity"]["component_hashes"] = dict(
            opening=sha256_json(md["initial_state"]), implementations=sha256_json({"A": sha256_file(path)}))
    receipt = [dict(task_id=t, difficulty="easy", input_sha256=t) for t in "ba"]
    write(tmp_path / "prompts.jsonl", prompts)
    write(tmp_path / "receipt.jsonl", receipt)
    (tmp_path / "summary.json").write_text(json.dumps(dict(
        prompts=sha256_file(tmp_path / "prompts.jsonl"), receipt=sha256_file(tmp_path / "receipt.jsonl"), tasks=2)))
    frozen = bundle(tmp_path)
    assert frozen["a"].sources == frozen["b"].sources and frozen["a"].states != frozen["b"].states
    path.write_text("# changed")
    with pytest.raises(ValueError, match="implementation changed"):
        bundle(tmp_path)


def task(i, **overrides):
    return dict(dict(task_id=str(i), input_sha256=f"input-{i}", query_sha256=f"query-{i}",
                     opening_sha256=f"opening-{i}", lifecycle=f"life-{i}", family_id=f"family-{i}",
                     ecosystem=["a", str(i)], status="ready", difficulty="hard",
                     tools_sha256=sha256_json([]), grade_fcn_sha256="g"), **overrides)


def test_parallel_xml_boundaries_distinguish_siblings_from_turn_stops():
    tags = {1: "<tool_call>", 2: "</tool_call>", 3: "<|im_end|>"}
    ids = [1, 2, 0, 1, 2, 3, 4, 3]
    labels = ids.copy()
    encoded = dict(input_ids=ids, labels=labels)
    assert call_boundaries(encoded, tags) == dict(sibling=1, stop=1)
    labels[2] = labels[5] = labels[-1] = -100
    assert call_boundaries(encoded, tags) == dict(masked_sibling=1, masked_stop=1, missing_final_stop=1)
    labels[1] = -100
    ids[5] = 4
    assert call_boundaries(encoded, tags) == dict(other_boundary=1, missing_final_stop=1)
    with pytest.raises(ValueError):
        call_boundaries(dict(encoded, labels=labels[:-1]), tags)


def test_budget_policy_uses_only_observed_prefix_and_charges_last_attempt():
    first = dict(success=True, progress=True, hard=True, strategy=None, prompt=20, completion=5)
    path = dict(first, strategy="first")
    group = {"a": [first] * 8, "b": [path] * 8}
    limits = dict(slots=8, prompt=160, completion=21)
    trial = allocate(group, limits, 42)
    assert (len(trial["a"]), len(trial["b"])) == (3, 2)
    # The last attempt cost crosses 21. Do not consume a future record or
    # use it to select which task receives the fifth slot.
    changed = {"a": [first] * 2 + [path] * 6, "b": [path] * 2 + [first] * 6}
    assert list(map(len, allocate(changed, limits, 42).values())) == [3, 2]
    assert report(group, 42, 5) == report(dict(reversed(group.items())), 42, 5)
    costly = dict(path, completion=1000)
    groups = {"a": [first] * 4 + [costly] * 4, "b": [path, dict(path, strategy="second")] * 4}
    result = report(groups, 42, 5)
    assert result["priority"]["completion"] > result["uniform4"]["completion"]
    assert result["before_overrun"]["slots"] == result["priority"]["slots"] - 1
    assert result["before_overrun"]["completion"] <= result["uniform4"]["completion"]


def test_forward_mix_freezes_before_followup_and_bounds_missing_evidence():
    catalog = {str(i): task(i) for i in range(7)}
    catalog["0"]["family_id"] = catalog["1"]["family_id"]
    catalog["1"]["ecosystem"] = catalog["2"]["ecosystem"]
    catalog["6"]["status"] = "hold"
    replay = {(t, i): dict(meta, rep=i, status="verified", term="completed", success=True, coarse=1.,
                           shaped=1., step_status="ok", mass=1., links=[])
              for t, meta in catalog.items() for i in range(8)}
    for key in [("0", 3), ("0", 7), ("3", 5)]:
        replay[key].update(success=False, coarse=0., shaped=0.)
    # One missing pilot stays at weight 1. Pilot disputes are excluded.
    # The held-out task and the unready task must never influence the pilot.
    del replay["3", 0], replay["2", 6]
    replay["5", 0].clear()
    replay["6", 1]["input_sha256"] = "unread"

    def check():
        return forward_check(catalog, [catalog["5"]], replay, {("4", 0), ("1", 4)}, 41, draws=100)

    result = check()
    assert result == check()
    assert result["pilot"] == {"missing": 1, "dispute": 1, "complete": 3}
    assert result["followup"] == {"missing": 1, "dispute": 1, "complete": 2}
    assert result["cluster_bootstrap"]["clusters"] == 2 and result["cluster_bootstrap"]["largest"] == 3
    assert result["tasks"] == 4 and result["pilot_active"] == 1
    assert result["uniform_usable"]["shaped"] == 2 and result["priority_expected_usable"]["shaped"] == 3
    assert result["active_delta_missing_bounds"] == [0., .25]
    replay["0", 4]["term"] = "length"
    changed = check()
    assert changed["allocation_sha256"] == result["allocation_sha256"]
    assert changed["active_delta"] == 0 and changed["active_delta_missing_bounds"] == [-.25, .25]
    for invalid in ({}, None, dict(replay["3", 1], rep=False)):
        replay["3", 0] = invalid
        with pytest.raises(ValueError, match="identity"):
            check()
    del replay["3", 0]
    replay["3", 4]["grade_fcn_sha256"] = "stale"
    with pytest.raises(ValueError, match="identity"):
        check()


def test_budget_cohort_requires_metered_verified_training_slots_and_exact_joins():
    _, _, r, _ = example()
    r.update(shaped=1, usage=dict(prompt_tokens=7, completion_tokens=3))
    data = {("1", i): dict(r, rep=i) for i in range(8)}
    rows = {"1": task(1)}
    sample = dict(r, strategy="walk", action_only=False)
    groups, skipped = cohort(rows, [], data, {("1", 1): sample})
    assert not skipped and groups["1"][1]["strategy"] == "walk"
    with pytest.raises(ValueError, match="Admission"):
        cohort(rows, [], data, {("1", 1): dict(sample, actions_sha256="drift")})
    with pytest.raises(ValueError, match="complete"):
        cohort(rows, [task(1)], data, {})
    for change in (dict(status="grade_mismatch"), dict(usage={}), None):
        bad = data.copy()
        bad["1", 0] = dict(r, **change) if change else None
        with pytest.raises(ValueError, match="complete"):
            cohort(rows, [], bad, {})


def test_candidates_are_separate_from_siblings_and_known_worlds():
    other = task(0, base_world_sha256="b")
    pool = [task(1, opening_sha256=other["opening_sha256"]), task(2, base_world_sha256="b"),
            task(3, ecosystem=["0", "a"]), task(4, status="reference_schema"), task(5),
            task(6, family_id="family-5")]
    dev, reserve = freeze([other], pool, {"hard": 1}, 42)
    assert dev == freeze([other], pool[::-1], {"hard": 1}, 42)[0]
    assert not keys(dev[0]) & keys(other)
    assert {r["task_id"] for r in reserve} == {"5", "6"}
    with pytest.raises(ValueError, match="Insufficient"):
        freeze([other], pool, {"hard": 2}, 42)


def test_adaptive_wave_needs_verified_diversity_and_student_probes_not_teacher_win_rate():
    catalog = {"1": task(1)}
    shared = dict(task_id="1", input_sha256="input-1", term="completed", success=True,
                  status="verified", shaped=1, invalid=[], constraints=0, collateral=True)
    data = [dict(shared, rep=i, actions_sha256=str(i)) for i in range(4)]
    pool = [dict(d, clean=True, tokens=200, strategy=str(i % 2)) for i, d in enumerate(data)]
    student = [dict(d, graded=1, model_sha256="checkpoint", run_id="run", parser="schema-v2",
                    rollout={"reason": "exact", "grade_sha256": "grade"}, tool_errors=0,
                    grade_fcn_sha256="g", tools_sha256=task(1)["tools_sha256"],
                    completed=True, blocked=[], feedback_spans=0, parse_failures=0) for d in data]
    stable = stable_students(student, catalog, "checkpoint")
    assert stable == {"1"} and not stable_students(student[:3], catalog, "checkpoint")
    with pytest.raises(ValueError, match="checkpoint"):
        stable_students(student, catalog, "changed")
    with pytest.raises(ValueError, match="run identity"):
        stable_students([*student[:3], dict(student[3], run_id="other")], catalog, "checkpoint")
    for bad in (dict(status="grade_mismatch"), dict(parser="hard10-historical"), dict(blocked=[0]),
                dict(feedback_spans=1), dict(parse_failures=1), dict(parse_failures=None),
                dict(rollout={"reason": "prefix_changed"}), dict(rollout=None), dict(tool_errors=1),
                dict(rollout={"reason": "exact"}), dict(tools_sha256="changed"), dict(grade_fcn_sha256="drift")):
        assert not stable_students([*student[:3], {**student[3], **bad}], catalog, "checkpoint")
    assert not stable_students([{k: v for k, v in r.items() if k != "rollout"} for r in student],
                               catalog, "checkpoint")

    def wave(n, admitted=(), known=(), held=()):
        return next(plan_wave(catalog, held, data[:n], admitted, known))

    assert wave(0)["reps"] == [0, 1]
    assert wave(2, pool[:2])["reps"] == [2, 3]
    assert wave(2, [pool[0], dict(pool[1], strategy="0")], stable)["reps"] == [2, 3]
    assert wave(2, pool[:2], stable)["route"] == "student_stable"
    assert wave(2, [pool[0], dict(pool[1], action_only=True)], stable)["route"] == "wave_4"
    assert wave(4)["reps"] == [4, 5, 6, 7]
    assert wave(0, held=[task(5, family_id="family-1")])["route"] == "reserved"
    data[0]["term"] = "api_error"
    assert wave(2)["reps"] == [0]
    data[0]["term"] = "completed"
    for r in data:
        r.update(success=False, shaped=0)
    assert wave(2)["route"] == "review_zero"


async def test_count_stop_serializes_replicates_not_tasks():
    active, called = set(), set()
    overlapped = False

    async def run(i, row, rep):
        nonlocal overlapped
        if i in called:
            return
        assert i not in active
        active.add(i)
        await asyncio.sleep(0)
        overlapped |= len(active) == 2
        called.add(i)
        active.remove(i)

    await sft.dispatch_attempts([(i, {}, r) for i in (1, 2) for r in range(8)], run, 1)
    assert called == {1, 2} and overlapped
    bundle = [dict(id="1", metadata={"input_identity": {"digest": "checked"}})]
    plan = dict(task_id="1", input_sha256="checked", route="wave_4", reps=[2, 3])
    assert sft.planned_replicates(bundle, [plan]) == {"1": [2, 3]}
    for bad in ([], [dict(plan, input_sha256="old")], [dict(plan, route="reserved")], [plan, plan]):
        with pytest.raises(ValueError):
            sft.planned_replicates(bundle, bad)


def msg(role, content, **kw):
    return dict(role=role, content=content, **kw)


def call(name="x", **kw):
    return msg("tool_call", json.dumps({"name": name, "arguments": {}}), **kw)


def test_strict_masks_respect_prior_history_mixed_batches_and_restored_reads():
    thought = msg("assistant", "<think>reason</think>", loss=True)
    ok = msg("tool_response", '{"value":1}')
    messages = [msg("user", "old"), call(loss_scale=.5), ok, msg("user", "current"),
                deepcopy(thought), call(), ok, deepcopy(thought), call(), ok,
                deepcopy(thought), call(), msg("tool_response", '{"value":2}'),
                deepcopy(thought), call("y", loss_scale=0), call("z"), ok, ok, msg("assistant", "done")]
    counts = sft.mask_call_batches(messages)
    assert counts["adjacent_duplicate_pairs"] == 1
    assert messages[1]["loss_scale"] == 0
    assert all(messages[i]["loss"] is False for i in (1, 7, 8, 13, 14, 15))
    assert all(messages[i].get("loss") is not False for i in (4, 5, 10, 11, 18))
    assert not sft.mask_call_batches(messages)["newly_masked_assistant"]
    assert sft.phase_behavior(messages)["actual_read_calls"] == 5


def test_no_unclosed_thought_or_mismatched_tool_ids():
    messages = [msg("system", "S"), msg("user", "u"), msg("assistant", "<think>unfinished"),
                msg("assistant", "hidden")]
    assert not sft.audit_swift_row("r", messages, {})["passed"]
    original = [*messages[:2], msg("assistant", "", tool_calls=[{"id": "a", "function": {"name": "f"}}]),
                msg("tool", "{}", tool_call_id="b"), msg("assistant", "done")]
    converted = sft.openai_to_swift_messages(original, think=True)
    assert converted[2]["loss"] is False


def test_never_train_a_mismatched_transcript():
    prompt = [msg("user", "task")]
    attempt = dict(tool_calls=1, messages=prompt + [
        msg("assistant", "", tool_calls=[{"function": {"name": "x", "arguments": "{}"}}]),
        msg("tool", "ok"), msg("assistant", "done")], executed_trajectory=[
        dict(role="assistant", tools=[{"name": "x", "arguments": {}}]),
        dict(role="tool", tools=[{"name": "x", "result": "ok"}]), msg("assistant", "done")])
    assert matches_evidence(prompt, attempt)
    for i in (-1, -2):
        damaged = deepcopy(attempt)
        damaged["messages"][i]["content"] = "invented"
        assert not matches_evidence(prompt, damaged)


def test_recovery_has_only_own_successful_suffix_as_target():
    messages = [msg("user", "u"), msg("assistant", "plan"), call(), msg("tool_response", "{}"),
                msg("assistant", "bad"), call(), call(), msg("tool_response", "{}"),
                msg("tool_response", '{"ok":false}'), msg("assistant", "retry"), call("y"),
                msg("tool_response", "{}"), msg("assistant", "done")]
    row = dict(messages=messages, metadata={})
    before = [m["content"] for m in messages]
    assert recovery_suffix(row, [2])
    assert all(messages[i]["loss"] is False for i in (1, 2, 4, 5, 6))
    assert all(messages[i].get("loss") is not False for i in (9, 10, 12))
    assert [m["content"] for m in messages] == before
    assert not recovery_suffix(row, [3])


def test_rotation_uses_alternative_strategies_before_parameter_variants():
    def c(sig, group, n):
        return dict(actions_sha256=sig, strategy=group, tokens=n, failures=0, meta_gaming=False)
    items = [c("x", 0, 12), c("x", 0, 8), c("y", 0, 10), c("z", 1, 18)]
    assert [r["tokens"] for r in rotation(items, 42)] == [8, 18, 10]


def test_paired_exposure_changes_only_matched_repeat_positions():
    def row(tid, rep, saturated, **kwargs):
        return dict(dict(task_id=tid, rep=rep, teacher_8_of_8=saturated, labels=10, think=2, call=5,
                         final=3, tokens=100, clean=True, difficulty="hard", actions_sha256=str(rep),
                         strategy=rep, meta_gaming=False, failures=0, required_nulls=0), **kwargs)

    records = [row("rare", 0, False), row("unmatched", 0, False, required_nulls=1)]
    saturated = [row("sat", i, True) for i in range(4)]
    arms = schedules(records + saturated, 42)
    equal, control = arms.values()
    assert len(equal) == len(control) == 12
    assert [r["task_id"] for r in equal].count("rare") == 4
    assert [r["task_id"] for r in control].count("rare") == 1
    assert all(a == b or (a["task_id"] == "rare" and b["task_id"] == "sat")
               for a, b in zip(equal, control, strict=True))
    assert {(r["task_id"], r["rep"]) for r in equal} == {(r["task_id"], r["rep"]) for r in control}
    with pytest.raises(ValueError, match="budgets"):
        schedules(records + [dict(r, tokens=200) for r in saturated], 42)
    with pytest.raises(ValueError, match="Insufficient"):
        schedules(records + [dict(r, difficulty="easy") for r in saturated], 42)


def test_exposure_prices_can_stall_but_a_single_unused_same_stratum_swap_fits():
    from scripts.sft.pair_exposure import match

    # The two closest candidates bracket the desired count. Null shadow
    # prices can never make the more expensive third candidate cheapest.
    row = dict(labels=1000, tokens=2000, call=200, think=600, final=200,
               required_nulls=2, difficulty="hard", clean=True)
    short, long = dict(row, required_nulls=1), dict(row, required_nulls=3)
    possible = dict(row, labels=1003, tokens=2003, think=603)
    candidates = [short, long, dict(row, difficulty="easy"), possible]
    assert match([row], candidates, [row] * 6) == [possible]
    with pytest.raises(ValueError, match="budgets"):
        match([row], candidates, [row] * 4)


def example():
    row = {"messages": [msg("system", "S"), msg("user", "U"), call(), msg("tool_response", "{}"),
                        msg("assistant", "done")], "tools": "[]",
           "metadata": dict(task_id="1", rep=0, input_sha256="input-1", grade_fcn_sha256="g",
                            trajectory_sha256="t", difficulty="hard")}
    native = dict(task_id="1", rep=0, sha256=sha256_json(row), target_sha256=sha256_json(row), upstream_mask=True,
                  argument_parser="schema-v2", max_length=65536, problems=[], tokenizer_sha256="tok",
                  model="4B", native=dict(labels=2, calls=1, final=1, tokens=5), required_nulls=0)
    replay = dict(task_id="1", rep=0, input_sha256="input-1", tools_sha256=sha256_json([]),
                  grade_fcn_sha256="g", trajectory_sha256="t", grade_report_sha256="r", difficulty="hard", status="verified",
                  actions_sha256=sha256_json([("x", {})]), state_sha256="s", n_calls=1, term="completed",
                  success=True, collateral=True, coarse=1, shaped=1, constraints=0, missed=0, step_status="ok",
                  invalid=[], failed=[], changes=[0], discovery=[], readback=[], delivery=False, subgoals=1)
    wire = dict(task_id="1", rep=0, tokenizer_sha256="tok", argument_parser="schema-v2",
                target_sha256=native["target_sha256"], issues={}, context_calls=0, lengths=[2, 1])
    return row, native, replay, wire


def test_join_and_selection_fail_closed_on_changed_receipts(tmp_path):
    row, native, replay, wire = example()
    assert check(row, [], native, replay, task(1), wire) is None
    for k in ("actions_sha256", "trajectory_sha256", "input_sha256", "tools_sha256", "grade_fcn_sha256"):
        with pytest.raises(ValueError):
            check(row, [], native, {**replay, k: "bad"}, task(1), wire)
    with pytest.raises(ValueError):
        check(row, [], dict(native, sha256="bad"), replay, task(1), wire)
    for invalid in (None, dict(wire, tokenizer_sha256="bad"), dict(wire, target_sha256="bad"),
                    dict(wire, lengths=[0, 1]), dict(wire, lengths=[1, 0]), dict(wire, context_calls=1)):
        with pytest.raises(ValueError, match="Qwen"):
            check(row, [], native, replay, task(1), invalid)
    assert check(row, [], native, replay, task(1), dict(wire, issues={"rl_changed": 1})) == "wire_rl_changed"
    assert check(row, [], native, dict(replay, collateral=False), task(1), wire) == "not_strict"
    for name, item in (("data", row), ("native", native), ("replay", replay), ("wire", wire)):
        write(tmp_path / name, [item])
    out = tmp_path / "view"
    with pytest.raises(ValueError, match="Independent replay"):
        prepare([tmp_path / "data"], tmp_path / "native", [tmp_path / "replay"],
                {"1": task(1)}, [task(2)], out, wire_file=tmp_path / "wire",
                reference_files=[tmp_path / "replay"])
    write(tmp_path / "reference", [dict(replay, mass=0.5)])
    summary = prepare([tmp_path / "data"], tmp_path / "native", [tmp_path / "replay"],
                      {"1": task(1)}, [task(2)], out, wire_file=tmp_path / "wire",
                      reference_files=[tmp_path / "reference"])
    assert summary["double_replay"]
    assert summary["pool"]["rows"] == summary["equal"]["tasks"] == 1
    assert summary["equal"]["rows"] == 3
    write(tmp_path / "unstable", [dict(replay, state_sha256="drift")])
    with pytest.raises(ValueError, match="empty pool"):
        prepare([tmp_path / "data"], tmp_path / "native", [tmp_path / "replay"],
                {"1": task(1)}, [task(2)], tmp_path / "bad", wire_file=tmp_path / "wire",
                reference_files=[tmp_path / "unstable"])


def test_double_replay_agrees_on_factual_trace_and_verdict_not_credit_version():
    replay = example()[2]
    assert consistent_replay(replay, dict(replay, positive=[[0, 0, .1]]))
    for change in (dict(trajectory_sha256="different"), dict(success=False), dict(status="mismatch"),
                   dict(changes=[1]), dict(term="length"), dict(failed=[0]), dict(coarse=0),
                   dict(shaped=.9), dict(delivery=True), dict(n_calls=2), dict(subgoals=2),
                   dict(rep=1), dict(task_id="other"), dict(difficulty="easy"), dict(grade_report_sha256="drift")):
        assert not consistent_replay(replay, dict(replay, **change))
    del replay["changes"]
    assert not consistent_replay(replay, replay)


def test_arrow_loader_must_preserve_tool_order_types_and_hard_masks():
    row, *_ = example()
    row["tools"] = '[{"a":1,"b":false}]'
    row["messages"][2].update(loss=False, loss_scale=0)
    loaded = deepcopy(row)
    loaded["tools"] = json.loads(row["tools"])
    check_content(row, loaded)
    for menu in ([{"b": False, "a": 1}], [{"a": True, "b": False}]):
        with pytest.raises(ValueError, match="menu"):
            check_content(row, dict(loaded, tools=menu))
    for diff in (dict(loss=True), dict(loss_scale=None), dict(content="changed")):
        changed = deepcopy(loaded)
        changed["messages"][2].update(diff)
        with pytest.raises(ValueError, match="mask"):
            check_content(row, changed)


def test_declared_readonly_policy_uses_effects_not_variant_name_or_tool_verb():
    from scripts.sft.prepare_curriculum import effect_summary
    from src.data.process_data import _family_metadata

    row, native, replay, wire = example()
    policy = _family_metadata({"family": {"expected_action_mode": "readonly_reply"}})
    assert policy == {"expected_action_mode": "readonly_reply"}
    assert _family_metadata({"variant_id": "readonly_synthesis_audit"}).get("expected_action_mode") is None
    with pytest.raises(ValueError, match="Action mode"):
        check(row, [], native, replay, task(1, **policy), wire)
    row["metadata"].update(policy)
    wire["target_sha256"] = native["target_sha256"] = native["sha256"] = sha256_json(row)
    assert check(row, [], native, replay, task(1, **policy), wire) == "readonly_effect"
    assert check(row, [], native, dict(replay, changes=[]), task(1, **policy), wire) is None
    report = effect_summary([dict(changes=2, name_write_calls=0), dict(changes=0, name_write_calls=0, **policy)])
    assert report["name_readonly_but_changed"] == report["readonly_contract_no_change"] == 1


def test_reasoning_ablation_keeps_ids_hard_masks_and_all_other_weights():
    row = dict(metadata={}, messages=[msg("assistant", "<think>X</think>", loss=False),
                                      msg("assistant", "<think>Y</think>"), call(), msg("assistant", "answer")])
    new = weighted(row, .5)
    assert new["messages"][0]["loss_scale"] == 0 and new["messages"][1]["loss_scale"] == .5
    assert "loss_scale" not in row["messages"][1]
    with pytest.raises(ValueError):
        weighted(row, True)
    base = dict(input_ids=[1, 2, 3, 4], labels=[1, 2, 3, 4], loss_scale=[1, 1, 1, 1])
    audit = SimpleNamespace(tags={1: "<think>", 3: "</think>"}, tokenizer=SimpleNamespace(decode=lambda ids: "answer"))
    assert verify_pair(base, dict(base, loss_scale=[.5, .5, .5, 1]), audit, .5)["think"] == 3
    with pytest.raises(ValueError):
        verify_pair(base, dict(base, loss_scale=[.5, .5, .5, .5]), audit, .5)


def test_order_only_menu_recovery_requires_exact_frozen_digest():
    original = [{"type": "function", "x": [{"enum": ["DRAFT", "EXPORTED", "DISCARDED", None]},
                                            {"enum": [1, False, 2]}]}]
    loaded = deepcopy(original)
    for group in loaded[0]["x"]:
        group["enum"].reverse()
    sha = sha256_json(original)
    md = {"input_identity": {"version": 2, "component_hashes": {"tools": sha}}}
    assert pinned_menu(original, md) is original
    with pytest.raises(MenuMismatch):
        pinned_menu(loaded, md)
    orders = enum_order(original)
    assert pinned_menu(loaded, md, archived_orders={sha: orders}) == original
    md["tool_enum_order"] = orders
    assert pinned_menu(loaded, md) == original and loaded != original
    for changed in ([dict(loaded[0], type="unexpected")], [{"x": [{"enum": [1, "2", 3]}]}]):
        with pytest.raises(MenuMismatch):
            pinned_menu(changed, md)
    loaded[0]["x"][1]["enum"][1] = 0
    with pytest.raises(MenuMismatch):
        pinned_menu(loaded, md)
    with pytest.raises(MenuMismatch):
        pinned_menu(loaded, dict(md, input_identity={}))


def test_never_overwrite_a_verified_attempt_or_retry_a_different_input():
    key = ("a", 0)
    original = {key: dict(status="tool_identity_mismatch", input_sha256="ok")}
    new = {key: dict(status="verified", input_sha256="ok")}
    assert merge(original, new) == new
    assert original[key]["status"] != "verified"
    with pytest.raises(ValueError):
        merge(new, new)
    with pytest.raises(ValueError):
        merge(original, {key: dict(new[key], input_sha256="changed")})
    with pytest.raises(ValueError):
        merge(original, {key: dict(new[key], credit_version="new")})


def test_pin_menu_without_an_archived_teacher_success(tmp_path, monkeypatch):
    from scripts.sft.pin_legacy_menus import extend_orders
    from src.tools.frozen_menu import menu_order

    tools = [{"enum": ["D", "E", "C"]}]
    expected = sha256_json(tools)
    file = tmp_path / "source.jsonl"
    md = {"input_identity": {"component_hashes": {"tools": expected}}, "envs": {}}
    file.write_text(json.dumps({"metadata": md}) + "\n")
    monkeypatch.setenv("TOOLAGENT_ROOT", str(tmp_path))
    monkeypatch.setattr("src.tools.tool_manager.get_snapshot_tool_manager", lambda _: None)
    def result(status, menu=tools):
        monkeypatch.setattr("scripts.analysis.replay_teacher_credit.checked_tools", lambda *a: (menu, status))
    result("tool_identity_mismatch")
    with pytest.raises(ValueError, match="Unresolved"):
        extend_orders({}, [file])
    result("exact", [])
    with pytest.raises(ValueError, match="qualified"):
        extend_orders({}, [file])
    result("exact")
    assert extend_orders({}, [file]) == {expected: menu_order(tools)}


def test_new_references_must_obey_public_nested_schema_after_resolution():
    tools = [{"function": {"name": "write", "parameters": {"type": "object",
              "properties": {"group": {"type": "array", "items": {"type": "integer", "nullable": True}}},
              "required": ["group"]}}}]
    def problem(args):
        return reference_schema_error([{"role": "assistant", "tools": [
            {"name": "write", "arguments": args}]}], tools)
    assert problem({"group": [5, None]}) == ""
    assert "missing_required" in problem({})
    assert "group/0" in problem({"group": ["wrong"]})


def test_remove_speculation_does_not_edit_answers_or_tool_history():
    row, *_ = example()
    before = deepcopy(row)
    assert screen(row) == "original" and before == row
    row["messages"].insert(2, msg("assistant", "<think>what might the grader want?</think>"))
    digest = sha256_json(row)
    assert screen(row) == "action_only"
    assert row["messages"] == before["messages"] and row["metadata"]["original_row_sha256"] == digest
    for text in ("maybe a grader", "<think>grader</think>visible<think>more</think>"):
        other = deepcopy(before)
        other["messages"][-1]["content"] = text
        assert screen(other) == "mixed_or_visible"
        assert other["messages"][-1]["content"] == text


def test_repeated_import_reorders_nullable_union_and_nested_literal():
    from src.tools.frozen_menu import menu_order

    original = [{"anyOf": [{"type": "boolean"}, {"type": ["string", "null"], "enum": ["Y", "N", None]},
                            {"type": "integer"}]}]
    transformed = deepcopy(original)
    transformed[0]["anyOf"][1]["type"].reverse()
    transformed[0]["anyOf"][1]["enum"].reverse()
    transformed[0]["anyOf"].reverse()
    sha = sha256_json(original)
    identity = {"version": 2, "component_hashes": {"tools": sha}}
    record = dict(input_identity=identity, **menu_order(original))
    assert pinned_menu(transformed, record) == original
    assert pinned_menu(transformed, dict(input_identity=identity), archived_orders={sha: menu_order(original)}) == original
    with pytest.raises(MenuMismatch):
        pinned_menu(transformed, dict(record, tool_union_order=[[0, 0, 2]]))
    transformed[0]["anyOf"][0]["type"] = "number"
    with pytest.raises(MenuMismatch):
        pinned_menu(transformed, record)


def test_manifest_history_checks_types_and_wire_not_just_reference():
    from scripts.analysis.prepare_student_probe import check_history
    from src.tools.argument_schema import history_schema_errors

    tool = {"function": {"name": "write", "parameters": {"type": "object",
        "properties": {"amount": {"type": "number"}}, "required": ["amount"]}}}
    call = dict(name="write", arguments={"amount": "1900.00"})
    prompt = [dict(role="assistant", tool_calls=[dict(function=call)])]
    wire = "<|im_start|>assistant\n<tool_call><function=write><parameter=amount>1900.00</parameter></function></tool_call>"
    assert history_schema_errors(prompt, {"write": tool}) == ["schema:write:amount:type"]
    with pytest.raises(ValueError, match="round trip"):
        check_history(prompt, wire, [tool])
    call["arguments"]["amount"] = 1900.0
    assert history_schema_errors(prompt, {"write": tool}) == []
    assert check_history(prompt, wire, [tool]) == 1


def test_student_pilot_never_replaces_shortages_with_heldout_or_duplicate_family():
    from scripts.analysis.prepare_student_probe import select

    catalog = {str(i): task(i) for i in range(5)}
    catalog["3"]["family_id"] = catalog["0"]["family_id"]
    buckets = dict(precision={"0", "2"}, recovery={"3", "4"})
    chosen = select(catalog, [task(2)], buckets, 42, 1)
    assert {r["task_id"] for r in chosen} == {"0", "4"}
    with pytest.raises(ValueError):
        select(catalog, [task(2), task(4)], buckets, 42, 1)


def test_verify_native_suffix_may_lose_delimiter_not_answer_or_inputs():
    from scripts.sft.verify_curriculum_views import check_pair

    base = dict(input_ids=[1, 2, 3, 4, 5], labels=[1, 2, 3, 4, 5])
    variant = dict(base, labels=[-100, -100, -100, 4, 5])
    audit = SimpleNamespace(tags={2: "</think>"}, tokenizer=SimpleNamespace(decode=lambda ids: "\n" if ids == [3] else "text"))
    parent = dict(labels=5, final=3)
    result = dict(labels=2, final=2)
    check_pair(base, variant, result, parent, "delivery", audit)
    with pytest.raises(ValueError, match="Lost visible"):
        check_pair(base, dict(variant, labels=[-100]*4 + [5]), dict(labels=1, final=1), parent, "delivery", audit)
    with pytest.raises(ValueError, match="inputs"):
        check_pair(base, dict(variant, input_ids=[2, 2, 3, 4, 5]), result, parent, "delivery", audit)
    with pytest.raises(ValueError, match="action prefix"):
        check_pair(base, variant, dict(result, call=1), parent, "delivery", audit)


def test_bounded_hr_probe_only_uses_public_handles():
    from scripts.analysis.audit_sheet_access import SHEET, EMAIL, SLACK, probe

    called = []

    def invoke(name, **kw):
        called.append((name, kw))
        if name == EMAIL:
            return {"messages": ["https://docs.google.com/spreadsheets/d/ss_revealed/view"]}
        assert name == SHEET and kw == {"spreadsheet_id": "ss_revealed", "includeGridData": False}
        return {"success": True, "spreadsheet": {"title": "visible"}}

    route, counts = probe("Open the exit tracker", {EMAIL, SHEET, *SLACK}, invoke)
    assert route == "email" and counts["calls"] == 2
    assert [c[0] for c in called] == [EMAIL, SHEET]
    assert probe("Find the exit tracker", {EMAIL, SHEET}, invoke, budget=1)[0] == "not_found"
    assert probe("Find sheet_id: ss_revealed", {SHEET}, invoke)[0] == "prompt"
    assert probe("nothing", {EMAIL}, invoke)[0] == "no_sheet_tool"


def test_length_pairs_match_world_not_just_shortness():
    from scripts.analysis.prepare_student_probe import length_pairs

    a = dict(task_id="t", difficulty="hard", rep=0, row_sha256="row", input_sha256="input",
             actions_sha256="calls", state_sha256="world", strategy="batch", required_nulls=1,
             cross_write=True, precision=True, clean=True, action_only=False,
             think=70, call=18, final=10, tokens=300, labels=98)
    b = dict(a, rep=1, think=105, call=20, labels=135, tokens=360)
    def pairs(alt, disputed=()):
        rows = {("t", 0): a, ("t", 1): alt}
        receipts = {k: dict(r, status="verified", success=True, term="completed", n_calls=3)
                    for k, r in rows.items()}
        return list(length_pairs(rows, receipts, disputed))
    assert pairs(b)[0]["shorter"]["rep"] == 0
    assert not pairs(b, {"t"})
    for diff in ({"clean": False}, {"state_sha256": "other"}, {"call": 21}, {"think": 99},
                 {"action_only": True}, {"strategy": "single"}, {"required_nulls": 0}):
        assert not pairs({**b, **diff})


def test_review_holds_bind_all_replicates(tmp_path):
    path = tmp_path / "holds.jsonl"
    rows = {("1", 0): task(1), ("1", 1): task(1), ("2", 0): task(2)}
    item = task(1, reason="seed-dependent evidence")
    write(path, [item])
    assert review_holds(rows, path) == {"1"}
    rows["1", 1]["grade_fcn_sha256"] = "changed"
    with pytest.raises(ValueError, match="stale"):
        review_holds(rows, path)
    rows["1", 1] = task(1)
    for i, bad in enumerate([[], [item, item], [task(3, reason="other")], [dict(item, reason=" ")],
                             [dict(item, input_sha256="revised")], [task(1)]]):
        p = tmp_path / str(i)
        write(p, bad)
        with pytest.raises(ValueError):
            review_holds(rows, p)


def test_label_path_projections_keep_only_good_siblings_not_masked_repeats():
    from scripts.analysis.audit_supervised_path import projections
    names = ("write", "lookup", "read", "read")
    trajectory = []
    for ids in ((0, 1), (2,), (3,)):
        trajectory.extend([
            {"role": "assistant", "tools": [{"name": names[i], "arguments": {}} for i in ids]},
            {"role": "tool", "tools": [{"name": names[i], "result": '{"ok":false}' if i == 1 else "{}"}
                                       for i in ids]},
        ])
    trajectory.append({"role": "assistant", "content": "done"})
    plan = dict(masked=[0, 1, 3], failed=[1], n_calls=4,
                actions_sha256=sha256_json([(k, {}) for k in names], strict=True))
    events, siblings = projections(trajectory, plan)
    assert len(events) == 5 and siblings == [0]
    with pytest.raises(ValueError, match="Partial"):
        projections(trajectory, dict(plan, masked=[1, 3]))
    for override in (dict(masked=[0]), dict(failed=[]), dict(actions_sha256="changed"), dict(n_calls=3)):
        with pytest.raises(ValueError):
            projections(trajectory, dict(plan, **override))


def test_masked_sources_only_credit_successful_observations_before_use():
    from scripts.analysis.audit_supervised_path import masked_sources

    def observe(value):
        return msg("tool_response", json.dumps({"id": value}))

    def use(value):
        return msg("tool_call", json.dumps({"name": "read", "arguments": {"id": value}}))

    invoice = "INV-00429"
    observed = observe(invoice)
    # The current thought and a sibling's eventual observation are not evidence.
    msgs = [msg("user", "look it up"), msg("assistant", "<think>INV-00429</think>"),
            call(), call(), observed, observe("ERR-00001"),
            call(), use(invoice), observed, observe("ERR-00001"), msg("assistant", invoice)]
    row = dict(messages=msgs, tools="[]")
    assert masked_sources(row, [0, 1], [1]) == ([(0, 3)], [])
    assert masked_sources(row, [0, 1], [0, 1]) == ([], [])
    assert masked_sources(dict(row, tools=json.dumps([invoice])), [0, 1], [1]) == ([], [])
    for prior in ([msg("user", invoice)], [call(), observed, msg("user", "again")]):
        assert masked_sources(dict(row, messages=prior + msgs), [0, 1], [1]) == ([], [])
    prior_read = msgs[:6] + [call(), observed, use(invoice), observe("other"), msg("assistant", invoice)]
    assert masked_sources(dict(row, messages=prior_read), [0, 1], [1]) == ([], [])

    def reply(content):
        return masked_sources(dict(row, messages=msgs[:6] + [msg("assistant", content)]), [0, 1], [1])

    assert reply("Done: INV-00429.") == ([], [0])
    assert reply("<think>INV-00429</think>ERR-00001") == ([], [])
    assert reply("INV-004290") == ([], [])
    with pytest.raises(ValueError, match="Unclosed"):
        reply("<think>INV-00429")
    with pytest.raises(ValueError, match="Incomplete"):
        masked_sources(dict(row, messages=msgs[:5] + msgs[-1:]), [0, 1], [1])


def test_read_link_intervention_requires_a_real_sibling_and_only_changes_exact_ids():
    from scripts.analysis.audit_read_links import alternatives, swap

    result = {"items": [{"id": "INV-001", "parent": "POS-123"}, {"id": "INV-002", "parent": "INV-003"},
                        {"id": "INV-004"}, {"id": "INV_005"}], "other": [{"id": "INV-006"}]}
    assert alternatives(result, "INV-001", {"INV-004"}) == ["INV-002"]
    assert not alternatives(result, "INV-999", set())
    assert alternatives(result, "INV-006", set()) == []
    event = dict(name="write", arguments={"keys": ["INV-001", "INV-0011"], "note": "For INV-001."})
    after = swap(event, "INV-001", "INV-002")
    assert after["arguments"] == {"keys": ["INV-002", "INV-0011"], "note": "For INV-001."}
    assert event["arguments"]["keys"][0] == "INV-001"
    end = dict(name="final_reply", result="INV-001 or INV-0011, XINV-001? INV-001.")
    assert swap(end, "INV-001", "INV-002")["result"] == "INV-002 or INV-0011, XINV-001? INV-002."


def test_public_id_probes_recover_all_support_or_refuse_the_audit():
    from scripts.analysis.audit_read_links import witnesses

    ids = {(1, 4): {"A", "B"}, (2, 5): {"B"}}
    probe = lambda known: {edge for edge, values in ids.items() if values - known}
    assert witnesses(set(ids), {"A", "B", "C"}, probe) == {(1, 4): ["A", "B"], (2, 5): ["B"]}
    with pytest.raises(ValueError, match="Public-ID"):
        witnesses(set(ids), {"B"}, probe)
    with pytest.raises(ValueError, match="individual"):
        witnesses(set(ids), {"A", "B"}, lambda known: set() if known else set(ids))


def test_named_facts_and_multi_id_interventions_are_not_blanket_credit():
    from types import SimpleNamespace
    from scripts.analysis.audit_read_links import fact_ids, multi_trials

    same = dict(observed={"id": "INV-001", "detail": "INV-002"}, expected=["INV-001"], passed=True)
    missed = dict(observed="INV-003", expected="INV-003", passed=False)
    other = dict(observed="INV-004", expected="INV-002", passed=True)
    result = SimpleNamespace(subgoals=[dict(evidence={"items": same, "_private": dict(missed, passed=True)}),
                                       dict(evidence={"failed": missed, "other": other}), {}])
    observed, matched = fact_ids(result)
    assert observed == {"INV-001", "INV-002", "INV-004"} and matched == {"INV-001"}
    rows = {"rows": [{"reference": f"INV-00{i}"} for i in range(1, 5)], "second": "POS-001"}
    used = {"INV-001", "INV-002", "INV-004", "POS-001"}
    probes = multi_trials(["POS-001", "INV-002", "INV-001"], rows, used, observed, matched,
                          lambda old, new: (old, new))
    assert probes == [dict(observed=True, matched=True, swaps=[("INV-001", "INV-003")]),
                      dict(observed=True, matched=False, swaps=[("INV-002", "INV-003")]),
                      dict(observed=False, matched=False, swaps=[])]
    with pytest.raises(ValueError, match="bounded"):
        multi_trials(["INV-001"], rows, used, observed, matched, None)


def test_omission_never_drops_a_container_required_argument_or_other_id():
    from scripts.analysis.audit_read_links import omission

    args = dict(invoice="INV-001", copy="INV-001", other="INV-002", rows=[{"id": "INV-003"}])
    event = dict(name="store", arguments=args)
    assert omission(event, "INV-001", {"required": ["copy"]}, None)["outcome"] == "required"
    assert omission(event, "INV-003", {}, None)["outcome"] == "nested"
    seen = []

    def run(edited):
        seen.append(edited)
        return dict(outcome="missed")

    assert omission(event, "INV-001", {"required": ["other"]}, run) == {
        "fields": ["copy", "invoice"], "outcome": "missed"}
    assert seen == [dict(name="store", arguments=dict(other="INV-002", rows=args["rows"]))]
    assert event["arguments"]["copy"] == args["invoice"] == "INV-001"


def test_link_summary_keeps_witnesses_and_alternatives_out_of_the_mass_denominator():
    from scripts.analysis.summarize_read_links import summarize

    key = ("task", 0)
    rec = dict(status="verified", step_status="ok", success=True, n_calls=3, trajectory_sha256="tr",
               links=[[0, 2, .05], [1, 3, .02]], mass=.8,
               positive=[[0, "list", .05], [1, "find", .02], [2, "write", .45], [3, "answer", .28]])
    write_edge = dict(source=0, target=2, credit=.05, role="write", witnesses=1)
    reply = dict(source=1, target=3, credit=.02, role="answer", witnesses=2, outcome="multiple_ids")
    miss = dict(outcome="missed", same_report=False, same_state=False, new_errors=1, delta=.1)
    ok = dict(outcome="passed", same_report=True, same_state=False, new_errors=0, delta=0)

    def group(*edges):
        return {key: dict(receipt_sha256=sha256_json(rec), links=list(edges))}

    first = group(dict(write_edge, alternatives=2, **miss), reply)
    pos = int(sha256_json(["tr", 0, 2]), 16) % 2
    rest = group(dict(write_edge, alternatives=2, original_index=pos, any_matched=True, any_observed=True,
                      others=[dict(ok, index=1 - pos)]), dict(reply, any_matched=False, any_observed=False))
    many = group(dict(reply, probes=[dict(matched=False, observed=False, swaps=tests)
                                     for tests in ([miss, miss], [])]))
    ablated = group(dict(write_edge, probes=[dict(observed=True, matched=True, **miss)]))
    result = summarize({key: rec}, first, rest, many, ablated)
    assert result["swap"]["trials"] == 4 and result["swap"]["edges"] == 2
    assert result["classes"] == {"review": 1, "swap_sensitive": 1}
    assert result["credit"] == {"review": .05, "swap_sensitive": .02}
    assert rec["positive"][0][-1] == .05 and result["review"][0]["survives"] == ["swap"]
    with pytest.raises(ValueError, match="multi-ID"):
        summarize({key: rec}, first, rest, {}, ablated)
    stale = deepcopy(first)
    stale[key]["receipt_sha256"] = "drift"
    with pytest.raises(ValueError, match="trajectory"):
        summarize({key: rec}, stale, rest, many, ablated)
    stale = deepcopy(rest)
    stale[key]["links"][0]["others"][0]["index"] = pos
    with pytest.raises(ValueError, match="sibling"):
        summarize({key: rec}, first, stale, many, ablated)
    many[key]["links"][0]["probes"][0]["swaps"][0] = dict(miss, outcome="grader_error")
    with pytest.raises(ValueError, match="trial"):
        summarize({key: rec}, first, rest, many, ablated)


def test_supervision_selection_does_not_replace_proof_with_sibling_diagnostic(monkeypatch, tmp_path):
    from scripts.analysis import audit_supervised_path as audit
    rec = dict(task_id="t", rep=0, state_sha256="state", grade_report_sha256="grade", masked=[0],
               hidden_changes=[])
    ok = dict(omitted=[0], success=True, grader_error=False, same_state=True, same_report=True,
              changed_observations=0, new_errors=0, state_sha256="state", grade_report_sha256="grade")
    monkeypatch.setattr(audit, "plan", lambda *args, **kw: [rec, dict(rec, rep=1, hidden_changes=[0])])
    first = dict(rec, labels=ok, with_siblings=ok)
    second = dict(first, rep=1, hidden_changes=[0])
    path = tmp_path / "valid"
    write(path, [first, second])
    assert audit.approved_keys(None, {}, [path]) == {("t", 0)}
    for i, items in enumerate([[first], [first, second, dict(first, rep=2)],
                               [dict(first, labels=dict(ok, success=False)), second],
                               [dict(first, labels=dict(ok, omitted=[])), second],
                               [dict(first, labels=dict(ok, grade_report_sha256="wrong")), second]]):
        path = tmp_path / str(i)
        write(path, items)
        with pytest.raises(ValueError):
            audit.approved_keys(None, {}, [path])


def test_dispute_hold_is_task_wide_and_requires_complete_reports(tmp_path):
    from scripts.analysis.audit_delivery_gaps import disputed_tasks

    base = dict(status="verified", term="completed", constraints=0, missed=0, delivery=True,
                collateral=True, success=True)
    receipts = {("a", 0): base, ("a", 1): dict(base, success=False), ("b", 0): base,
                ("b", 1): {"status": "grade_mismatch"}, ("c", 0): base}
    diagnostics = [dict(task_id=t, rep=i, passed=r["success"], scope_witness=None if not i else "line")
                   for (t, i), r in receipts.items() if r["status"] == "verified"]
    write(tmp_path / "full", diagnostics)
    assert disputed_tasks(receipts, tmp_path / "full") == {"a", "b"}
    for i, bad in enumerate((diagnostics[:-1], [*diagnostics, dict(diagnostics[-1], rep=4)],
                             [*diagnostics[:-1], dict(diagnostics[-1], passed=False)])):
        path = tmp_path / f"incomplete-{i}"
        write(path, bad)
        with pytest.raises(ValueError, match="reconciliation"):
            disputed_tasks(receipts, path)


def test_delivery_controls_are_final_only_and_same_world_not_synthetic_negatives():
    from scripts.analysis.prepare_student_probe import delivery_pairs

    good, bad = ("t", 1), ("t", 2)
    view = dict(task_id="t", rep=1, view="delivery", call=0, think=0, final=50)
    parent = dict(difficulty="hard", input_sha256="input", actions_sha256="calls", state_sha256="same", clean=True)
    base = dict(parent, status="verified", term="completed", success=True, delivery=True, failed=[],
                invalid=[], constraints=0, missed=0, collateral=True, tools_sha256="tools", grade_fcn_sha256="g")
    miss = dict(base, success=False, shaped=.75)
    gaps = {good: dict(passed=True), bad: dict(passed=False, scope_witness=None, absent={"id": 1})}

    def controls(negative, suspect=(), target=view, source=parent):
        return list(delivery_pairs([target], {good: source}, {good: base, bad: negative}, gaps, suspect))

    assert controls(miss)[0]["misses"] == [dict(rep=2, absent={"id": 1}, shaped=.75, same_actions=True)]
    assert not controls(dict(miss, actions_sha256="other"))[0]["misses"][0]["same_actions"]
    assert not controls(miss, {"t"}) and not controls(miss, source=dict(parent, clean=False))
    for diff in ({"state_sha256": "other"}, {"missed": 1}, {"failed": [1]}, {"constraints": 1},
                 {"collateral": False}, {"invalid": [1]}, {"term": "length"}):
        assert not controls({**miss, **diff})
    with pytest.raises(ValueError, match="delivery task"):
        controls(dict(miss, grade_fcn_sha256="changed"))
    with pytest.raises(ValueError, match="delivery evidence"):
        controls(miss, target=dict(view, call=1))


def test_delivery_scope_witness_is_quarantine_only():
    from scripts.analysis.audit_delivery_gaps import diagnose
    from src.rewards.answer_delivery import evaluate_delivery

    contract = [{"check": "bill", "assertion": "total", "key": None,
                 "fields": {"total": "amount:USD"}, "expected": [{"total": 40}]}]
    text = "Total: $40\nTotal: $50"
    report = evaluate_delivery(contract, text)
    assert not report["passed"]
    receipt = diagnose(contract, text, report)
    assert receipt["scope_witness"] == "line" and not receipt["passed"]
    assert receipt["absent"] == {"amount": 1}
    assert not {"expected", "observed", "reply"} & receipt.keys()
    with pytest.raises(ValueError, match="report changed"):
        diagnose(contract, text, {"passed": True})


def test_final_credit_needs_a_single_observed_row_not_the_entire_check():
    from scripts.analysis.audit_delivery_gaps import claim_support
    from src.rewards.answer_delivery import evaluate_delivery

    target = {"ref": "AC123456", "total": 1}
    contract = [{"check": "bill", "assertion": "paid", "key": "ref",
                 "fields": {"ref": "id", "total": "amount:USD"}, "expected": [target]}]
    text = "AC123456 | $1"
    delivery = evaluate_delivery(contract, text)
    assert delivery["passed"]

    def audit(**evidence):
        report = dict(delivery=delivery, constraints=[], subgoals=[dict(id="bill", passed=False, evidence=evidence)])
        return claim_support(contract, text, report)

    seen = dict(passed=False, observed=[dict(target, total=1.0, notes="error in unrelated field")])
    assert audit(paid=seen) == dict(support={"observed_partial": 1}, hold_final=False)
    assert audit(paid=seen, _matched_branch=1) == dict(support={"alternate": 1}, hold_final=True)
    assert audit(unrelated=seen) == dict(support={"unbound": 1}, hold_final=True)
    for observed in ([], [dict(target, total=True)], [dict(target, total=2), dict(target, ref="AC999999")]):
        assert audit(paid=dict(passed=True, observed=observed)) == dict(support={"unwitnessed": 1}, hold_final=True)


def test_final_credit_only_audits_matched_rows_without_reusing_evidence():
    from scripts.analysis.audit_delivery_gaps import claim_support
    from src.rewards.answer_delivery import evaluate_delivery

    first, second = {"ref": "AC123456"}, {"ref": "AC987654"}
    contract = [dict(check="c", assertion="a", key=None, fields={"ref": "id"}, expected=[first, first, second])]
    text = "AC123456"
    delivery = evaluate_delivery(contract, text)
    assert delivery["evidence"]["matched_rows"] == 2
    proof = dict(passed=True, observed=[first, second])
    check = dict(id="c", passed=True, evidence={"a": proof})
    report = dict(delivery=delivery, constraints=[check], subgoals=[])
    assert claim_support(contract, text, report) == dict(support={"observed": 1, "unwitnessed": 1}, hold_final=True)
    with pytest.raises(ValueError, match="report changed"):
        claim_support(contract, "No receipt.", report)


def test_menu_hints_only_flag_description_only_opening_ids_without_exposing_values():
    from scripts.sft.preflight_teacher import menu_hints

    ids = ["CH00001", "CH00002", "CH00003", "CH00004", "CH00005"]
    tools = [dict(function=dict(description="Look up CH00001, CH00002 and CH99999.",
                               parameters=dict(properties=dict(
                                   channel=dict(description="Try CH00003, CH00004 or CH00005", default=ids[2]),
                                   other=dict(enum=[ids[3]])))))]
    row = dict(metadata=dict(initial_state={"records": ids}), prompt=[dict(role="user", content=ids[1])],
               label=dict(ground_truth=[dict(arguments={"selected": [ids[0], *ids[2:4]]}),
                                        dict(arguments={"ref": ids[4]})]))
    assert menu_hints(row, tools) == dict(description_only=2, first_reference=1, any_reference=2)
    row["label"]["ground_truth"] = []
    assert menu_hints(row, tools) == dict(description_only=2, first_reference=0, any_reference=0)
