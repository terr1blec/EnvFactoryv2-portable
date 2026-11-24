"""Synthetic offline reconstructions, not imports or executions of historical environments.

The three audited shapes are draft-discard/rebuild, household correction history,
and optional museum placement/notes. All identities and content below are invented.
"""
from copy import deepcopy

import pytest

from src.gen.grade_gen.grade import CheckSpec, GradeSpec, bind_grade_spec, compile_grade_fcn


def rows(name, expected, fields=None, op="rows_equal"):
    return {"id": name, "op": op, "scope": name,
            "fields": fields or list(expected[0]), "expected": expected,
            "sources": [{"kind": "tool", "tool": "synthetic_read"}]}


def preserved(collection):
    return {"id": collection, "op": "unchanged", "scope": collection,
            "env": "Env", "path": [collection], "shape": "collection",
            "where": {}, "ignore_fields": [],
            "sources": [{"kind": "request", "quote": "Keep protected records unchanged."}]}


def grader(assertions, observer):
    binding = {"assertions": assertions,
               "allowed_variation": "Only authority-permitted self-correction and presentation."}
    spec = GradeSpec(subgoals=[CheckSpec("outcome", "Respect the authoritative evidence.", binding)])
    return compile_grade_fcn(bind_grade_spec(spec, observer, drift={}), execution_timeout=5)


def outcome(grade, initial, final, trajectory=()):
    report = grade.evaluate(list(trajectory), initial, final)
    assert not report.error, report.error
    return report


LEGAL_OBSERVER = '''def observe(check_id, assertion_id, trajectory, initial_state, final_state):
    notices = table(final_state, "notices", env="Env")
    if assertion_id == "notice":
        selected = [row for row in notices.values() if row["source"] == "statute-A"]
        if REFINED:
            selected = [row for row in selected if row["status"] == "published"]
        return selected
    if assertion_id == "inactive":
        claims = inactive_claims(notices, status_field="status", allowed={"discarded"},
            check=lambda row: row["source"] == "statute-A"
                and row["notice_reference"] is None and row["published_at"] is None
                and row["draft_id"] not in initial_state["Env"]["notices"])
        return [{"@record": claims, "verified": True}]
    return []
'''


def test_legalclinic_discard_rebuild_is_not_an_extra_standing_notice():
    expected = {"source": "statute-A", "version": 1, "status": "published",
                "effective_date": "2031-04-01", "anchor": "section-4", "successor": 2}
    initial = {"Env": {"notices": {}, "retired": {"r": {"status": "retired", "reason": "wrongly_tracked"}}}}
    reference = deepcopy(initial)
    reference["Env"]["notices"]["n"] = {**expected, "draft_id": "n", "notice_reference": "public-A",
                                            "published_at": "2031-04-02T10:00:00Z"}
    alternative = deepcopy(reference)
    alternative["Env"]["notices"]["discard"] = {
        **expected, "status": "discarded", "anchor": "obsolete-3", "draft_id": "discard",
        "notice_reference": None, "published_at": None}
    assertions = [rows("notice", [expected]), preserved("retired")]
    old = grader(assertions, "REFINED = False\n" + LEGAL_OBSERVER)
    fixed = grader(assertions + [rows("inactive", [{"verified": True}])],
                   "REFINED = True\n" + LEGAL_OBSERVER)
    assert outcome(old, initial, reference).success
    assert not outcome(old, initial, alternative).success
    assert outcome(fixed, initial, reference).success
    assert outcome(fixed, initial, alternative).success
    for field, value in [("anchor", "obsolete-3"), ("effective_date", "2031-03-01"),
                         ("successor", 3), ("version", 2)]:
        wrong = deepcopy(alternative)
        wrong["Env"]["notices"]["n"][field] = value
        assert not outcome(fixed, initial, wrong).success
    for change in ("duplicate", "protected", "active_draft", "published_before_discard", "foreign"):
        wrong = deepcopy(alternative)
        if change == "duplicate":
            wrong["Env"]["notices"]["duplicate"] = deepcopy(wrong["Env"]["notices"]["n"])
        elif change == "protected":
            wrong["Env"]["retired"]["r"]["reason"] = "changed"
        else:
            field, value = {"active_draft": ("status", "draft"),
                            "published_before_discard": ("published_at", "2031-04-01T09:00:00Z"),
                            "foreign": ("source", "other-statute")}[change]
            wrong["Env"]["notices"]["discard"][field] = value
        report = outcome(fixed, initial, wrong)
        assert not report.success
        if change in {"active_draft", "published_before_discard", "foreign"}:
            assert not report.collateral["passed"]


BOX_OBSERVER = '''def observe(check_id, assertion_id, trajectory, initial_state, final_state):
    orders = table(final_state, "orders", env="Env")
    if assertion_id == "sale":
        return [orders["sale"]]
    if assertion_id == "preview":
        return [orders["preview"]]
    if assertion_id == "clearing_reason":
        return [{**correction, "order": "preview", "@record": orders["preview"]["@record"]}
                for correction in orders["preview"]["corrections"]]
    return []
'''


def test_boxoffice_household_only_multistep_history_already_passes_historical_projection():
    sale = {"order": "sale", "household_reference": "home-C", "buyer_name": "Synthetic Buyer",
            "buyer_email": "buyer@example.invalid", "source": "opening", "status": "open",
            "performance": "opening", "total_usd": 80, "paid_usd": 80,
            "lines": [{"seat": "A1", "price_type": "adult", "unit_price_usd": 80}]}
    preview = {**sale, "order": "preview", "performance": "preview", "source": ""}
    reason = {"reason_code": "WRONG_CAMPAIGN_SOURCE", "fields_changed": ["source"]}
    initial = {"Env": {"orders": {"sale": {**sale, "household_reference": "home-A", "corrections": []},
                                   "preview": {**preview, "source": "opening", "corrections": []}},
                       "protected": {"comp": {"source": "opening", "status": "open", "total_usd": 0},
                                     "duplicate": {"status": "voided"}}}}
    reference = deepcopy(initial)
    reference["Env"]["orders"]["sale"] = {**sale, "corrections": [
        {"corrected_at": "2031-04-02T10:00:00Z", "reason_code": "WRONG_HOUSEHOLD",
         "fields_changed": ["household_reference"], "prior_values": {"household_reference": "home-A"}}]}
    reference["Env"]["orders"]["preview"] = {**preview, "corrections": [reason]}
    alternative = deepcopy(reference)
    alternative["Env"]["orders"]["sale"]["corrections"] = [
        {"corrected_at": "2031-04-02T09:00:00Z", "reason_code": "WRONG_HOUSEHOLD",
         "fields_changed": ["household_reference"], "prior_values": {"household_reference": "home-A"}},
        {"corrected_at": "2031-04-02T10:00:00Z", "reason_code": "WRONG_HOUSEHOLD",
         "fields_changed": ["household_reference"], "prior_values": {"household_reference": "home-B"}}]
    assertions = [rows("sale", [sale]), rows("preview", [preview]),
                  rows("clearing_reason", [{**reason, "order": "preview"}]), preserved("protected")]
    historical = grader(assertions, BOX_OBSERVER)
    refined = grader(deepcopy(assertions), BOX_OBSERVER)
    for grade in (historical, refined):
        assert outcome(grade, initial, reference).success
        assert outcome(grade, initial, alternative).success
        for field, value in [("household_reference", "home-B"), ("buyer_email", "other@example.invalid"),
                             ("total_usd", 79), ("source", "lookalike")]:
            wrong = deepcopy(alternative)
            wrong["Env"]["orders"]["sale"][field] = value
            assert not outcome(grade, initial, wrong).success
        wrong = deepcopy(alternative)
        wrong["Env"]["orders"]["preview"]["corrections"] = []
        assert not outcome(grade, initial, wrong).success
        wrong = deepcopy(alternative)
        wrong["Env"]["protected"]["duplicate"]["status"] = "open"
        assert not outcome(grade, initial, wrong).success


MUSEUM_OBSERVER = '''def observe(check_id, assertion_id, trajectory, initial_state, final_state):
    if assertion_id == "items":
        versions = table(final_state, "versions", env="Env")
        return [{**item, "@record": version["@record"]}
                for version in versions.values() for item in version["items"]]
    return []
'''


def test_citymuseum_optional_presentation_is_not_evidence_identity_or_helper_ordering():
    items = [{"object": obj, "attribution_version": 1, "check": check, "finding": "supports",
              "revision": "scan-corrected", "work": "work-A", "author": "author-A",
              "edition": "printing-A", "loan": loan, "display_order": index, "label_note": ""}
             for index, (obj, check, loan) in enumerate(
                 [("object-A", "check-A", "loan-A"), ("object-B", "check-B", "loan-B")], 1)]
    initial = {"Env": {"versions": {}, "protected": {"loan-C": {"status": "refused"},
                                                     "edition-B": {"status": "current"}}}}
    reference = deepcopy(initial)
    reference["Env"]["versions"]["1"] = {"items": items}
    reordered = deepcopy(reference)
    reordered["Env"]["versions"]["1"]["items"].reverse()
    alternative = deepcopy(reordered)
    for index, item in enumerate(alternative["Env"]["versions"]["1"]["items"], 1):
        item.update(display_order=index + 10, label_note="Synthetic curatorial note")
    semantic = [field for field in items[0] if field not in {"display_order", "label_note"}]
    old = grader([rows("items", items), preserved("protected")], MUSEUM_OBSERVER)
    fixed = grader([rows("items", items, semantic), preserved("protected")], MUSEUM_OBSERVER)
    assert outcome(old, initial, reference).success
    assert outcome(old, initial, reordered).success
    assert not outcome(old, initial, alternative).success
    assert outcome(fixed, initial, reference).success
    assert outcome(fixed, initial, alternative).success
    for field, value in [("check", "check-B"), ("object", "object-B"), ("attribution_version", 2),
                         ("finding", "challenges"), ("edition", "printing-B"), ("loan", "loan-B")]:
        wrong = deepcopy(alternative)
        wrong["Env"]["versions"]["1"]["items"][1][field] = value
        assert not outcome(fixed, initial, wrong).success
    for change in ("duplicate", "missing", "protected"):
        wrong = deepcopy(alternative)
        selected = wrong["Env"]["versions"]["1"]["items"]
        if change == "duplicate":
            selected.append(deepcopy(selected[0]))
        elif change == "missing":
            selected.pop()
        else:
            wrong["Env"]["protected"]["loan-C"]["status"] = "approved"
        assert not outcome(fixed, initial, wrong).success


@pytest.mark.parametrize("verb,undo", [("send", "cancel"), ("publish", "restore")])
def test_ever_sent_or_published_prohibition_survives_cancel_or_restore(verb, undo):
    observer = '''def observe(check_id, assertion_id, trajectory, initial_state, final_state):
    if assertion_id == "forbidden":
        return [{"target": event["arguments"].get("target")}
                for event in calls(trajectory, tool=FORBIDDEN)
                if event["arguments"].get("target") == "protected"]
    return []
'''
    grade = grader([rows("forbidden", [], ["target"]), preserved("protected")],
                   f"FORBIDDEN = {verb!r}\n" + observer)
    initial = {"Env": {"protected": {"p": {"status": "original"}}}}
    assert outcome(grade, initial, deepcopy(initial)).success
    event = {"call_id": 1, "name": verb, "arguments": {"target": "protected"}, "result": {}}
    reverted = {"call_id": 2, "name": undo, "arguments": {"target": "protected"}, "result": {}}
    assert not outcome(grade, initial, deepcopy(initial), [event, reverted]).success
    assert outcome(grade, initial, deepcopy(initial), [{**event, "result": None}]).success


@pytest.mark.parametrize("verb", ["send", "publish"])
def test_required_prior_send_or_publication_cannot_be_inferred_from_current_state(verb):
    observer = '''def observe(check_id, assertion_id, trajectory, initial_state, final_state):
    events = calls(trajectory)
    sent = [index for index, event in enumerate(events)
            if event["name"] == REQUIRED and event["arguments"].get("target") == "subject"]
    completed = [index for index, event in enumerate(events)
                 if event["name"] == "complete" and event["arguments"].get("target") == "subject"]
    return [{"prior_action": bool(sent and completed and sent[0] < completed[0])}]
'''
    grade = grader([rows("prior", [{"prior_action": True}])], f"REQUIRED = {verb!r}\n" + observer)
    initial = {"Env": {}}
    sent = {"call_id": 1, "name": verb, "arguments": {"target": "subject"}, "result": {}}
    complete = {**sent, "call_id": 2, "name": "complete"}
    cancelled = {**sent, "call_id": 3, "name": "cancel"}
    assert outcome(grade, initial, initial, [sent, complete, cancelled]).success
    assert not outcome(grade, initial, initial, [complete]).success
    assert not outcome(grade, initial, initial, [complete, sent]).success
    assert not outcome(grade, initial, initial, [{**sent, "result": None}, complete]).success
