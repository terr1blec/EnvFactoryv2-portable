"""The fresh TabDesk mirror is a frozen, self-contained copy of public owner evidence."""
from copy import deepcopy
import json
from pathlib import Path
import subprocess
import sys

from envs_verified.tools.FieldDesk import FieldDesk, advance
from envs_verified.tools.TabDesk import TabDesk, validate_authoring
import envs_verified.tools.TabDesk as tabdesk_module


STUDY = "CVT-2026-07"


def owner_payload(field, version):
    source = field.get_response_set(version, usable_page_size=500)
    assert len(source["usable_responses"]) == source["usable_total"] == source["counts"]["usable"]
    questions = []
    for question in field.get_form_version(source["form_version"])["questions"]:
        mapped = {"question_code": question["code"]}
        if question["type"] == "SINGLE_ANSWER":
            mapped.update(question_type="categorical", answer_options=[
                {"code": option, "label": option} for option in question["options"]])
        elif question["type"] == "SCALE":
            mapped.update(question_type="rating_1_5", scale_min=question["scale_min"], scale_max=question["scale_max"])
        else:
            assert question["type"] == "TEXT"
            mapped.update(question_type="text", max_length=question["max_length"])
        questions.append(mapped)
    return dict(
        study_case=source["study_case"], set_version=version,
        brief_version=int(source["brief_version"]), form_version=source["form_version"],
        window_start=source["window_start"], window_end=source["window_end"], issued_at=source["issued_at"],
        counts={key: source["counts"][key] for key in ("usable", "withdrawn", "excluded")}
               | {"total": source["counts"]["total_collected"]},
        questions=questions,
        usable_responses=[{key: row[key] for key in ("response_id", "site_code", "captured_at", "answers")}
                          for row in source["usable_responses"]],
        withdrawn_response_ids=[row["response_id"] for row in source["withdrawn_responses"]],
        excluded_response_ids=[row["response_id"] for row in source["excluded_responses"]],
        content_digest=source["content_digest"],
    )


def read_mirror(desk, version):
    rows, token = [], None
    while True:
        page = desk.get_response_set_version(STUDY, version, page_size=200, page_token=token)
        assert "error" not in page, page
        rows.extend(page["usable_responses"]["rows"])
        token = page["usable_responses"]["next_page_token"]
        if token is None:
            return {key: page[key] for key in (
                "study_case", "set_version", "brief_version", "form_version", "window_start", "window_end",
                "issued_at", "counts", "questions", "withdrawn_response_ids", "excluded_response_ids", "content_digest"
            )} | {"usable_responses": rows}


def test_fresh_default_v2_matches_every_public_owner_row_and_definition():
    expected = owner_payload(FieldDesk({}), 2)
    desk = TabDesk({})
    assert read_mirror(desk, 2) == expected
    assert len(expected["usable_responses"]) == 412
    assert expected["withdrawn_response_ids"] == [f"R-{number}" for number in range(2613, 2619)]
    before = deepcopy(desk.config.model_dump())
    assert "error" not in desk.record_response_set_version(**expected)
    assert desk.config.model_dump() == before  # Identical v2 imports are idempotent.
    validate_authoring({}, before, "seed")


def test_existing_serialized_versions_are_not_rewritten_to_the_new_default():
    field = FieldDesk({})
    desk = TabDesk({"response_sets": {}})
    assert "error" not in desk.record_response_set_version(**owner_payload(field, 1))
    assert "error" not in desk.record_response_set_version(**owner_payload(field, 2))
    legacy = desk.config.model_dump()
    # Representative older persisted local vocabulary/content; loading is not migration.
    legacy["response_sets"]["2"]["questions"][-1] = {
        "question_code": "Q8", "question_type": "categorical", "answer_options": [{"code": "1", "label": "Yes"}],
        "scale_min": None, "scale_max": None, "max_length": None,
    }
    for row in legacy["response_sets"]["2"]["usable_responses"]:
        if "Q8" in row["answers"]:
            row["answers"]["Q8"] = "1"
    legacy["response_sets"]["2"]["content_digest"] = "legacy-local-digest"
    loaded = TabDesk(deepcopy(legacy))
    assert loaded.config.model_dump() == legacy
    old_v1 = read_mirror(loaded, 1)
    assert old_v1 == owner_payload(field, 1)
    refused = loaded.record_response_set_version(**owner_payload(field, 2))
    assert refused["error"]["code"] == "conflicting_recorded_version"
    assert loaded.config.model_dump() == legacy
    assert read_mirror(loaded, 1) == old_v1


def test_real_v3_bulk_import_preserves_all_rows_and_old_version_and_updates_figures():
    field = FieldDesk(advance(FieldDesk({}).config.model_dump(), "2026-07-20T20:00:00+00:00"))
    desk = TabDesk({"current_time": "2026-07-20T20:00:00+00:00"})
    old_v2 = read_mirror(desk, 2)
    result_v2 = desk.run_rating_summary(STUDY, "OWNER-Q5", 2, 3, "Q5", mean_precision=4)
    assert "error" not in result_v2
    frequency_v2 = desk.run_question_frequency(STUDY, "OWNER-Q3", 2, 3, "Q3")
    assert "error" not in frequency_v2
    # The documented respondent instructions are test inputs, not invented response data.
    corrected = field.correct_response_answer(
        "R-2214", "Q5", 4, "2026-07-20T19:00:00Z", "PHONE", "Respondent corrected Q5 from 2 to 4")
    withdrawn = field.withdraw_response(
        "R-2308", "RESPONDENT_REQUEST", "2026-07-20T19:15:00Z", "PHONE", "Respondent requested withdrawal")
    assert "error" not in corrected and "error" not in withdrawn
    assert "error" not in field.issue_response_set("2", 4, "2026-07-06", "2026-07-17")
    expected = owner_payload(field, 3)
    before = deepcopy(desk.config.model_dump())
    imported = desk.record_response_set_version(**expected)
    assert "error" not in imported, imported
    assert expected["counts"] == {"usable": 411, "withdrawn": 7, "excluded": 0, "total": 418}
    assert read_mirror(desk, 3) == expected
    assert read_mirror(desk, 2) == old_v2
    assert desk.get_response_set_version(STUDY, 2)["status"] == "superseded"
    validate_authoring(before, desk.config.model_dump(), "advance")
    result_v3 = desk.run_rating_summary(STUDY, "OWNER-Q5", 3, 3, "Q5", mean_precision=4,
                                       revision_reason="Respondent correction and withdrawal")
    assert "error" not in result_v3
    old_rows = {row["group_label"]: row for row in result_v2["rows"]}
    new_rows = {row["group_label"]: row for row in result_v3["rows"]}
    assert (old_rows["Z2"]["base"], new_rows["Z2"]["base"]) == (173, 173)
    assert (old_rows["Z2"]["mean"], new_rows["Z2"]["mean"]) == (3.0, 3.0116)
    assert (old_rows["Z3"]["base"], new_rows["Z3"]["base"]) == (136, 135)
    frequency_v3 = desk.run_question_frequency(STUDY, "OWNER-Q3", 3, 3, "Q3",
                                              revision_reason="Respondent withdrawal")
    assert "error" not in frequency_v3
    assert (frequency_v2["base_counts"]["question_base"], frequency_v3["base_counts"]["question_base"]) == (412, 411)
    old_other = next(row for row in frequency_v2["rows"] if row["answer_code"] == "OTHER")
    new_other = next(row for row in frequency_v3["rows"] if row["answer_code"] == "OTHER")
    assert new_other["count"] == old_other["count"] - 1
    assert TabDesk(desk.config.model_dump()).config.model_dump() == desk.config.model_dump()


def test_single_file_export_needs_no_peer_module_or_external_fixture(tmp_path):
    standalone = tmp_path / "TabDesk.py"
    standalone.write_text(Path(tabdesk_module.__file__).read_text())
    script = """
import importlib.util, json, sys, types
# The host supplies only the ordinary tool decorator, not a peer business environment.
decorator = types.ModuleType('src.utils.decorator')
decorator.tool = lambda function: function
sys.modules['src.utils.decorator'] = decorator
spec = importlib.util.spec_from_file_location('standalone_tabdesk', sys.argv[1])
module = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = module
spec.loader.exec_module(module)
print(json.dumps(module.TabDesk({}).config.response_sets['2'].model_dump()))
"""
    result = subprocess.run([sys.executable, "-I", "-B", "-c", script, str(standalone)],
                            cwd=tmp_path, capture_output=True, text=True, check=True)
    exported = json.loads(result.stdout)
    expected = owner_payload(FieldDesk({}), 2)
    assert exported["usable_responses"] == expected["usable_responses"]
    assert exported["content_digest"] == expected["content_digest"]
