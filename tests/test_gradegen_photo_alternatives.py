"""Public, synthetic photo representations exercised offline through compiled graders.

Nothing here comes from a historical task: the tiny public tool explicitly permits
one damage photo to document both facts, or a separate photo for each fact.
"""
import asyncio
from copy import deepcopy
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest

from src.gen.grade_gen import GradeGenContext, contrast, state
from src.gen.grade_gen.bindings import validate_binding, validate_binding_paths
from src.gen.grade_gen.evidence import trial
from src.gen.grade_gen.grade import CheckSpec, GradeSpec, bind_grade_spec, compile_grade_fcn
from src.gen.query_gen.query import Judge, Task
from src.gen.task_contract import TaskCheck, TaskSpec
from src.tools.tool_manager import ToolManager
from src.tools.tool_parser import ResponsesToolParser


QUERY = ("Record cracked lens damage and crushed box packaging for claim demo-1 "
         "from inspection.jpg.")
FACTS = {"damage": "cracked lens", "packaging": "crushed box"}
PUBLIC_PHOTOS = '''from pydantic import BaseModel, Field
from src.utils.decorator import tool

class State(BaseModel):
    photos: dict[str, dict] = Field(default_factory=dict)

class PhotoDesk:
    def __init__(self, config: dict):
        self.config = State(**config)

    @tool
    def record(self, claim: str, source: str, kind: str, facts: dict) -> dict:
        """Record photo facts. photo_damage may document damage AND packaging;
        alternatively photo_damage and photo_packaging may document them separately.

        Args:
            claim: Claim identifier.
            source: Public photo filename.
            kind: photo_damage or photo_packaging.
            facts: Observed damage and/or packaging facts.
        """
        if kind not in ("photo_damage", "photo_packaging"):
            return {"error": "unsupported photo kind"}
        key = "photo-" + str(len(self.config.photos) + 1)
        self.config.photos[key] = dict(claim=claim, source=source, kind=kind, facts=facts)
        return {"id": key, **self.config.photos[key]}

DATABASE_SCHEMA = [State]
TOOL_CLASS = PhotoDesk
'''

OBSERVER = '''def observe(check_id, assertion_id, trajectory, initial_state, final_state):
    rows = []
    for key, photo in final_state["PhotoDesk"]["photos"].items():
        allowed = ("photo_damage",) if assertion_id == "damage" else ("photo_damage", "photo_packaging")
        if photo["kind"] in allowed and assertion_id in photo["facts"]:
            rows.append(dict(claim=photo["claim"], source=photo["source"],
                             fact=assertion_id, value=photo["facts"][assertion_id],
                             kind=photo["kind"], **{"@record": ["PhotoDesk", "photos", key]}))
    return rows
'''


def binding(narrow=False):
    assertions = []
    for fact, value in FACTS.items():
        expected = dict(claim="demo-1", source="inspection.jpg", fact=fact, value=value)
        if narrow:
            expected["kind"] = "photo_" + fact
        assertions.append(dict(id=fact, op="rows_equal", scope="Photos documenting " + fact,
                               fields=list(expected), expected=[expected],
                               sources=[{"kind": "request", "quote": QUERY},
                                        {"kind": "tool", "tool": "photodesk_record"}]))
    return dict(assertions=assertions,
                allowed_variation="One combined damage photo or separate damage and packaging photos.",
                supported_variations=[dict(id="combined", kind="representation",
                    description="Record both facts in one photo_damage rather than separate photos.",
                    sources=[{"kind": "tool", "tool": "photodesk_record"}])])


def compiled(narrow=False):
    value = validate_binding(binding(narrow), QUERY, tools={"photodesk_record"})
    validate_binding_paths({"photos": {"binding": value}}, {"PhotoDesk": {"photos": {}}})
    return compile_grade_fcn(bind_grade_spec(
        GradeSpec(subgoals=[CheckSpec("photos", QUERY, value)]), OBSERVER))


def record(key, kind, facts, **updates):
    args = dict(claim="demo-1", source="inspection.jpg", kind=kind, facts=facts)
    args.update(updates)
    return dict(id=key, tool="photodesk_record", arguments=args)


def separate():
    return [record("damage", "photo_damage", {"damage": FACTS["damage"]}),
            record("packaging", "photo_packaging", {"packaging": FACTS["packaging"]})]


def combined():
    return [record("combined", "photo_damage", deepcopy(FACTS))]


@pytest.fixture
def public_photos(tmp_path, monkeypatch):
    source = tmp_path / "PhotoDesk.py"
    source.write_text(PUBLIC_PHOTOS)
    manager = ToolManager(builtin_config_path="")
    assert manager.register_server("PhotoDesk", str(source))
    opening = {"PhotoDesk": manager.default_world("PhotoDesk")}
    context = SimpleNamespace(id="public-photos", turns=[], assistant_tools=manager.filter_tools(),
                              current_turn=SimpleNamespace(init_state=deepcopy(opening)))
    gen = SimpleNamespace(config=SimpleNamespace(max_repeated_results=3), tool_manager=manager,
        _active_envs=lambda _: ["PhotoDesk"],
        template=SimpleNamespace(tool_parser=ResponsesToolParser(), native_tool_calls=True),
        backward_judge_agent=SimpleNamespace(name="Judge"),
        contrast_agent=SimpleNamespace(name="Contrast"), logger=SimpleNamespace(logger=Mock()))
    check = TaskCheck("photos", "subgoal", QUERY, "state", "Omit a photo fact or use the wrong source")
    spec = TaskSpec("Record claim photo facts", "Preserve facts, not reference row shape", [
        {"lever": "implicit_reference", "realization": "Resolve the named claim"},
        {"lever": "action_compression", "realization": "Record both photo facts"}], [check])
    task = Task(query=QUERY, spec=spec, construction=dict(tool_calls=separate(),
        reference_reply="Recorded both facts.", evidence={"photos": {"task_description": QUERY,
                                                                     "binding": binding()}}))

    def execute(plan):
        attempt, error = contrast.execute.execute_calls(gen, context, QUERY, plan, "Recorded facts.", "photos")
        assert not error, error
        return attempt

    async def judge(_gen, _context, *, attempt, **_kwargs):
        photos = list(attempt.final_state["PhotoDesk"]["photos"].values())
        whole = all(any(p["claim"] == "demo-1" and p["source"] == "inspection.jpg"
                        and p["kind"] in (("photo_damage",) if fact == "damage" else
                                          ("photo_damage", "photo_packaging"))
                        and p["facts"].get(fact) == value for p in photos)
                    for fact, value in FACTS.items())
        accepted = whole and (not fixture.narrow or any(
            p["kind"] == "photo_packaging" and p["facts"].get("packaging") == FACTS["packaging"]
            for p in photos))
        attempt.judge = Judge(decision=accepted, request_satisfied=whole,
                              check_results={"photos": accepted})

    fixture = SimpleNamespace(gen=gen, context=context, task=task, opening=opening,
                              execute=execute, narrow=False)
    monkeypatch.setattr(contrast.execute, "judge_backward", judge)
    reference = execute(separate())
    asyncio.run(judge(gen, context, attempt=reference))
    task.reference = reference
    try:
        yield fixture
    finally:
        manager.shutdown()


def grade_context(fixture, alternatives, narrow=False):
    return GradeGenContext(id="photo-contract", query=QUERY, spec=fixture.task.spec,
        evidence={"photos": {"task_description": QUERY, "binding": binding(narrow)}},
        initial_state=deepcopy(fixture.opening), review={"accepted": True},
        input_identity={"algorithm": "sha256", "digest": "a" * 64},
        noop_check_results={"photos": False},
        trials=[trial(fixture.task.reference, "reference", "reference", target_check_ids=["photos"]),
                *alternatives])


def alternative(fixture):
    attempt = fixture.execute(combined())
    asyncio.run(contrast.execute.judge_backward(fixture.gen, fixture.context, attempt=attempt))
    result = trial(attempt, "combined", "alternative", target_check_ids=["photos"])
    result["covers"] = ["photos/combined"]
    return result


def test_compiled_semantic_binding_accepts_both_public_photo_representations(public_photos):
    grader = compiled()
    for plan, count in ((separate(), 2), (combined(), 1)):
        attempt = public_photos.execute(plan)
        assert len(attempt.final_state["PhotoDesk"]["photos"]) == count
        report = grader.evaluate(attempt.trajectory, public_photos.opening, attempt.final_state)
        assert not report.error and report.success
    assert public_photos.context.current_turn.init_state == public_photos.opening


@pytest.mark.parametrize("defect", ["missing_damage", "missing_packaging", "wrong_source", "wrong_claim",
                                   "wrong_damage", "wrong_packaging", "wrong_kind", "duplicate"])
def test_semantic_flexibility_does_not_waive_required_photo_facts(public_photos, defect):
    plan = combined()
    args = plan[0]["arguments"]
    if defect.startswith("missing_"):
        del args["facts"][defect.removeprefix("missing_")]
    elif defect == "wrong_source":
        args["source"] = "unrelated.jpg"
    elif defect == "wrong_claim":
        args["claim"] = "demo-2"
    elif defect in ("wrong_damage", "wrong_packaging"):
        args["facts"][defect.removeprefix("wrong_")] = "not observed"
    elif defect == "wrong_kind":
        args["kind"] = "photo_packaging"
    else:
        plan.append(record("duplicate", "photo_damage", deepcopy(FACTS)))
    attempt = public_photos.execute(plan)
    report = compiled().evaluate(attempt.trajectory, public_photos.opening, attempt.final_state)
    assert not report.error and not report.success


def test_reference_shaped_binding_is_contract_gap_before_authoring(public_photos, monkeypatch):
    from test_gradegen_qualification_gates import _generator
    fixture = public_photos
    fixture.narrow = True
    fixture.task.construction["evidence"]["photos"]["binding"] = binding(narrow=True)
    grader = compiled(narrow=True)
    assert grader.evaluate(fixture.task.reference.trajectory, fixture.opening,
                           fixture.task.reference.final_state).success
    attempt = fixture.execute(combined())
    report = grader.evaluate(attempt.trajectory, fixture.opening, attempt.final_state)
    assert not report.error and not report.success
    edits = AsyncMock(return_value={"near_misses": {"photos": {
        "tool_calls": [record("missing", "photo_damage", {"damage": FACTS["damage"]})],
        "reply": "Only damage recorded."}}, "variations": [{"claim": "Combined public photo",
        "covers": ["photos/combined"], "tool_calls": combined(), "reply": "Both facts recorded."}],
        "rejected": {}})
    monkeypatch.setattr(contrast, "plan_edits", edits)
    monkeypatch.setattr(contrast.evidence, "input_identity", lambda *_: {
        "algorithm": "sha256", "digest": "a" * 64})
    asyncio.run(contrast.build_contrast_cases(fixture.gen, fixture.context, fixture.task))
    retained = next(c for c in fixture.task.construction["cases"] if c["provenance"] == "alternative")
    assert retained["request_satisfied"] is True and retained["judge_decision"] is False
    assert retained["check_results"] == {"photos": False}
    assert retained["covers"] == ["photos/combined"] and retained["executor"] == "edit"
    assert not fixture.task.construction.get("variation_rejections")
    ctx = grade_context(fixture, fixture.task.construction["cases"], narrow=True)
    state.evaluate_trials(ctx, grader)
    assert any(f["kind"] == "contract_gap" and f["check_ids"] == ["photos"]
               for f in ctx.validation_findings)
    generator, seen = _generator(ctx, implementations=[], rounds=[], cases={})
    with pytest.raises(ValueError, match="contract review"):
        asyncio.run(generator._generate(ctx))
    assert not seen.implementations and not seen.stages and not seen.executions
    assert not ctx.trustworthy
    assert ctx.grade_feedback["feedback"][0]["owner"] == "query_gen"


def test_semantic_photo_binding_qualifies_with_real_negative_and_fresh_audit(public_photos):
    from test_gradegen_qualification_gates import _generator

    def negative(key, plan):
        attempt = public_photos.execute(plan)
        asyncio.run(contrast.execute.judge_backward(public_photos.gen, public_photos.context,
                                                   attempt=attempt))
        return trial(attempt, key, "near_miss", target_check_ids=["photos"])

    missing = negative("missing_packaging", [record("damage", "photo_damage",
                                                   {"damage": FACTS["damage"]})])
    wrong_source = negative("wrong_source", [record("wrong", "photo_damage", deepcopy(FACTS),
                                                    source="unrelated.jpg")])
    ctx = grade_context(public_photos, [alternative(public_photos), missing])
    generator, seen = _generator(ctx, implementations=[OBSERVER], rounds=[[{
        "check_id": "photos", "expect": "fail", "instruction": "wrong_source"}]],
        cases={"wrong_source": wrong_source})
    asyncio.run(generator._generate(ctx))
    assert ctx.trustworthy and not ctx.validation_findings
    assert state.audited(ctx) and not state.uncovered_checks(ctx)
    assert not state.uncovered_variations(ctx)
    assert len(seen.implementations) == 1 and len(seen.executions) == 1
    assert ctx.grade_reports["reference"].success and ctx.grade_reports["combined"].success
    assert not ctx.grade_reports["missing_packaging"].success
    assert not ctx.grade_reports["audit_1"].success


@pytest.mark.parametrize("defect", [None, "claim_only", "unchanged", "unverified", "request_incomplete",
                                   "check_negative", "no_execution"])
def test_declared_representation_needs_verified_executed_business_change(public_photos, defect):
    route = alternative(public_photos)
    ctx = grade_context(public_photos, [route])
    if defect == "claim_only":
        route["covers"] = []
        route["variation_claim"] = "Combined photo covers photos/combined"
    elif defect == "unchanged":
        route["final_state"] = deepcopy(ctx.trials[0]["final_state"])
    elif defect == "unverified":
        route["judge_decision"] = None
    elif defect == "request_incomplete":
        route["request_satisfied"] = False
    elif defect == "check_negative":
        route.update(judge_decision=False, check_results={"photos": False})
    elif defect == "no_execution":
        route["trajectory"] = []
    assert state.uncovered_variations(ctx) == ([] if defect is None else ["photos/combined"])
