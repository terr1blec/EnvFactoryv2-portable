"""Frozen-host and local policy-weight contracts; no GPU, router, or API needed."""
from types import SimpleNamespace

import pytest

from src.rewards.grade_runtime import compile_grade_fcn
from src.rewards.step_credit import StepTrace, compute_credit, in_worker, lasting_gains
from src.rollout.slime.step_feedback import evidence_tilt, step_settings, supported_spans


GRADE = '''CONSTRAINTS = [{"id":"safe","description":"stay inside scope"}]
SUBGOALS = [{"id":"write","description":"write both values"}, {"id":"check","description":"verify"}]
def evaluate(trajectory, initial_state, final_state):
    s = final_state["desk"]
    verified = any(e["name"] == "read" for e in trajectory)
    return {
        "constraints": [{"id":"safe","passed":not s.get("forbidden"),"evidence":{}}],
        "collateral": {"passed":not s.get("damage")},
        "subgoals": [
            {"id":"write","passed":s["a"] and s["b"],
             "evidence": {"a":{"passed":s["a"]}, "b":{"passed":s["b"]}}},
            {"id":"check","passed":verified,"evidence":{}},
        ],
    }
'''


def desk(a=False, b=False, **kwargs):
    return dict(a=a, b=b, **kwargs)


def prepare(steps, initial=None, grade=None, final="done"):
    grade = grade or compile_grade_fcn(GRADE)
    opening = {"desk": initial or desk()}
    trace, traj = StepTrace(opening), []
    for i, (name, state, obs) in enumerate(steps):
        trace.append("desk", state) if state else trace.append()
        traj.append({"name": name, "result": obs, "call_id": i, "arguments": {}})
    if final:
        traj.append({"name": "final_reply", "call_id": len(traj), "arguments": None, "result": final})
    terminal = grade.evaluate(traj, opening, trace.world)
    assert not terminal.error
    expected = dict(coarse_reward=terminal.reward, shaped_reward=terminal.shaped_reward, success=terminal.success,
                    grade_report_sha256=terminal.evidence_digest())
    return grade, dict(initial=opening, final=trace.world, trajectory=traj, updates=trace.updates, expected=expected)


def test_unchanged_scalar_with_different_surviving_assertion_is_not_bound():
    grade, payload = prepare([("set", desk(True), "{}")])
    _, other = prepare([("set", desk(False, True), "{}")])
    a, b = payload["expected"], other["expected"]
    assert all(a[k] == b[k] for k in ("coarse_reward", "shaped_reward", "success"))
    assert a["grade_report_sha256"] != b["grade_report_sha256"]
    assert compute_credit(grade, **dict(payload, expected=b), shaped=True) == {"status": "evidence_mismatch"}
    del a["grade_report_sha256"]
    assert compute_credit(grade, **payload, shaped=True) == {"status": "evidence_mismatch"}


def test_redistributes_only_durable_net_progress_and_excludes_preexisting():
    assert lasting_gains([(0, 1), (1, 0), (0, 1), (1, 1)]) == [0, 0, .5]
    assert lasting_gains([(.3,), (.5,), (.4,), (1,)]) == pytest.approx([.1, 0, .6])
    for values in ([], [()], [(0,), (1, 1)], [(float("nan"),)], [(-1,)], [(1.01,)]):
        with pytest.raises(ValueError):
            lasting_gains(values)


def test_swap_uses_surviving_assertion_and_real_read_not_repeated_read():
    steps = [("set", desk(True), "{}"), ("change", desk(False, True), "{}"),
             ("finish", desk(True, True), "{}"), ("read", None, "{}"), ("read", None, "{}")]
    grade, payload = prepare(steps)
    # Both reads satisfy the existential trace check: neither has unique evidence.
    detail = compute_credit(grade, **payload, shaped=True)
    assert detail["status"] == "ok"
    assert detail["gains"] == [0, .25, .25, 0, 0, 0]
    assert detail["read_gain"] == detail["final_gain"] == 0
    assert detail["eligible"][-1] is False
    grade, payload = prepare(steps[:-1])
    result = in_worker(dict(payload, shaped=False, code=GRADE))
    assert result["gains"] == [0, 0, .5, .5, 0]
    assert result["read_gain"] == .5
    assert result["mass"] == 1


def test_only_new_delivery_facts_reward_the_visible_final():
    grade = compile_grade_fcn(GRADE)
    grade.delivery = [{"check": "facts", "assertion": "ids", "key": "id", "fields": {"id": "id"},
                       "expected": [{"id": "ORD-11"}, {"id": "ORD-12"}]}]
    grade, payload = prepare([("read", None, "{}")], initial=desk(True, True), grade=grade, final="ORD-11")
    result = compute_credit(grade, **payload, shaped=True)
    assert result["gains"] == pytest.approx([1/3, 1/6])
    assert result["initial"] == pytest.approx(1/3)
    assert compute_credit(grade, **payload, shaped=False)["final_gain"] == 0


ROWS = '''CONSTRAINTS = []
SUBGOALS = [{"id":"order","description":"fill complete order"}]
def evaluate(trajectory, initial_state, final_state):
    s = final_state["desk"]
    expected = [{"id": k} for k in ["A", "B", "C"]]
    observed = [{"id": k} for k in s["rows"]]
    passed = sorted(s["rows"]) == ["A", "B", "C"]
    proof = dict(passed=passed, expected=expected, observed=observed)
    return dict(constraints=[], subgoals=[dict(id="order", passed=passed, evidence={"ids": proof})])
'''


def row_payload(stages, opening="", source=ROWS):
    return prepare([("write", dict(rows=list(x)), "{}") for x in stages],
                   initial=dict(rows=list(opening)), grade=compile_grade_fcn(source))


def test_complete_multiset_does_not_give_all_credit_to_last_item():
    grade, payload = row_payload(["A", "BA", "CBA"])
    result = compute_credit(grade, **payload, shaped=True)
    assert result["gains"] == pytest.approx([1/3, 1/3, 1/3, 0])
    assert result["row_splits"] == 1
    assert compute_credit(grade, **payload, shaped=False)["eligible"] == [False, False, True, False]
    grade, payload = row_payload(["AB", "A", "AC", "ABC"], opening="A")
    result = compute_credit(grade, **payload, shaped=True)
    assert result["gains"] == [0, 0, .5, .5, 0]
    assert result["eligible"] == [False, False, True, True, False]
    assert result["protected_writes"] == 2


def test_split_respects_multiplicity_and_does_not_create_more_progress():
    doubled = ROWS.replace('["A", "B", "C"]', '["A", "A", "B"]')
    grade, payload = row_payload(["A", "AB", "AAB"], source=doubled)
    result = compute_credit(grade, **payload, shaped=True)
    assert result["gains"] == pytest.approx([1/3, 1/3, 1/3, 0])
    grade, payload = row_payload(["A", "AB"])
    assert compute_credit(grade, **payload, shaped=True)["status"] == "zero"


@pytest.mark.parametrize("variant", ["alternative", "predicates", "unstable", "cleanup"])
def test_ambiguous_row_evidence_keeps_assertion_and_neutral_siblings(variant):
    source = ROWS
    if variant == "alternative":
        source = source.replace('{"ids": proof}', '{"ids": proof, "_matched_branch": 1}')
    elif variant == "predicates":
        source = source.replace("expected=expected", "expected=[{'id':'any'}]*3")
    elif variant == "unstable":
        source = source.replace("expected=expected", "expected=expected[1:] if not passed else expected")
    stages = ["A", "ABCX", "ABC"] if variant == "cleanup" else ["A", "AB", "ABC"]
    grade, payload = row_payload(stages, source=source)
    result = compute_credit(grade, **payload, shaped=True)
    assert result["gains"] == [0, 0, 1, 0]
    assert result["eligible"] == [False, False, True, False]
    assert result["row_splits"] == 0


@pytest.mark.parametrize("error", ['{"ok": false}', '{"error":"missing"}', 'Unknown function x', 'Invalid JSON in arguments x'])
def test_failed_calls_cannot_get_credit_even_when_trace_grader_is_weak(error):
    grade, payload = prepare([("read", None, error)])
    result = compute_credit(grade, **payload)
    assert result["mass"] == 0
    assert result["eligible"] == [False, False]


@pytest.mark.parametrize("key", ["damage", "forbidden"])
def test_hard_gate_rejects_every_step(key):
    grade, payload = prepare([("write", desk(True, True, **{key: True}), "{}")])
    assert compute_credit(grade, **payload) == {"status": "hard_gate"}


def test_unverified_or_partial_evidence_falls_back_without_changing_outcome(monkeypatch):
    grade, payload = prepare([("set", desk(True), "{}")])
    assert compute_credit(grade, **payload)["status"] == "zero"
    assert compute_credit(grade, **payload, shaped=True)["gains"] == [.25, 0]
    assert compute_credit(grade, **dict(payload, updates=[]))["status"] == "unaligned"
    assert compute_credit(grade, **dict(payload, updates=[None]), shaped=True)["status"] == "state_mismatch"
    assert compute_credit(grade, **dict(payload, trajectory=payload["trajectory"][:-1]))["status"] == "no_final"
    bad = dict(payload["expected"], coarse_reward=.1)
    assert compute_credit(grade, **dict(payload, expected=bad))["status"] == "terminal_mismatch"
    grade = compile_grade_fcn(GRADE.replace('    s =', '    if not trajectory: raise ValueError("empty")\n    s ='))
    assert compute_credit(grade, **payload, shaped=True)["status"] == "prefix_error"
    monkeypatch.setattr("src.rewards.step_credit.MAX_DELTA_BYTES", 1)
    trace = StepTrace({"desk": desk()})
    trace.append("desk", desk(True))
    assert not trace.updates and trace.error == "snapshot_budget"


def test_policy_only_boosts_supported_actions_with_per_token_and_total_limits():
    valid = supported_spans([(0, 1), (2, 3), (3, 5), (6, 7)],
                            {"gains": [.1, .4, 0, .25], "eligible": [True, True, True, False]},
                            {"malformed_tool_call_spans": [(1, 3)]}, [1, 0, 1, 1, 1, 0, 1])
    assert valid == [(0, 1, .1)]
    tilt = evidence_tilt(valid, 7, 5, .25)
    assert tilt[0][2] == pytest.approx(.02 * 5 * .1)
    assert evidence_tilt(valid, 100, 80, .25)[0][2] == pytest.approx(.25 * .1)
    assert evidence_tilt(valid, 7, 5, 0) == []
    for invalid in ([(1, 5, .5), (4, 6, .3)], [(2, 7, .5)], [(2, 3, 1.1)],
                    [(2, 3, float("nan"))], [(2, 3, 0)], [(1, 6, .25)]):
        with pytest.raises(ValueError):
            evidence_tilt(invalid, 6, 4, .25)


def test_long_correct_delivery_is_not_the_donor_and_ambiguous_reply_is_neutral():
    earned = [(0, 20, .5), (55, 555, .25)]
    weights = evidence_tilt(earned, 555, 555, .25)
    assert [(a, b) for a, b, z in weights if z > 0] == [(0, 20), (55, 555)]
    assert sum((b - a) * z for a, b, z in weights) <= .02 * 555 * .75
    assert weights[0][2] * 20 == pytest.approx(2 * weights[1][2] * 500)
    result = {"gains": [.5, 0], "eligible": [True, True], "final_gain": 0}
    assert supported_spans([(0, 2), (2, 10)], result, {}, [1] * 10) == [(0, 2, .5)]


@pytest.mark.parametrize("override", [
    {"reward_step_mode": "on"}, {"reward_step_weight": float("nan")}, {"reward_step_weight": -1},
    {"advantage_estimator": "ppo"}, {"rewards_normalization": False}, {"normalize_advantages": True},
    {"use_opd": True}, {"n_samples_per_prompt": 1},
])
def test_disallow_unchecked_policy_modes(override):
    args = dict(reward_step_mode="apply", advantage_estimator="grpo", rewards_normalization=True)
    with pytest.raises(ValueError):
        step_settings(SimpleNamespace(**{**args, **override}))


@pytest.mark.parametrize("case", ["transfer", "known", "guessed", "same_turn", "blocked", "not_saved"])
def test_read_link_conserves_mass_and_needs_new_retained_evidence(case):
    fields = {} if case == "not_saved" else {"order": "ORD-1214"}
    grade, payload = prepare([("find", None, '{"order":"ORD-1214"}'), ("finish", desk(True, True, **fields), "{}")])
    payload["trajectory"][1]["arguments"] = {"order": "ORD-1214"}
    context = {"share": .15, "turns": [0, 0 if case == "same_turn" else 1],
               "actions": [["ORD-1214"] if case == "guessed" else [], ["ORD-1214"]],
               "known": ["ORD-1214"] if case == "known" else []}
    result = compute_credit(grade, **payload, link_context=context, blocked=[0] if case == "blocked" else [])
    assert result["mass"] == pytest.approx(.5)
    if case == "transfer":
        assert result["links"] == [(0, 1, .075)]
        assert result["gains"] == pytest.approx([.075, .425, 0])
    else:
        assert not result["links"]
        assert result["eligible"] == [False, True, False]
        assert result["gains"] == [0, .5, 0]


@pytest.mark.parametrize("case", [
    "transfer", "off", "preexisting", "echo", "not_saved", "blocked", "failed", "same_turn",
    "malformed", "blocked_target", "expired", "reused", "foreign", "missing_result",
])
def test_prerequisites_require_a_live_new_local_id_and_direct_consumer(case):
    token = "DRAFT-2019"
    state = desk(draft=token)
    steps = [("prepare", desk() if case == "not_saved" else state, '{"draft":"DRAFT-2019"}')]
    if case in ("expired", "reused"):
        steps.append(("remove", desk(), "{}"))
    if case == "reused":
        steps.append(("restore", state, '{"draft":"DRAFT-2019"}'))
    steps.append(("commit", desk(True, True), "{}"))
    grade, payload = prepare(steps, initial=state if case == "preexisting" else None)
    if case == "foreign":
        payload["initial"]["other"] = {}
        payload["final"]["other"] = state
        payload["updates"][0] = ("other", state)
    if case == "failed":
        payload["trajectory"][0]["result"] = '{"error":"failed to create"}'
    if case == "missing_result":
        payload["trajectory"][0]["result"] = "bad json"
    if case == "echo":
        payload["trajectory"][0]["arguments"] = {"draft": token}
    payload["trajectory"][-2]["arguments"] = {"draft": token}
    turns = list(range(len(steps)))
    if case == "same_turn":
        turns[-1] = 0
    if case == "malformed":
        turns[-1] = True
    ctx = dict(share=0., prerequisite_share=.10 if case != "off" else 0.,
               actions=[[] for _ in set(turns)], turns=turns)
    blocked = {"blocked": [0], "blocked_target": [1]}.get(case, [])
    direct = compute_credit(grade, **payload, blocked=blocked)
    result = compute_credit(grade, **payload, blocked=blocked, link_context=ctx)
    assert result["status"] == "ok"
    assert result["mass"] == pytest.approx(direct["mass"])
    if case == "transfer":
        assert result["prerequisites"] == [(0, 1, .05)]
        assert result["gains"] == pytest.approx([.05, .45, 0])
    else:
        assert not result["prerequisites"]
        assert result["gains"] == direct["gains"]


def test_prerequisite_budget_split_with_read_links_and_no_recursive_credit():
    grade, payload = prepare([
        ("stage", desk(stage="STAGE-001"), '{"stage":"STAGE-001"}'),
        ("start", desk(first="FIRST-002"), '{"first":"FIRST-002"}'),
        ("start", desk(first="FIRST-002", second="SECOND-003"), '{"second":"SECOND-003"}'),
        ("lookup", None, '{"source":"INPUT-004"}'),
        ("commit", desk(True, True, source="INPUT-004"), "{}"),
    ])
    payload["trajectory"][1]["arguments"] = {"stage": "STAGE-001"}
    payload["trajectory"][4]["arguments"] = {"items": ["FIRST-002", "SECOND-003"], "source": "INPUT-004"}
    context = dict(share=.15, prerequisite_share=.10, known=[], turns=list(range(5)), actions=[[]] * 5)
    result = in_worker(dict(payload, code=GRADE, link_context=context))
    assert result["prerequisites"] == [[1, 4, .025], [2, 4, .025]]
    assert result["links"] == [[3, 4, .075]]
    assert result["gains"] == pytest.approx([0, .025, .025, .075, .375, 0])
    assert result["mass"] == pytest.approx(.5)
    with pytest.raises(ValueError, match="share"):
        compute_credit(grade, **payload, link_context=dict(context, prerequisite_share=.11))


@pytest.mark.parametrize("share", [-.1, True, float("nan"), .26, .11, "0"])
def test_prerequisite_configuration_bounds(share):
    with pytest.raises(ValueError, match="prerequisite_share"):
        step_settings(SimpleNamespace(reward_step_link_share=.15, reward_step_prerequisite_share=share))


def test_prerequisites_require_untruncated_observations():
    with pytest.raises(ValueError, match="complete tool results"):
        step_settings(SimpleNamespace(reward_step_mode="shadow", reward_step_prerequisite_share=.1,
                                      max_tool_response_length=1024))


def test_prerequisite_audit_ignores_flat_and_partial_groups_and_rejects_receipt_drift():
    from scripts.analysis.audit_prerequisite_credit import active_records, summarize
    from src.rewards.step_credit import STEP_CREDIT_VERSION

    refs = [dict(task_id="t", rep=i, credit_version=STEP_CREDIT_VERSION, trajectory_sha256=str(i),
                 changes=[0], status="verified", term="completed", step_status="ok", success=False, shaped=s)
            for i, s in enumerate([0, .5, .5, 1, 1, 1, 1, 1])]
    plan = active_records(refs, {"t"})
    assert set(plan) == {("t", 0), ("t", 3)} and not active_records(refs[1:], {"t"})
    records = [dict(task_id="t", rep=i, trajectory_sha256=str(i), share=.1, version="v",
                    mass=.5, links=[], writes=[dict(i=0, before=.5, after=.5, delta=.2)]) for i in (0, 3)]
    stats = summarize(records, plan, .1, "v")["0"]
    assert stats["direct"] == stats["v2"] and stats["added"]["precision"] is None
    for bad in (records[:1], records * 2, [records[0], dict(records[1], writes=[])],
                [records[0], dict(records[1], version="old")]):
        with pytest.raises(ValueError):
            summarize(bad, plan, .1, "v")


def test_visible_delivery_link_and_neutral_reads():
    grade = compile_grade_fcn(GRADE)
    grade.delivery = [{"check": "facts", "assertion": "ids", "key": "id", "fields": {"id": "id"},
                       "expected": [{"id": "ORD-1111"}]}]
    grade, payload = prepare([("find", None, '{"id":"ORD-1111"}'), ("check", None, "{}")],
                             grade=grade, final="ORD-1111")
    context = {"share": .15, "turns": [0, 1], "actions": [[], []], "known": []}
    result = compute_credit(grade, **payload, link_context=context)
    assert result["gains"] == pytest.approx([.05, 0, .85/3])
    assert result["eligible"] == [True, False, True]
    assert result["mass"] == pytest.approx(1/3)


@pytest.mark.parametrize("parallel", [False, True])
@pytest.mark.parametrize("also", ['{"order":"ORD-1214"}', '{"note":"About ORD-1214 today"}'])
def test_ambiguous_read_keeps_credit_with_the_write_in_both_orders(parallel, also):
    pair = [("lookup", None, '{"order":"ORD-1214"}'), ("inspect", None, also)]
    for reads in [pair, pair[::-1]]:
        grade, payload = prepare(reads + [("finish", desk(True, True, order="ORD-1214"), "{}")])
        payload["trajectory"][2]["arguments"] = {"order": "ORD-1214"}
        turns = [0, 0, 1] if parallel else [0, 1, 2]
        context = dict(share=.15, turns=turns, actions=[[] for _ in range(max(turns) + 1)], known=[])
        result = compute_credit(grade, **payload, link_context=context)
        assert result["links"] == []
        assert result["gains"] == [0, 0, .5, 0]


def test_an_echo_from_a_query_that_needed_the_id_does_not_supersede_its_source():
    grade, payload = prepare([("lookup", None, '{"order":"ORD-1214"}'),
                              ("inspect", None, '{"order":"ORD-1214"}'),
                              ("finish", desk(True, True, order="ORD-1214"), "{}")])
    for i in (1, 2):
        payload["trajectory"][i]["arguments"] = {"order": "ORD-1214"}
    context = dict(share=.15, turns=[0, 1, 2], actions=[[], ["ORD-1214"], ["ORD-1214"]], known=[])
    result = compute_credit(grade, **payload, link_context=context)
    assert result["links"] == [(0, 2, .075)]
    assert result["gains"] == pytest.approx([.075, 0, .425, 0])
    for malformed in ([0, 2, 1], [0, 0, 2], [0, False, 1]):
        assert not compute_credit(grade, **payload, link_context=dict(context, turns=malformed))["links"]


def test_k4_pilot_never_reads_its_complement_and_counts_tasks_once():
    from scripts.analysis.summarize_credit import group_opportunity

    passed = dict(status="verified", input_sha256="t", grade_fcn_sha256="g", tools_sha256="m",
                  term="completed", difficulty="hard", success=True, coarse=1., shaped=1.,
                  step_status="ok", mass=1., links=[], usage={"prompt_tokens": 60, "completion_tokens": 10})
    failed = dict(passed, success=False, coarse=0., shaped=0., step_status="hard_gate")
    replay = {(t, i): passed.copy() for t in ("a", "b") for i in range(8)}
    replay["a", 0] = failed
    replay["b", 0]["term"] = "length"
    report = group_opportunity(["a", "b"], replay)
    assert report["complete"] == report["excluded_unfinished"] == 1
    assert [report["uniform"][k]["shaped"] for k in (2, 4, 8)] == [.25, .5, 1.]
    split = report["disjoint_pilot_k4"]
    assert split["all_pass"]["subsets"] == split["mixed_pass"]["subsets"] == 35
    assert split["all_pass"]["supported"] == 1 and split["mixed_pass"]["supported"] == 0
    fixed = report["first_four_predict_last_four"]
    assert fixed["strata"]["hard"]["pilot_active"] == 1
    assert fixed["priority"]["shaped"] == fixed["uniform"]["shaped"] == 0
    assert fixed["priority"]["completion"] == 40
    assert fixed["priority"]["active_per_million_completion"] == 0
    replay = {("a", i): failed.copy() for i in range(8)}
    replay["a", 0].update(step_status="ok", mass=.25, links=[[0, 1, .01]], shaped=.25)
    extra = group_opportunity(["a"], replay)["uniform"][4]
    assert extra["added"] == extra["linked"] == .5 and extra["supported_attempt_fraction"] == .125
    replay["a", 1]["tools_sha256"] = "changed"
    with pytest.raises(ValueError, match="Inconsistent K8"):
        group_opportunity(["a"], replay)


def test_lagged_queue_bounds_rare_pilots_without_reweighting_difficulty():
    from scripts.analysis.summarize_credit import lagged_mix

    one = [(True, dict(shaped=True, hard=True))]
    others = [(False, dict(shaped=False, hard=True))] * 9
    flat = [(False, dict(shaped=False, hard=False))] * 10
    report = lagged_mix({"hard": one + others, "easy": flat})
    assert report["max_ratio"] == pytest.approx(3)
    assert report["min_ratio"] >= .5
    assert report["uniform"]["hard"] == pytest.approx(.5)
    assert report["priority"]["hard"] == pytest.approx(.5)
    assert report["priority"]["shaped"] == pytest.approx(.15)
    assert report["task_mass_ess"] < 20
    assert lagged_mix({}) is None


def test_transfer_diagnostics_recover_each_step_not_only_the_total():
    from scripts.analysis.summarize_credit import compare_links

    direct = dict(status="verified", term="completed", success=True, coarse=1., shaped=1.,
                  input_sha256="x", tools_sha256="t", grade_fcn_sha256="g", trajectory_sha256="e",
                  state_sha256="s", actions_sha256="a", collateral=True, constraints=0, missed=0,
                  step_status="ok", n_calls=2, invalid=[], failed=[], changes=[1], link_share=.15,
                  links=[], positive=[(1, "update", 1.)], mass=1., eligible=[False, True, True],
                  read_gain=0., direct_read_gain=0.)
    first = dict(direct, eligible=[True, True, True], links=[(0, 1, .15)], read_gain=.15,
                 positive=[(0, "lookup", .15), (1, "update", .85)])
    stats = compare_links({0: first}, {0: direct})
    assert stats["compared"] == stats["changed_links"] == 1 and not stats["treatment_links"]
    with pytest.raises(ValueError, match="Direct credit"):
        compare_links({0: first}, {0: dict(direct, positive=[(2, "final_reply", 1.)])})
    with pytest.raises(ValueError, match="Nonconservative"):
        compare_links({0: dict(first, links=[(0, 1, .20)])}, {0: direct})
    with pytest.raises(ValueError, match="Replay drift"):
        compare_links({0: first}, {0: dict(direct, state_sha256="wrong")})
    with pytest.raises(ValueError, match="Replay drift"):
        compare_links({0: first}, {0: dict(direct, grade_report_sha256="wrong")})
    bad = dict(direct, status="grade_mismatch")
    with pytest.raises(ValueError, match="Disputed"):
        compare_links({0: bad}, {0: dict(bad, report_drift=["delivery"])})


def test_student_replay_compares_shadow_and_actor_evidence_not_timing():
    from scripts.analysis.audit_student_credit import same_feedback

    shadow = dict(status="ok", active=True, mass=.75, relative_l1=.012, seconds=1.5, worker_seconds=.8)
    assert same_feedback(shadow, dict(shadow, seconds=4.3, queue_seconds=.45))
    assert not same_feedback(shadow, dict(shadow, relative_l1=.011))
    assert not same_feedback(shadow, dict(shadow, status="timeout"))


def test_environment_opening_drift_disables_credit():
    trace = StepTrace({"desk": desk()})
    trace.check_opening("desk", desk(True))
    assert trace.error == "opening_drift"


def test_omission_keeps_arguments_not_observations_and_uses_a_clean_world():
    from scripts.analysis.audit_supervised_path import equivalent, evaluate_path, signature
    from scripts.analysis.audit_write_ablation import run_fixed

    class Manager:
        def __init__(self):
            self.clients = {}

        def resolve_server(self, name):
            return "desk"

        def get_or_create_client(self, client, state):
            self.clients[client] = state

        def call_tool(self, client, name, args):
            state = self.clients[client]
            if name == "open":
                state["open"] = args["id"]
            elif name == "fill":
                if state.get("open") != args["id"]:
                    return '{"error":"not open"}'
                state.update(a=True, b=True)
            return "{}"

        def close_client(self, client):
            return self.clients.pop(client)

    manager = Manager()
    initial = {"desk": desk()}
    grade = compile_grade_fcn(GRADE)
    actions = [{"call_id": i * 2, "name": name, "arguments": {"id": "x"}, "result": "{}"}
               for i, name in enumerate(("open", "fill", "read"))]
    actions.append({"name": "final_reply", "result": "done", "arguments": None, "call_id": 6})
    base, world, changed, errors = run_fixed(manager, grade, initial, actions)
    assert base.success and world["desk"]["a"] and not changed and not errors
    rec = {"state_sha256": signature(world), "grade_report_sha256": signature(base.to_dict())}
    assert equivalent(evaluate_path(manager, grade, initial, actions, set(), rec))
    labels = evaluate_path(manager, grade, initial, actions, {0}, rec)
    assert not equivalent(labels) and not labels["success"] and labels["new_errors"] == 1
    assert not equivalent(dict(labels, success=True, same_report=True))
    missed, world, changed, errors = run_fixed(manager, grade, initial, actions, omit=0)
    assert not missed.success and changed == errors == 1
    assert initial == world == {"desk": desk()} and actions[1]["result"] == "{}"
    assert manager.clients == {}
    with pytest.raises(ValueError, match="Missing final reply"):
        run_fixed(manager, grade, initial, actions[:-1])


def test_legacy_bool_probe_never_changes_live_parser_or_unknown_literals():
    from scripts.analysis.audit_student_credit import Hard10Parser, generations
    from src.tools.tool_parser import Qwen35ToolParser

    assert Hard10Parser._coerce("False", ["boolean", "null"]) is False
    assert Hard10Parser._coerce("bad", "boolean") == "bad"
    assert Hard10Parser._coerce("True", ["boolean", "string"]) == "True"
    assert type(Hard10Parser._coerce("2100.00", "number")) is int
    assert Qwen35ToolParser._coerce("False", "boolean") == "False"
    sample = {"tokens": [9, 10, 11, 12, 13, 14], "response_length": 5, "loss_mask": [1, 1, 0, 0, 1]}
    assert list(generations(sample)) == [(0, [10, 11]), (4, [14])]
    with pytest.raises(ValueError):
        list(generations(dict(sample, loss_mask=[1])))
