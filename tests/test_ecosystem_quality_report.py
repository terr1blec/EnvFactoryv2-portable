import json

from scripts.analysis.ecosystem_quality_report import quality_rows
from src.gen.eco_gen.grade import grade_inputs
from src.gen.eco_gen.registry import handoff_validation_version, handoff_fingerprint
from src.gen.rubrics import GRADE_VERSION
from src.gen.env_gen.library import sha256_bytes


def test_report_counts_missing_members_and_expires_stale_evidence(tmp_path):
    library = tmp_path / "library"
    names = {"A": "a", "B": "b"}
    spec = {"name": "Linked", "environments": names, "handoffs": [{"producer": "A", "recipient": "B"}]}
    ecosystems = {"Linked": spec}
    entries = {}
    def row():
        return quality_rows(ecosystems, entries, library)[0][1:]
    assert row() == (0, 2, "pending", "unassessed")
    for name in names:
        path = tmp_path / (name + ".py")
        path.write_bytes(name.encode())
        entries[name] = {"path": str(path), "code_sha256": sha256_bytes(path.read_bytes())}
        if name == "A":
            assert row() == (1, 2, "pending", "unassessed")
    spec["handoff_validation"] = {"passed": True, "contract_hash": handoff_fingerprint(spec),
                                  "source_hashes": {n: e["code_sha256"] for n, e in entries.items()}}
    snapshot = grade_inputs(spec, entries, library/"sketches", library/"judges", library/"research")
    folder = library/"reports/ecosystem/Linked/old"
    folder.mkdir(parents=True)
    (folder/"grade.json").write_text(json.dumps({"ecosystem": "Linked", "snapshot_hash": snapshot.grade_key(),
        "grade_version": GRADE_VERSION, "handoff_validation_version": handoff_validation_version(spec), "status": "passed"}))
    assert row() == (2, 2, "passed", "passed")
    path.write_bytes(b"revised")
    assert row() == (2, 2, "pending", "unassessed")


def test_atlas_reports_whole_ecosystem_repair_without_a_member_field(tmp_path):
    from src.analysis.ecosystem_atlas import add_delivery_progress

    row = {"name": "Linked", "state": "complete"}
    direct = {"linked_repair": {"ecosystem": "Linked", "purpose": "ecosystem_repair", "state": "RUNNING", "pid": 42}}
    add_delivery_progress(row, direct, {"state": "COMPLETED"}, {}, tmp_path, {}, {})
    assert row["state"] == "checking" and row["state_detail"] == "repairing"
    assert row["repair"]["member"] == "Linked" and row["job"] == "42"
