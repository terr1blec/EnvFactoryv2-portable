import ast
import json
from pathlib import Path

import pytest

from src.analysis.query_writing import WRITING_DIMENSIONS, WRITING_LABELS, writing_features
from src.analysis.task_quality_report import build_report, render_markdown


LABELS = {"length": "short", "form": "casual", "organization": "goal_first", "protection": "summary"}


def save(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value), encoding="utf-8")


def legacy(tmp_path, phase_labels=None, construction_labels=None):
    phases = [{"id": "phase_1", "envs": [], "status": "done"},
              {"id": "phase_2", "envs": [], "status": "pending"}]
    if phase_labels is not None:
        for phase in phases:
            phase["writing_style"] = phase_labels
    best = {"query": "I need your help. Don't change it; keep it exactly as it is.", "covered": ["phase_1"],
            "construction": {"writing_style": construction_labels} if construction_labels is not None else {}}
    path = tmp_path / "legacy.json"
    save(path, {"id": "old", "scenarios": [{"phases": phases, "turns": [{"best_task": best}]}]})
    return path


def test_old_queries_have_features_but_no_guessed_quota_labels(tmp_path):
    report = build_report([legacy(tmp_path)])
    writing = report["query_writing"]
    for key in WRITING_DIMENSIONS:
        assert writing["labels"]["planned"][key]["unknown"] == 2
        assert writing["labels"]["planned"][key]["counts"] == {}
        assert writing["labels"]["committed"][key]["unknown"] == 1
    assert writing["committed_queries_observed"] == 1
    assert writing["features_committed"]["protection_count"]["counts"] == {2: 1}
    committed, pending = report["lifecycles"][0]["phases"]
    assert committed["writing_features"]["value"]["opening_boilerplate"] == "i need"
    assert pending["writing_features"]["status"] == "unknown"
    assert writing["features_committed"]["characters"]["observed"] == 1
    assert "## Query writing" in render_markdown(report)
    assert "Missing historical labels remain unknown" in render_markdown(report)


def test_planned_and_committed_label_denominators_are_separate(tmp_path):
    report = build_report([legacy(tmp_path, LABELS)])
    for key, value in LABELS.items():
        assert report["query_writing"]["labels"]["planned"][key]["counts"] == {value: 2}
        assert report["query_writing"]["labels"]["committed"][key]["counts"] == {value: 1}
    assert report["query_writing"]["features_committed"]["sentences"]["counts"] == {2: 1}


def test_construction_labels_only_fallback_when_phase_field_absent(tmp_path):
    report = build_report([legacy(tmp_path, construction_labels=LABELS)])
    assert report["query_writing"]["labels"]["planned"]["length"]["counts"] == {"short": 1}
    assert report["query_writing"]["labels"]["planned"]["length"]["unknown"] == 1
    report = build_report([legacy(tmp_path, {"length": "invalid", "form": "ticket"}, LABELS)])
    assert report["query_writing"]["labels"]["committed"]["length"]["unknown"] == 1
    assert report["query_writing"]["labels"]["committed"]["form"]["counts"] == {"ticket": 1}
    assert report["query_writing"]["labels"]["committed"]["protection"]["unknown"] == 1


@pytest.mark.parametrize("bad", [None, 3, True, [], {}, "invented", ""])
def test_bad_dimension_values_stay_unknown(tmp_path, bad):
    report = build_report([legacy(tmp_path, {"length": bad})])
    assert report["query_writing"]["labels"]["committed"]["length"]["unknown"] == 1


def test_bundle_uses_saved_text_and_merged_plan_labels_without_running_code(tmp_path):
    folder = tmp_path / "bundle"
    save(folder / "plan.json", {"phases": [{"id": "phase_1", "envs": [], "writing_style": LABELS}]})
    save(folder / "lifecycle.json", {"id": "bundle", "scenarios": [{"phases": [{"id": "phase_1", "status": "done"}], "turns": ["phase_0"]}]})
    save(folder / "phase_0" / "task.json", {"best_task": {"covered": ["phase_1"], "query": "not the saved text"}})
    (folder / "phase_0" / "task.md").write_text("Keep it.\n", encoding="utf-8")
    (folder / "phase_0" / "reward.py").write_text('raise RuntimeError("must not execute")\n')
    save(folder / "phase_0" / "construction.json", {})
    before = {path: path.read_bytes() for path in folder.rglob("*") if path.is_file()}
    report = build_report([folder])
    phase = report["lifecycles"][0]["phases"][0]
    assert phase["writing_style"]["length"]["value"] == "short"
    assert phase["writing_features"]["value"]["characters"] == 9
    assert phase["writing_features"]["value"]["protection_terms"]["keep"] == 1
    assert before == {path: path.read_bytes() for path in folder.rglob("*") if path.is_file()}
    (folder / "phase_0" / "task.md").unlink()
    missing = build_report([folder])["query_writing"]
    assert missing["committed_queries_observed"] == 0
    assert missing["features_committed"]["characters"]["unknown"] == 1


def test_tokens_are_exact_casefolded_and_apostrophe_normalized():
    text = "I’m here. DON’T keep keepers; stay stays; exactly as before. Do not panic! Your book isn't mine?"
    features = writing_features(text)
    assert features["characters"] == len(text)
    assert features["sentences"] == 4
    assert features["negation_terms"]["don't"] == 1
    assert features["negation_terms"]["not"] == 1
    assert features["negation_count"] == 2
    assert features["protection_terms"] == {"keep": 1, "stay": 1, "unchanged": 0, "preserve": 0, "exactly as": 1}
    assert features["first_person_count"] == 2
    assert features["second_person_count"] == 1
    assert writing_features("Keep keep2 keep_it upkeep.")["protection_terms"]["keep"] == 1


@pytest.mark.parametrize(("text", "form", "bullets", "numbered"), [
    ("plain text", "none", 0, 0),
    ("- one\n  * two\n• three", "bulleted", 3, 0),
    ("1. one\n  2) two", "numbered", 0, 2),
    ("- one\n2. two", "mixed", 1, 1),
    ("2026.11.24 and x - y", "none", 0, 0),
])
def test_list_form(text, form, bullets, numbered):
    features = writing_features(text)
    assert features["list_form"] == form
    assert features["bullet_items"] == bullets
    assert features["numbered_items"] == numbered


def test_analysis_label_vocabulary_matches_generator_without_importing_runtime():
    source = Path(__file__).resolve().parents[1] / "src" / "gen" / "query_gen" / "writing.py"
    module = ast.parse(source.read_text(encoding="utf-8"))
    values = next(node.value for node in module.body if isinstance(node, ast.Assign)
                  and any(isinstance(target, ast.Name) and target.id == "WRITING_VALUES" for target in node.targets))
    assert WRITING_LABELS == ast.literal_eval(values)


def test_empty_queries_and_openings_are_deterministic():
    assert writing_features("")["sentences"] == 0
    assert writing_features("   ...!?  ")["sentences"] == 0
    assert writing_features("ＰＬＥＡＳＥ keep it")["opening_boilerplate"] == "please"
    assert writing_features("Pleasekeep it")["opening_boilerplate"] == "none"
    assert writing_features("Could you help?")["opening_trigram"] == "could you help"
    assert build_report()["query_writing"]["committed_queries_observed"] == 0
