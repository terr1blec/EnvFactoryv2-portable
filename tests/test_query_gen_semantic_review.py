"""Review packet boundaries, not automated natural-language entailment proofs."""

import pytest

from src.gen.query_gen.review import parse_review
from src.gen.task_contract import parse_task_spec
from src.utils.decorator import ModelOutputValidationError


def _case():
    request = "Open a repair for WO-7 copying the signed inspection's defect and damaged-piece count."
    spec = parse_task_spec({
        "goal": "Record the inspected defect for repair",
        "rationale": "The signed inspection supplies the material defect facts",
        "levers": [],
        "checks": [{
            "id": "repair", "intent": "The open repair records the inspected defect and damaged-piece count",
            "evidence_kind": "state", "mistake": "Open a repair with unrelated defect content",
        }],
    }, authoring=True)
    fields = ["work_order_id", "location", "defect", "damaged_count", "status"]
    evidence = {"repair": {
        "task_description": request,
        "basis": "Desk_get_inspection exposes signed inspection INSP-9 for WO-7",
        "binding": {
            "assertions": [{
                "id": "facts", "op": "rows_equal", "scope": "The repair for work order WO-7",
                "fields": fields,
                "expected": [{"work_order_id": "WO-7", "location": "east corridor",
                              "defect": "Lower panel cracked", "damaged_count": 2, "status": "open"}],
                "sources": [{"kind": "request", "quote": request},
                            {"kind": "initial", "env": "Desk", "path": ["inspections", "INSP-9"],
                             "tool": "Desk_get_inspection"}],
            }],
            "mutations": [{"env": "Desk", "collection": "repairs", "fields": [[field] for field in fields],
                           "create": True, "delete": False,
                           "reason": "Create the requested repair with the signed inspection's facts"}],
            "allowed_variation": "Any authorized route; allocated record spelling and optional bookkeeping may vary",
        },
    }}
    packet = {
        "checks": [{"check_id": "repair", "verdict": "ok", "problem": ""}],
        "levers": [],
        "quality": {"family": "routine_execution", "presentation": "short_request", "naturalness": "",
                    "intent_drift": "", "decision_delta": "", "choices": [], "goal_narrowing": ""},
        "clauses": [{
            "sentence": 1, "kind": "obligation", "coverage": "covered", "assertions": {"repair": {"facts": list(fields)}},
            "evidence_modes": ["state"], "satisfiable": "yes", "exceptions": [],
            "mandatory_fields": {f"Desk.repairs.{field}": ["repair", "facts", field] for field in fields},
            "why": "facts compares the signed inspection's defect and count on the identified open repair",
            "problem": "", "violation": "",
        }],
    }
    return spec, request, evidence, packet


def _remove_comparison(evidence, packet, field):
    assertion = evidence["repair"]["binding"]["assertions"][0]
    assertion["fields"].remove(field)
    del assertion["expected"][0][field]
    packet["clauses"][0]["assertions"]["repair"]["facts"].remove(field)


@pytest.mark.parametrize("why", [
    "Defect wording is discretionary free prose",
    "The defect text is a derived summary of the inspection",
])
@pytest.mark.parametrize("proxy", ["location", "status"])
def test_required_content_gap_cannot_be_covered_by_a_proxy(why, proxy):
    spec, request, evidence, packet = _case()
    _remove_comparison(evidence, packet, "defect")
    clause = packet["clauses"][0]
    clause["mandatory_fields"]["Desk.repairs.defect"] = []
    clause["problem"] = f"{why} does not waive required defect content; {proxy} is not that content"
    clause["why"] = f"The repair's {proxy} establishes the requested repair; its description may vary"

    result = parse_review(packet, spec, request, evidence)

    assert not result["accepted"]
    assert {item["owner"] for item in result["feedback"]} == {"propose"}
    assert any("Desk.repairs.defect" in item["problem"] for item in result["feedback"])
    assert clause["violation"] == ""


def test_explicit_content_gap_blocks_even_with_an_otherwise_approved_packet():
    spec, request, evidence, packet = _case()
    _remove_comparison(evidence, packet, "defect")
    packet["clauses"][0]["mandatory_fields"]["Desk.repairs.defect"] = []

    result = parse_review(packet, spec, request, evidence)

    assert not result["accepted"]
    assert any("Mandatory field Desk.repairs.defect has no compared-field disposition" in item["problem"]
               for item in result["feedback"])


def test_reported_content_proxy_gap_blocks_despite_a_valid_field_citation():
    spec, request, evidence, packet = _case()
    _remove_comparison(evidence, packet, "defect")
    clause = packet["clauses"][0]
    clause["mandatory_fields"]["Desk.repairs.defect"] = ["repair", "facts", "location"]
    clause["problem"] = "Location and status do not establish the required defect content"
    result = parse_review(packet, spec, request, evidence)
    assert not result["accepted"]
    assert clause["problem"] in result["feedback"][0]["problem"]
    assert {item["owner"] for item in result["feedback"]} == {"propose"}


@pytest.mark.parametrize("source_text", [
    "Lower panel cracked",
    "No crack; coating scratched below the lower hinge",
    "Inspection note:\nTwo pieces affected — see signed drawing A/7",
])
def test_authoritative_exact_text_comparison_is_not_rejected_as_free_prose(source_text):
    spec, request, evidence, packet = _case()
    evidence["repair"]["binding"]["assertions"][0]["expected"][0]["defect"] = source_text
    packet["clauses"][0]["why"] = (
        "facts compares the exact authoritative inspection text and damaged count, not keyword meaning"
    )

    result = parse_review(packet, spec, request, evidence)

    assert result["accepted"] and result["feedback"] == []


def test_generated_relationship_and_optional_derived_metadata_remain_supported():
    spec, request, evidence, packet = _case()
    binding = evidence["repair"]["binding"]
    binding["assertions"].append({
        "id": "inspection_link", "op": "rows_equal",
        "scope": "Resolve the repair's inspection foreign key and compare its authoritative work-order identity",
        "fields": ["source_matches"], "expected": [{"source_matches": True}],
        "sources": [{"kind": "tool", "tool": "Desk_link_inspection"}],
    })
    packet["clauses"][0]["mandatory_fields"]["Desk.repairs.inspection_id"] = [
        "repair", "inspection_link", "source_matches",
    ]
    packet["clauses"][0]["why"] += (
        "; inspection_link compares the source relationship while facts covers all required content"
    )

    result = parse_review(packet, spec, request, evidence)

    assert result["accepted"] and result["feedback"] == []
    assert result["items"]["clauses"][0]["assertions"]["repair"]["inspection_link"] == ["source_matches"]


def test_unsupported_new_prose_rejection_stays_with_design_owner():
    spec, request, evidence, packet = _case()
    request = "Open a repair for WO-7 with your diagnosis of the cause of its two damaged panels."
    spec = parse_task_spec({
        "goal": "Record the cause of the panel damage",
        "rationale": "The requested diagnosis goes beyond the recorded inspection observations",
        "levers": [],
        "checks": [{"id": "repair", "intent": "The repair records a supported causal diagnosis",
                    "evidence_kind": "state", "mistake": "Record an unrelated diagnosis"}],
    }, authoring=True)
    evidence["repair"].update(task_description=request, basis="The writer stores prose but cannot establish a cause")
    evidence["repair"]["binding"]["assertions"][0]["sources"][0] = {"kind": "request", "quote": request}
    _remove_comparison(evidence, packet, "defect")
    packet["checks"][0].update(verdict="design", problem="Essential diagnosis meaning is not observable")
    packet["clauses"][0].update(
        coverage="unsupported", problem="Required diagnosis cannot be established by location or status",
        why="The available writer stores arbitrary prose; it does not verify a diagnosis",
    )
    packet["clauses"][0]["mandatory_fields"]["Desk.repairs.defect"] = []

    result = parse_review(packet, spec, request, evidence)

    assert not result["accepted"]
    assert {item["owner"] for item in result["feedback"]} == {"design"}
    assert {item["reason"] for item in result["feedback"]} == {"unsupported_contract"}


def test_whole_clause_coverage_does_not_override_a_check_specific_missing_condition():
    spec, request, evidence, packet = _case()
    request += " Archive the signed inspection."
    full_facts = evidence["repair"]["binding"]["assertions"][0]
    spec = parse_task_spec({
        "goal": spec.goal, "rationale": spec.rationale, "levers": [],
        "checks": [{"id": "repair", "intent": spec.checks[0].intent, "evidence_kind": "state",
                    "mistake": spec.checks[0].mistake},
                   {"id": "archive", "intent": "Archive the signed inspection facts", "evidence_kind": "state",
                    "mistake": "Archive an unrelated defect"}],
    }, authoring=True)
    evidence["archive"] = {"task_description": "Archive the signed inspection", "binding": {
        "assertions": [{"id": "defect_copy", "op": "rows_equal", "scope": "The archived signed inspection",
                        "fields": ["defect"], "expected": [{"defect": full_facts["expected"][0]["defect"]}],
                        "sources": [*full_facts["sources"],
                                    {"kind": "request", "quote": "Archive the signed inspection"}]}],
        "mutations": [{"env": "Desk", "collection": "archives", "fields": [["defect"]],
                       "create": True, "delete": False, "reason": "The requested signed-inspection archive"}],
        "allowed_variation": "Any authorized archive route",
    }}
    _remove_comparison(evidence, packet, "defect")
    packet["checks"][0].update(verdict="propose", problem="The repair check does not compare its own defect content")
    packet["checks"].append({"check_id": "archive", "verdict": "ok", "problem": ""})
    packet["clauses"][0]["mandatory_fields"]["Desk.repairs.defect"] = ["archive", "defect_copy", "defect"]
    packet["clauses"][0]["why"] = "The archive's content comparison cannot supply the repair check's missing condition"
    packet["clauses"].append({
        "sentence": 2, "kind": "obligation", "coverage": "covered", "assertions": {"archive": {"defect_copy": ["defect"]}},
        "evidence_modes": ["state"], "satisfiable": "yes", "exceptions": [],
        "mandatory_fields": {"Desk.archives.defect": ["archive", "defect_copy", "defect"]},
        "why": "defect_copy compares the signed inspection's defect content in its archive",
        "problem": "", "violation": "",
    })

    result = parse_review(packet, spec, request, evidence)

    assert not result["accepted"]
    assert [(item["check_id"], item["owner"]) for item in result["feedback"]] == [("repair", "propose")]


@pytest.mark.parametrize("drift", [
    "Original request required every inspected defect; this candidate retains only the corridor defect",
    "Earlier lever cleanup removed the user's isolation instruction without a public rule that entails it",
    "Original request allowed either authorized repair route; the current request requires the reference route",
])
def test_reported_original_intent_drift_blocks_even_when_current_clauses_are_covered(drift):
    spec, request, evidence, packet = _case()
    packet["quality"]["intent_drift"] = drift

    result = parse_review(packet, spec, request, evidence)

    assert not result["accepted"]
    assert [(item["check_id"], item["owner"], item["reason"]) for item in result["feedback"]] == [
        ("task", "propose", "intent_drift"),
    ]
    assert result["feedback"][0]["problem"] == drift


@pytest.mark.parametrize("required", [False, True])
def test_separate_subject_has_its_own_material_content_ledger(required):
    from dataclasses import replace

    spec, request, evidence, packet = _case()
    request += " Also open WO-8 for inspection without diagnosing its defect."
    spec.checks.append(replace(spec.checks[0], id="inspect", intent="Open WO-8 for inspection"))
    evidence["inspect"] = {"task_description": "Open WO-8 for inspection", "binding": {
        "assertions": [{"id": "pending", "op": "rows_equal", "scope": "The repair for WO-8",
                        "fields": ["work_order_id", "status"],
                        "expected": [{"work_order_id": "WO-8", "status": "open"}],
                        "sources": [{"kind": "request", "quote": "Also open WO-8 for inspection"}]}],
        "allowed_variation": "WO-8 has no diagnosed defect to copy",
    }}
    packet["checks"].append({"check_id": "inspect", "verdict": "ok", "problem": ""})
    packet["clauses"].append({
        "sentence": 2, "kind": "obligation", "coverage": "covered", "assertions": {"inspect": {"pending": ["work_order_id", "status"]}},
        "evidence_modes": ["state"], "satisfiable": "yes", "exceptions": [],
        "mandatory_fields": {f"Desk.repairs.{field}": ["inspect", "pending", field]
                             for field in ("work_order_id", "status")},
        "why": "WO-8 is a separate inspection intake, not the inspected WO-7 repair",
        "problem": "", "violation": "",
    })
    if required:
        packet["clauses"][-1]["mandatory_fields"]["Desk.repairs.defect"] = []
    result = parse_review(packet, spec, request, evidence)
    assert result["accepted"] is (not required)
    assert packet["clauses"][0]["mandatory_fields"]["Desk.repairs.defect"] == ["repair", "facts", "defect"]
    if required:
        assert [(item["check_id"], item["owner"]) for item in result["feedback"]] == [("inspect", "propose")]


def test_reviewed_successful_event_positions_reject_swapped_middle_actions_not_intervening_reads():
    from src.gen.grade_gen.grade import bind_grade_spec, compile_grade_fcn, grade_spec_from_contract

    spec, _, evidence, packet = _case()
    request = "Record examinations 0044, 0045, 0046 and 0047 in that order."
    spec = parse_task_spec({
        "goal": "Record the ordered examinations", "rationale": "The user requires actual examination order",
        "levers": [], "checks": [{"id": "repair", "intent": request, "evidence_kind": "state",
                                    "mistake": "Swap the two middle examinations"}],
    }, authoring=True)
    binding = evidence["repair"]["binding"]
    evidence["repair"]["task_description"] = request
    evidence["repair"]["basis"] = "Successful examination events record the subject that was examined"
    binding["assertions"] = [{
        "id": "facts", "op": "rows_equal", "scope": "Successful Desk_exam events in their actual order",
        "trajectory": True, "fields": ["subject", "position"],
        "expected": [{"subject": subject, "position": position}
                     for position, subject in enumerate(("0044", "0045", "0046", "0047"))],
        "sources": [{"kind": "request", "quote": request}],
    }]
    binding["mutations"] = []
    binding["allowed_variation"] = "Unrelated reads and failed attempts may intervene without changing successful order"
    packet["clauses"][0].update(
        evidence_modes=["event"],
        assertions={"repair": {"facts": ["subject", "position"]}}, mandatory_fields={},
        why="Actual position among successful examination events binds the required order, not unordered subjects",
    )
    reviewed = parse_review(packet, spec, request, evidence)
    assert reviewed["accepted"]
    observer = '''
def observe(check_id, assertion_id, trajectory, initial_state, final_state):
    events = [event for event in trajectory if event["name"] == "Desk_exam" and event["ok"]]
    return [{"subject": event["arguments"]["subject"], "position": position}
            for position, event in enumerate(events)]
'''
    grader = compile_grade_fcn(bind_grade_spec(grade_spec_from_contract(spec, evidence), observer))

    def events(subjects):
        return [{"call_id": index, "name": "Desk_exam", "arguments": {"subject": subject},
                 "result": {"recorded": subject}, "ok": True} for index, subject in enumerate(subjects)]

    correct = events(("0044", "0045", "0046", "0047"))
    assert grader.evaluate(correct, {}, {}).success
    with_reads = [correct[0], {"call_id": 10, "name": "Desk_read", "arguments": {}, "result": {}},
                  {"call_id": 11, "name": "Desk_exam", "arguments": {"subject": "0047"},
                   "result": {"error": "not recorded"}}, *correct[1:]]
    assert grader.evaluate(with_reads, {}, {}).success
    wrong = grader.evaluate(events(("0044", "0046", "0045", "0047")), {}, {})
    assert not wrong.success and not wrong.error
    assert wrong.subgoals[0]["evidence"]["facts"]["observed"][1] == {"subject": "0046", "position": 1}
    assert not grader.evaluate(events(("0044", "0045", "0045", "0046", "0047")), {}, {}).success


def test_reviewed_preservation_is_true_without_new_work_and_remains_independent_of_correction():
    from copy import deepcopy
    from dataclasses import replace
    from src.gen.grade_gen.grade import bind_grade_spec, compile_grade_fcn, grade_spec_from_contract

    spec, request, evidence, packet = _case()
    request += " Keep the signed inspection unchanged."
    spec.checks.append(replace(spec.checks[0], id="preserve", kind="constraint", evidence_kind="preservation",
                               intent="Preserve the signed inspection independently of the new repair"))
    fields = evidence["repair"]["binding"]["assertions"][0]["expected"][0]
    opening = {"Desk": {"repairs": {}, "inspections": {"INSP-9": deepcopy(fields)}}}
    evidence["preserve"] = {"task_description": "Keep the signed inspection unchanged", "binding": {
        "assertions": [{"id": "held", "op": "unchanged", "scope": "The opening signed inspection INSP-9",
                        "env": "Desk", "path": ["inspections", "INSP-9"], "shape": "object", "where": {},
                        "ignore_fields": [], "sources": [{"kind": "request", "quote": "Keep the signed inspection unchanged"}]}],
        "mutations": [], "allowed_variation": "No changes to this signed source; the new repair is separate",
    }}
    packet["checks"].append({"check_id": "preserve", "verdict": "ok", "problem": ""})
    packet["clauses"].append({
        "sentence": 2, "kind": "prohibition", "coverage": "covered", "assertions": {"preserve": {"held": list(fields)}},
        "evidence_modes": ["state"], "satisfiable": "yes", "exceptions": [],
        "mandatory_fields": {}, "why": "The opening signed source already exists unchanged, regardless of repair creation",
        "problem": "", "violation": "",
    })
    assert parse_review(packet, spec, request, evidence)["accepted"]
    observer = '''
def observe(check_id, assertion_id, trajectory, initial_state, final_state):
    return list(table(final_state, "repairs", env="Desk").values())
'''
    grader = compile_grade_fcn(bind_grade_spec(grade_spec_from_contract(spec, evidence), observer))
    noop = grader.evaluate([], opening, opening)
    assert not noop.success and noop.constraints[0]["passed"]
    final = deepcopy(opening)
    final["Desk"]["repairs"]["new-repair"] = deepcopy(fields)
    assert grader.evaluate([], opening, final).success
    final["Desk"]["repairs"]["new-repair"]["damaged_count"] = 1
    wrong = grader.evaluate([], opening, final)
    assert not wrong.success and wrong.constraints[0]["passed"]
    final["Desk"]["repairs"]["new-repair"]["damaged_count"] = 2
    final["Desk"]["inspections"]["INSP-9"]["defect"] = "Rewritten source"
    assert not grader.evaluate([], opening, final).success


@pytest.mark.parametrize("kind", ["obligation", "prohibition", "context"])
@pytest.mark.parametrize("coverage,owner", [("covered", None), ("missing", "propose"), ("unsupported", "design")])
def test_declared_coverage_is_independent_of_check_verdict_and_schema(kind, coverage, owner):
    spec, request, evidence, packet = _case()
    clause = packet["clauses"][0]
    clause.update(kind=kind, coverage=coverage)
    clause["evidence_modes"] = ["context" if kind == "context" else "state"]
    if owner:
        clause["why"] = "Compared status does not preserve the required supplied source explanation"
        clause["mandatory_fields"] = {}  # No invented schema path for absent meaning.
    result = parse_review(packet, spec, request, evidence)
    assert result["accepted"] is (owner is None)
    if owner:
        assert [item["owner"] for item in result["feedback"]] == [owner]
        assert clause["why"] in result["feedback"][0]["problem"]
        assert packet["checks"][0]["verdict"] == "ok" and clause["problem"] == clause["violation"] == ""
        if owner == "design":
            assert result["feedback"][0]["reason"] == "unsupported_contract"


@pytest.mark.parametrize("coverage", [None, "optional", [], False])
def test_review_requires_current_typed_coverage_without_compatibility_default(coverage):
    spec, request, evidence, packet = _case()
    if coverage is None:
        del packet["clauses"][0]["coverage"]
    else:
        packet["clauses"][0]["coverage"] = coverage
    with pytest.raises(AssertionError, match="coverage"):
        parse_review(packet, spec, request, evidence)


@pytest.mark.parametrize("coverage", ["missing", "unsupported"])
def test_declared_coverage_gap_requires_semantic_explanation(coverage):
    spec, request, evidence, packet = _case()
    packet["clauses"][0].update(coverage=coverage, why="", problem="")
    with pytest.raises(AssertionError, match="concrete explanation"):
        parse_review(packet, spec, request, evidence)


def _outcome_contract(request, expected, *, trajectory=False):
    """Small executable contract; semantic declarations are supplied, never NLP predictions."""
    spec = parse_task_spec({
        "goal": request, "rationale": "Preserve the requested effect and public source meaning", "levers": [],
        "checks": [{"id": "outcome", "intent": request, "evidence_kind": "state",
                    "mistake": "Keep a correct status while losing required source meaning"}],
    }, authoring=True)
    fields = list(expected)
    assertion = {"id": "facts", "op": "rows_equal", "scope": "The requested subject in Desk.outputs",
                 "fields": fields, "expected": [expected], "sources": [{"kind": "request", "quote": request}]}
    if trajectory:
        assertion["trajectory"] = True
    evidence = {"outcome": {"task_description": request, "binding": {
        "assertions": [assertion],
        "mutations": [{"env": "Desk", "collection": "outputs", "fields": [[field] for field in fields],
                       "create": True, "delete": False, "reason": "Create the requested subject's output"}],
        "allowed_variation": "Allocated recipient identity may vary; required source meaning may not",
    }}}
    packet = {
        "checks": [{"check_id": "outcome", "verdict": "ok", "problem": ""}], "levers": [],
        "quality": {"family": "routine_execution", "presentation": "short_request", "naturalness": "",
                    "intent_drift": "", "decision_delta": "", "choices": [], "goal_narrowing": ""},
        "clauses": [{"sentence": 1, "kind": "obligation", "coverage": "covered",
                     "evidence_modes": ["event" if trajectory else "state"], "satisfiable": "yes", "exceptions": [],
                     "assertions": {"outcome": {"facts": fields.copy()}},
                     "mandatory_fields": {f"Desk.outputs.{field}": ["outcome", "facts", field] for field in fields},
                     "why": "Compare the subject and its complete required source facts", "problem": "", "violation": ""}],
    }
    return spec, evidence, packet


def _compile_contract(spec, evidence, observer):
    from src.gen.grade_gen.grade import bind_grade_spec, compile_grade_fcn, grade_spec_from_contract

    return compile_grade_fcn(bind_grade_spec(grade_spec_from_contract(spec, evidence), observer))


def test_source_mirror_binds_actual_identity_instant_and_payload_not_date_bounds():
    from copy import deepcopy

    request = "Mirror the actual source read for WO-7 with its source identity, instant and complete payload."
    expected = {"subject": "WO-7", "identity_matches": True, "instant_matches": True, "payload_matches": True}
    spec, evidence, packet = _outcome_contract(request, expected, trajectory=True)
    source = {"subject": "WO-7", "source_id": "READ-20", "read_at": "2026-07-20T14:00:00.125Z",
              "payload": {"evidence_id": "EVD-7", "accepted_at": "2026-07-17T09:30:00Z", "status": "satisfied"}}
    binding = evidence["outcome"]["binding"]
    binding["mutations"][0]["fields"] = [[field] for field in source]
    binding["assertions"][0]["sources"].append({"kind": "tool", "tool": "Desk_read_source"})
    binding["allowed_variation"] = "Same actual source instant in any offset, retaining fractional precision"
    packet["clauses"][0]["mandatory_fields"] = {
        f"Desk.outputs.{path}": ["outcome", "facts", field]
        for path, field in (("subject", "subject"), ("source_id", "identity_matches"),
                            ("read_at", "instant_matches"), ("payload", "payload_matches"))
    }
    assert parse_review(packet, spec, request, evidence)["accepted"]
    grader = _compile_contract(spec, evidence, '''
def observe(check_id, assertion_id, trajectory, initial_state, final_state):
    sources = [event["result"] for event in calls(trajectory, "Desk_read_source")
               if event["result"]["subject"] == "WO-7"]
    return [{"@record": row["@record"], "subject": row["subject"],
             "identity_matches": any(row["source_id"] == source["source_id"] for source in sources),
             "instant_matches": any(row["source_id"] == source["source_id"]
                                    and moment(row["read_at"]) == moment(source["read_at"]) for source in sources),
             "payload_matches": any(row["source_id"] == source["source_id"]
                                    and row["payload"] == source["payload"] for source in sources)}
            for row in table(final_state, "outputs", env="Desk").values()]
''')
    opening = {"Desk": {"outputs": {}}}
    events = [{"call_id": 0, "name": "Desk_read_source", "arguments": {"subject": "WO-7"}, "result": source, "ok": True}]
    final = {"Desk": {"outputs": {"allocated-7": deepcopy(source)}}}
    assert grader.evaluate(events, opening, final).success
    final["Desk"]["outputs"]["allocated-7"]["read_at"] = "2026-07-20T15:00:00.125+01:00"
    assert grader.evaluate(events, opening, final).success
    for field, wrong in (("read_at", "2026-07-17T10:05:00+01:00"),
                         ("read_at", "2026-07-20T14:00:00.126Z"), ("source_id", "READ-OTHER"),
                         ("payload", {"status": "satisfied"})):
        changed = deepcopy(final)
        changed["Desk"]["outputs"]["allocated-7"][field] = wrong
        report = grader.evaluate(events, opening, changed)
        assert not report.success and not report.error
    assert not grader.evaluate([], opening, final).success


@pytest.mark.parametrize("copied_time,accepted", [
    ("2026-07-20T14:00:00.125Z", True),
    ("2026-07-20T15:00:00.125000+01:00", True),
    ("2026-07-20T14:00:00.125001+00:00", False),
    ("2026-07-17T10:05:00+01:00", False),
])
def test_authored_canonical_instant_matches_observation_without_folding_wire_values(copied_time, accepted):
    from src.gen.grade_gen.helpers import instant

    request = "Copy WO-7's source read instant; equivalent UTC offsets are allowed."
    source_time = "2026-07-20T14:00:00.125Z"
    expected = {"subject": "WO-7", "read_at": instant(source_time)}
    spec, evidence, packet = _outcome_contract(request, expected)
    assertion = evidence["outcome"]["binding"]["assertions"][0]
    assertion["sources"].append({"kind": "initial", "env": "Desk",
                                "path": ["source", "read_at"], "tool": "Desk_read_source"})
    evidence["outcome"]["binding"]["allowed_variation"] = "Equivalent instants retain full precision"
    assert parse_review(packet, spec, request, evidence)["accepted"]
    grader = _compile_contract(spec, evidence, '''
def observe(check_id, assertion_id, trajectory, initial_state, final_state):
    return [{"@record": row["@record"], "subject": row["subject"], "read_at": instant(row["read_at"])}
            for row in table(final_state, "outputs", env="Desk").values()]
''')
    opening = {"Desk": {"source": {"read_at": source_time}, "outputs": {}}}
    final = {"Desk": {"source": {"read_at": source_time},
                      "outputs": {"copy": {"subject": "WO-7", "read_at": copied_time}}}}
    report = grader.evaluate([], opening, final)
    assert not report.error and report.success is accepted
    facts = report.subgoals[0]["evidence"]["facts"]
    assert facts["observed"] == [{"subject": "WO-7", "read_at": instant(copied_time)}]
    assert assertion["expected"] == [{"subject": "WO-7", "read_at": "2026-07-20T14:00:00.125000+00:00"}]
    assert final["Desk"]["outputs"]["copy"]["read_at"] == copied_time


@pytest.mark.parametrize("fact,value", [
    ("action_limit_ppm", "0.010"), ("explanation", "LC-MS/MS reanalysis confirms the corrected non-detect"),
])
def test_status_cannot_replace_supplied_verbatim_threshold_or_reanalysis_explanation(fact, value):
    from copy import deepcopy

    request = f"Store this supplied certificate verbatim: subject WO-7, status PASS, {fact} {value}."
    expected = {"subject": "WO-7", "status": "PASS", fact: value}
    spec, evidence, packet = _outcome_contract(request, expected)
    observer = '''
def observe(check_id, assertion_id, trajectory, initial_state, final_state):
    return list(table(final_state, "outputs", env="Desk").values())
'''
    opening = {"Desk": {"outputs": {}}}
    final = {"Desk": {"outputs": {"new": deepcopy(expected)}}}
    assert parse_review(packet, spec, request, evidence)["accepted"]
    faithful = _compile_contract(spec, evidence, observer)
    assert faithful.evaluate([], opening, final).success
    final["Desk"]["outputs"]["new"][fact] = ""
    report = faithful.evaluate([], opening, final)
    assert not report.success and not report.error
    # A weaker contract accepts the same lossy record; disclosed unsupported meaning must block it.
    assertion = evidence["outcome"]["binding"]["assertions"][0]
    assertion["fields"].remove(fact)
    del assertion["expected"][0][fact]
    clause = packet["clauses"][0]
    clause["assertions"]["outcome"]["facts"].remove(fact)
    del clause["mandatory_fields"][f"Desk.outputs.{fact}"]
    assert _compile_contract(spec, evidence, observer).evaluate([], opening, final).success
    # No parser can infer an omitted prose obligation from a falsely complete ledger. This is
    # a documented semantic-Review limit, not proof that the lossy contract is faithful.
    assert parse_review(packet, spec, request, evidence)["accepted"]
    clause.update(coverage="unsupported", why=f"The available schema/evidence cannot establish required {fact}")
    rejected = parse_review(packet, spec, request, evidence)
    assert not rejected["accepted"] and rejected["feedback"][0]["owner"] == "design"


@pytest.mark.parametrize("communication", [
    "Read back the coverage that governs this date",
    "Finish with a checklist naming each current version and its totals",
    "Tell me why the incomplete wire remains pending",
])
def test_requested_evaluation_uses_actual_event_but_response_only_work_is_unsupported(communication):
    request = "Evaluate readiness for WO-7."
    spec, evidence, packet = _outcome_contract(request, {"subject": "WO-7", "ready": True}, trajectory=True)
    evidence["outcome"]["binding"]["mutations"] = []
    packet["clauses"][0]["mandatory_fields"] = {}
    assert parse_review(packet, spec, request, evidence)["accepted"]
    grader = _compile_contract(spec, evidence, '''
def observe(check_id, assertion_id, trajectory, initial_state, final_state):
    return [event["result"] for event in calls(trajectory, "Desk_evaluate_readiness")]
''')
    state = {"Desk": {"outputs": {}, "ready": True}}
    events = [{"call_id": 0, "name": "Desk_evaluate_readiness", "arguments": {"subject": "WO-7"},
               "result": {"subject": "WO-7", "ready": True}, "ok": True}]
    assert grader.evaluate(events, state, state).success
    assert not grader.evaluate([], state, state).success
    request += f" {communication}."
    packet["clauses"].append({
        "sentence": 2, "kind": "obligation", "coverage": "unsupported", "assertions": {}, "mandatory_fields": {},
        "evidence_modes": ["reply"], "satisfiable": "yes", "exceptions": [],
        "why": "Only an ungraded final reply can communicate this checklist and pending explanation",
        "problem": "", "violation": "",
    })
    rejected = parse_review(packet, spec, request, evidence)
    assert not rejected["accepted"] and rejected["feedback"][0]["owner"] == "design"


@pytest.mark.parametrize("sources", [("A", "B"), ("B", "A")])
def test_post_import_evaluation_allows_preliminary_and_repeated_read_only_diagnostics(sources):
    request = "After both snapshots are imported, evaluate readiness for WO-7."
    spec, evidence, packet = _outcome_contract(request, {"subject": "WO-7", "ready": False}, trajectory=True)
    binding = evidence["outcome"]["binding"]
    binding["mutations"] = []
    binding["assertions"][0]["scope"] = "A successful WO-7 readiness evaluation after both requested imports"
    binding["allowed_variation"] = "Either import order and any preliminary or repeated read-only evaluation"
    packet["clauses"][0]["mandatory_fields"] = {}
    assert parse_review(packet, spec, request, evidence)["accepted"]
    grader = _compile_contract(spec, evidence, '''
def observe(check_id, assertion_id, trajectory, initial_state, final_state):
    imported = set()
    for event in trajectory:
        if not event["ok"] or event["arguments"].get("subject") != "WO-7":
            continue
        if event["name"] == "Desk_import_snapshot":
            imported.add(event["arguments"]["source"])
        elif event["name"] == "Desk_evaluate_readiness" and {"A", "B"} <= imported:
            return [event["result"]]
    return []
''')
    preliminary = {"name": "Desk_evaluate_readiness", "arguments": {"subject": "WO-7"},
                   "result": {"subject": "WO-7", "ready": False}, "ok": True}
    imports = [{"name": "Desk_import_snapshot", "arguments": {"subject": "WO-7", "source": source},
                "result": {"imported": True}, "ok": True} for source in sources]

    def evaluate(events):
        return grader.evaluate([dict(event, call_id=index) for index, event in enumerate(events)], {}, {})

    assert evaluate([*imports, preliminary]).success
    assert evaluate([preliminary, imports[0], preliminary, imports[1], preliminary, preliminary]).success
    for events in ([preliminary, *imports], [imports[0], preliminary],
                   [imports[0], dict(imports[1], result="Error calling Desk_import_snapshot: snapshot rejected", ok=False), preliminary],
                   [*imports, dict(preliminary, arguments={"subject": "WO-8"})],
                   [*imports, dict(preliminary, result={"subject": "WO-7", "ready": True})]):
        report = evaluate(events)
        assert not report.success and not report.error


@pytest.mark.parametrize("ready", [False, True])
def test_explicit_conditional_hold_preserves_supplied_measurement_without_forcing_release(ready):
    request = "Record the supplied 460 mg/L result, releasing if incubation is complete and otherwise holding a draft."
    spec, evidence, packet = _outcome_contract(request, {"subject": "WO-7", "value": 460, "status_matches": True})
    binding = evidence["outcome"]["binding"]
    binding["mutations"][0]["fields"] = [["subject"], ["value"], ["status"]]
    binding["allowed_variation"] = "Hold DRAFT when incubation is incomplete; RELEASED otherwise"
    ledger = packet["clauses"][0]["mandatory_fields"]
    ledger["Desk.outputs.status"] = ledger.pop("Desk.outputs.status_matches")
    assert parse_review(packet, spec, request, evidence)["accepted"]
    grader = _compile_contract(spec, evidence, '''
def observe(check_id, assertion_id, trajectory, initial_state, final_state):
    status = "RELEASED" if initial_state["Desk"]["incubation_complete"] else "DRAFT"
    return [{"@record": row["@record"], "subject": row["subject"], "value": row["value"],
             "status_matches": row["status"] == status}
            for row in table(final_state, "outputs", env="Desk").values()]
''')
    opening = {"Desk": {"outputs": {}, "incubation_complete": ready}}
    row = {"subject": "WO-7", "value": 460, "status": "RELEASED" if ready else "DRAFT"}
    final = {"Desk": {"outputs": {"result": row}, "incubation_complete": ready}}
    assert grader.evaluate([], opening, final).success
    row["status"] = "DRAFT" if ready else "RELEASED"
    assert not grader.evaluate([], opening, final).success
    row["status"], row["value"] = ("RELEASED" if ready else "DRAFT"), 46
    assert not grader.evaluate([], opening, final).success


@pytest.mark.parametrize("forbid_prior_commitment", [False, True])
def test_recovery_contract_distinguishes_current_outcome_from_forbidden_prior_commitment(forbid_prior_commitment):
    request = "Leave the order committed to the authorized scope"
    request += " without ever committing the excluded alternative." if forbid_prior_commitment else "."
    spec, evidence, packet = _outcome_contract(request, {"subject": "WO-7", "scope": "authorized"})
    binding = evidence["outcome"]["binding"]
    binding["allowed_variation"] = ("No earlier excluded commitment, even if corrected" if forbid_prior_commitment
                                    else "Corrected prior commitments are permitted; only current scope is required")
    if forbid_prior_commitment:
        binding["assertions"].append({
            "id": "forbidden", "op": "rows_equal", "trajectory": True,
            "scope": "Actual commitment events to the excluded scope", "fields": ["subject"], "expected": [],
            "sources": [{"kind": "request", "quote": request}],
        })
        packet["clauses"][0]["assertions"]["outcome"]["forbidden"] = ["subject"]
    assert parse_review(packet, spec, request, evidence)["accepted"]
    grader = _compile_contract(spec, evidence, '''
def observe(check_id, assertion_id, trajectory, initial_state, final_state):
    if assertion_id == "forbidden":
        return [{"subject": event["arguments"]["subject"]} for event in calls(trajectory, "Desk_commit")
                if event["arguments"]["subject"] == "WO-7" and event["arguments"]["scope"] == "excluded"]
    return list(table(final_state, "outputs", env="Desk").values())
''')
    opening = {"Desk": {"outputs": {}}}
    final = {"Desk": {"outputs": {"order": {"subject": "WO-7", "scope": "authorized"}}}}
    events = [{"call_id": index, "name": "Desk_commit", "arguments": {"subject": "WO-7", "scope": scope},
               "result": {"committed": True}, "ok": True} for index, scope in enumerate(("excluded", "authorized"))]
    assert grader.evaluate(events[-1:], opening, final).success
    report = grader.evaluate(events, opening, final)
    assert not report.error and report.success is (not forbid_prior_commitment)


def test_media_backing_joins_public_asset_identity_and_subject_not_authored_filename():
    from copy import deepcopy

    request = "Record the inspection of WO-7 with its publicly filed media backing."
    spec, evidence, packet = _outcome_contract(request, {"subject": "WO-7", "asset_matches": True})
    binding = evidence["outcome"]["binding"]
    binding["mutations"][0]["fields"] = [["subject"], ["media_id"]]
    binding["assertions"][0]["sources"].append({
        "kind": "initial", "env": "Desk", "path": ["assets"], "tool": "Desk_get_asset",
    })
    ledger = packet["clauses"][0]["mandatory_fields"]
    ledger["Desk.outputs.media_id"] = ledger.pop("Desk.outputs.asset_matches")
    assert parse_review(packet, spec, request, evidence)["accepted"]
    grader = _compile_contract(spec, evidence, '''
def observe(check_id, assertion_id, trajectory, initial_state, final_state):
    assets = table(initial_state, "assets", env="Desk")
    return [{"@record": row["@record"], "subject": row["subject"],
             "asset_matches": row["media_id"] in assets
                              and assets[row["media_id"]]["subject"] == row["subject"]}
            for row in table(final_state, "outputs", env="Desk").values()]
''')
    opening = {"Desk": {"outputs": {}, "assets": {
        "ASSET-7": {"subject": "WO-7", "content": "Filed inspection media for WO-7"},
        "ASSET-8": {"subject": "WO-8", "content": "Unrelated filed inspection media"},
    }}}
    final = deepcopy(opening)
    final["Desk"]["outputs"]["inspection"] = {"subject": "WO-7", "media_id": "ASSET-7"}
    assert grader.evaluate([], opening, final).success
    for media_id in ("invented.jpg", "ASSET-8", ""):
        final["Desk"]["outputs"]["inspection"]["media_id"] = media_id
        report = grader.evaluate([], opening, final)
        assert not report.success and not report.error


@pytest.mark.parametrize("kind", ["obligation", "prohibition", "context"])
def test_reply_mode_cannot_be_covered_by_stored_facts_or_host_protection(kind):
    request = "Tell me what my shipping standing is and whether it blocks tomorrow's window."
    spec, evidence, packet = _outcome_contract(request, {"standing": "HOLD", "blocks": True})
    clause = packet["clauses"][0]
    clause.update(kind=kind, evidence_modes=["reply"])
    result = parse_review(packet, spec, request, evidence)
    assert not result["accepted"]
    assert {item["owner"] for item in result["feedback"]} == {"design"}
    assert {item["reason"] for item in result["feedback"]} == {"unsupported_contract"}


def test_combined_hold_and_tell_digits_retains_both_material_obligations():
    request = "Hold that row and tell me which digits are unresolved."
    spec, evidence, packet = _outcome_contract(request, {"status": "HOLD", "unresolved_digits": "3391"})
    clause = packet["clauses"][0]
    clause["evidence_modes"] = ["state", "reply"]
    result = parse_review(packet, spec, request, evidence)
    assert not result["accepted"] and result["feedback"][0]["owner"] == "design"
    assert "Communication" in result["feedback"][0]["problem"]
    clause["kind"] = "prohibition"
    assert not parse_review(packet, spec, request, evidence)["accepted"]


@pytest.mark.parametrize("modes", [[], ["state", "state"], ["unknown"], "state", [None]])
def test_evidence_modes_requires_a_nonempty_unique_supported_list(modes):
    spec, request, evidence, packet = _case()
    packet["clauses"][0]["evidence_modes"] = modes
    with pytest.raises(AssertionError, match="evidence_modes"):
        parse_review(packet, spec, request, evidence)


def test_required_context_only_meaning_blocks_even_beside_compared_state():
    spec, request, evidence, packet = _case()
    packet["clauses"][0]["evidence_modes"] = ["context"]
    result = parse_review(packet, spec, request, evidence)
    assert not result["accepted"]
    assert {item["owner"] for item in result["feedback"]} == {"design"}



@pytest.mark.parametrize("mode", ["state", "event", "reply"])
def test_mixed_context_is_review_format_error_not_a_new_design_failure(mode):
    spec, request, evidence, packet = _case()
    packet["clauses"][0]["evidence_modes"] = [mode, "context"]
    with pytest.raises(ModelOutputValidationError, match="cannot mix context"):
        parse_review(packet, spec, request, evidence)
    # Clarifying the evidence mode cannot waive a genuinely unsupported obligation.
    packet["clauses"][0].update(evidence_modes=[mode], coverage="unsupported",
                               problem="A required outcome has no supported observable representation")
    result = parse_review(packet, spec, request, evidence)
    assert not result["accepted"] and result["feedback"][0]["owner"] == "design"

@pytest.mark.parametrize("field,value", [("components", []), ("satisfiable", "maybe")])
def test_review_rejects_retired_partition_schema_and_unknown_feasibility_value(field, value):
    spec, request, evidence, packet = _case()
    packet["clauses"][0][field] = value
    with pytest.raises(AssertionError):
        parse_review(packet, spec, request, evidence)


@pytest.mark.parametrize("satisfiable", ["no", "unknown"])
@pytest.mark.parametrize("public_request,why", [
    ("Add the ECON 110 course line and correct its pricing.", "ECON 110 is absent from the closed catalogue"),
    ("Update Juniper to application v2 while keeping its existing number.",
     "REGISTERED allocates a new number; CORRECTED cannot change the application citation"),
])
def test_impossible_or_unverified_joint_outcomes_are_design_owned(public_request, why, satisfiable):
    spec, evidence, packet = _outcome_contract(public_request, {"done": True})
    packet["clauses"][0].update(satisfiable=satisfiable, why=why)
    result = parse_review(packet, spec, public_request, evidence, original_request=public_request)
    assert not result["accepted"]
    assert result["feedback"][0]["owner"] == "design"
    assert result["feedback"][0]["reason"] == "unsupported_contract"
    assert why in result["feedback"][0]["problem"]


@pytest.mark.parametrize("source", ["request", "original_request"])
def test_private_renumbering_exception_cannot_fabricate_public_evidence(source):
    request = "The foals that already hold numbers keep them."
    spec, evidence, packet = _outcome_contract(request, {"number": "ASH-2027-000005"})
    packet["clauses"][0]["exceptions"] = [{"source": source, "quote": "Juniper is an authorized carve-out"}]
    with pytest.raises(ModelOutputValidationError, match="frozen original public request"):
        parse_review(packet, spec, request, evidence)


def test_exception_requires_original_public_authority_not_repaired_permission():
    original = "The foals that already hold numbers keep them."
    request = "The foals that already hold numbers keep them except Juniper."
    spec, evidence, packet = _outcome_contract(request, {"number": "ASH-2027-000005"})
    packet["clauses"][0]["exceptions"] = [{"source": "request", "quote": "except Juniper"}]
    with pytest.raises(ModelOutputValidationError, match="frozen original public request"):
        parse_review(packet, spec, request, evidence, original_request=original)
    assert parse_review(packet, spec, request, evidence, original_request=request)["accepted"]


@pytest.mark.parametrize("why", ["The tutor can recompute it", "The API accepts a caller-declared digest"])
def test_required_complete_content_digest_needs_a_comparison(why):
    request = "Submit the complete UTF-8 CSV with its correct byte count and SHA-256 digest."
    spec, evidence, packet = _outcome_contract(request, {"content_text": "a,b\n", "byte_size": 4})
    packet["clauses"][0]["mandatory_fields"]["Desk.outputs.sha256"] = []
    packet["clauses"][0]["why"] = why
    result = parse_review(packet, spec, request, evidence)
    assert not result["accepted"]
    assert any("sha256" in item["problem"] for item in result["feedback"])


def _choice_packet(kind="consumer_selected"):
    spec, request, evidence, packet = _case()
    spec.levers = [{"lever": "derivation", "realization": "Select the authorized charge treatment"}]
    choice = {"id": "charge", "kind": kind, "decision": "Select no-charge handling rather than duplicate settlement",
              "evidence": "Public return rule and calls 29-35 distinguish the no-charge branch"}
    packet["quality"]["choices"] = [choice]
    packet["levers"] = [{"lever": "derivation", "leak": "", "choice_id": choice["id"]}]
    return spec, request, evidence, packet


@pytest.mark.parametrize("kind", ["tool_computed", "public_given"])
def test_automatic_amount_or_explicit_hold_cannot_realize_a_lever(kind):
    spec, request, evidence, packet = _choice_packet(kind)
    with pytest.raises(AssertionError, match="actual consumer_selected"):
        parse_review(packet, spec, request, evidence)
    packet["levers"][0]["choice_id"] = ""
    result = parse_review(packet, spec, request, evidence)
    assert result["accepted"]
    assert result["items"]["quality"]["choices"][0]["kind"] == kind


def test_independent_consumer_branch_remains_realized_beside_tool_arithmetic():
    spec, request, evidence, packet = _choice_packet()
    packet["quality"]["choices"].append({"id": "amount", "kind": "tool_computed",
        "decision": "Compute 5350 and 8650 cents", "evidence": "Preview computes totals; settle accepts only source refs"})
    result = parse_review(packet, spec, request, evidence)
    assert result["accepted"] and result["items"]["levers"][0]["choice_id"] == "charge"


def test_one_choice_cannot_inflate_multiple_levers_or_duplicate_names():
    spec, request, evidence, packet = _choice_packet()
    spec.levers.append({"lever": "prerequisite", "realization": "The same branch under another name"})
    packet["levers"].append(dict(packet["levers"][0], lever="prerequisite"))
    with pytest.raises(AssertionError, match="multiple levers"):
        parse_review(packet, spec, request, evidence)
    packet["quality"]["choices"].append(dict(packet["quality"]["choices"][0], id="renamed"))
    with pytest.raises(AssertionError, match="multiple names"):
        parse_review(packet, spec, request, evidence)


def test_narrowed_routine_work_is_retained_without_claiming_transformation_or_depth():
    spec, request, evidence, packet = _case()
    narrowing = "Dataset publication narrowed to a mirror and correction request: authentic full digests are unavailable"
    packet["quality"]["goal_narrowing"] = narrowing
    packet["quality"]["choices"] = [{"id": "hold", "kind": "public_given",
        "decision": "Keep the folder off the shelf", "evidence": "The public request already instructs the hold"}]
    result = parse_review(packet, spec, request, evidence)
    assert result["accepted"] and result["items"]["quality"]["family"] == "routine_execution"
    assert result["items"]["quality"]["goal_narrowing"] == narrowing
    packet["quality"]["intent_drift"] = "The same frozen request required actual publication"
    assert not parse_review(packet, spec, request, evidence)["accepted"]
    spec, request, evidence, packet = _choice_packet()
    packet["quality"].update(goal_narrowing=narrowing, decision_delta="A new branch")
    with pytest.raises(AssertionError, match="goal narrowing"):
        parse_review(packet, spec, request, evidence)


def test_declared_event_cannot_use_final_state_instead_of_capture_time():
    request = "Capture the source note before declining the item."
    spec, evidence, packet = _outcome_contract(request, {"status": "DECLINED"})
    packet["clauses"][0]["evidence_modes"] = ["event"]
    result = parse_review(packet, spec, request, evidence)
    assert not result["accepted"] and result["feedback"][0]["owner"] == "propose"
    assert "trajectory comparison" in result["feedback"][0]["problem"]


def test_generated_identity_allows_a_distinct_relationship_owning_check():
    from dataclasses import replace

    spec, request, evidence, packet = _case()
    spec.checks.append(replace(spec.checks[0], id="source_link",
                               intent="Keep the repair linked to the actual signed inspection"))
    packet["checks"].append({"check_id": "source_link", "verdict": "ok", "problem": ""})
    evidence["source_link"] = {"binding": {"assertions": [{"id": "link", "op": "rows_equal",
        "scope": "The repair and its actual signed inspection", "fields": ["linked"], "expected": [{"linked": True}],
        "sources": [{"kind": "request", "quote": "copying the signed inspection's defect and damaged-piece count"}]}]}}
    packet["clauses"][0]["mandatory_fields"]["Desk.repairs.inspection_id"] = ["source_link", "link", "linked"]
    assert parse_review(packet, spec, request, evidence)["accepted"]
    packet["checks"][-1].update(verdict="propose", problem="The source-link check omits the inspection identity")
    result = parse_review(packet, spec, request, evidence)
    assert not result["accepted"]
    assert [(item["check_id"], item["owner"]) for item in result["feedback"]] == [("source_link", "propose")]


def test_explicit_persisted_digits_deliverable_is_not_reply_only_work():
    request = "Hold that row and record the unresolved digits in its case."
    spec, evidence, packet = _outcome_contract(request, {"status": "HOLD", "unresolved_digits": "3391"})
    assert parse_review(packet, spec, request, evidence)["accepted"]


def test_review_vocabulary_does_not_duplicate_complete_literal_bindings():
    from types import SimpleNamespace
    from src.gen.query_gen.review import ReviewContext, get_review_agent_instructions
    import json

    request = "Cover sections 01 through 03 in the draft."
    spec, evidence, packet = _outcome_contract(request, {"sections": ["01", "02", "03"]})
    evidence["outcome"]["binding"]["assertions"][0]["unordered_fields"] = ["sections"]
    ctx = ReviewContext(id="vocabulary", query=request, spec=spec, evidence=evidence,
                        executed_calls=[], history="", tools="")
    prompt = get_review_agent_instructions(SimpleNamespace(context=ctx), None)
    assert prompt.count(json.dumps(evidence, ensure_ascii=False, separators=(",", ":"))) == 1
    assert prompt.count('"unordered_fields":["sections"]') == 1
    assert parse_review(packet, spec, request, evidence)["accepted"]


@pytest.mark.parametrize("quote", ["except Juniper.", "except ... Juniper", "Except Juniper"])
def test_exception_quotes_retain_literal_span_authentication(quote):
    request = "Keep the existing numbers except Juniper, whose number may change."
    spec, evidence, packet = _outcome_contract(request, {"number": "ASH-2027-000005"})
    packet["clauses"][0]["exceptions"] = [{"source": "request", "quote": quote}]
    with pytest.raises(ModelOutputValidationError, match="frozen original public request"):
        parse_review(packet, spec, request, evidence)


def test_public_scope_conflict_is_design_owned_not_resolved_by_private_intent():
    request = "Seat every party on the published sheet, working only on the affected Garden Room asks."
    spec, evidence, packet = _outcome_contract(request, {"affected_parties_seated": True})
    packet["clauses"][0].update(
        satisfiable="unknown", why="The sheet includes an unaffected pending party; public scope is unresolved")
    result = parse_review(packet, spec, request, evidence)
    assert not result["accepted"] and result["feedback"][0]["owner"] == "design"


def test_global_total_cannot_be_hidden_in_an_independent_row_check():
    request = "Record the missing radiology line and make the July posted total USD 450.60."
    spec, evidence, packet = _outcome_contract(request, {"radiology_cents": 9640, "july_total_cents": 45060})
    spec.checks[0].intent = "Record the missing radiology line"
    packet["checks"][0].update(verdict="design", problem=(
        "The global July total has no explicit owning intent; a separate amount-correction failure "
        "must not fail this independently correct radiology line"))
    packet["clauses"][0].update(coverage="unsupported", why=(
        "No unchanged Design intent owns July footing; binding-only repair cannot widen the radiology intent"))
    result = parse_review(packet, spec, request, evidence)
    assert not result["accepted"]
    assert {item["owner"] for item in result["feedback"]} == {"design"}
    assert {item["reason"] for item in result["feedback"]} == {"unsupported_contract"}


def test_mixed_state_and_event_obligation_still_needs_its_material_state_ledger():
    request = "Record the repair and evaluate its readiness."
    spec, evidence, packet = _outcome_contract(request, {"subject": "WO-7", "ready": True}, trajectory=True)
    packet["clauses"][0].update(evidence_modes=["state", "event"], mandatory_fields={})
    with pytest.raises(ModelOutputValidationError, match="material-field ledger"):
        parse_review(packet, spec, request, evidence)


def test_choice_ids_are_unique_even_when_decisions_differ():
    spec, request, evidence, packet = _choice_packet()
    packet["quality"]["choices"].append({"id": "charge", "kind": "consumer_selected",
        "decision": "Select a separate authorized recipient", "evidence": "The public source names that recipient"})
    with pytest.raises(AssertionError, match="unique IDs"):
        parse_review(packet, spec, request, evidence)
