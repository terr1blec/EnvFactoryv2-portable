"""History semantics and artifact boundaries, independent of generation dependencies."""
import json

import pytest

from src.app.env_evo_viewer import create_app, normalize_documents


def revision(**changes):
    return {
        "action": "repair", "reason": "Expose valid table names",
        "before_sha256": "before", "after_sha256": "after",
        "edit_id": "edit-1", "trigger_batch": "batch-1",
        "validation": {"passed": True, "checks": {"interface": "passed", "references": "skipped"}},
        **changes,
    }


def write(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data), encoding="utf-8")


@pytest.fixture
def client(tmp_path):
    write(tmp_path / "configs/environment_config.json", {
        "Desk": {"code_sha256": "after-2", "admitted_at": "2026-10-28T00:00:00Z"},
        "NoHistory": {"version": "v3"},
    })
    write(tmp_path / "envs/evolution/Desk.json", {"env_name": "Desk", "revisions": [
        revision(published_at="2026-10-28T00:00:00Z"),
        revision(before_sha256="gap", after_sha256="after-2", edit_id="edit-2",
                 trigger_batch="batch-2", published_at="2026-10-27T00:00:00Z"),
    ]})
    app = create_app(root=tmp_path)
    app.testing = True
    return app.test_client()


def artifact_url(client, step=1):
    return client.get("/env-evo/api/catalog").json["environments"][0]["revisions"][step - 1]["artifact_url"]


def test_catalog_keeps_publication_order_and_distinguishes_gaps_from_current_match(client):
    catalog = client.get("/env-evo/api/catalog").json
    desk, no_history = catalog["environments"]
    assert desk["baseline_sha256"] == "before"
    assert desk["revisions"][0]["raw"]["edit_id"] == "edit-1"  # Not sorted by timestamp
    assert desk["revisions"][1]["gap_before"] is True
    assert desk["gap_count"] == 1
    assert desk["current_matches_latest"] is True
    assert no_history["revisions"] == []
    assert catalog["stats"] == {
        "environments": 2, "evolved": 1, "revisions": 2, "actions": {"repair": 2},
    }


def test_skipped_missing_and_failed_checks_are_not_conflated(client):
    checks = client.get("/env-evo/api/catalog").json["environments"][0]["revisions"][0]["checks"]
    assert checks == {"interface": "passed", "runtime": "unknown", "regression": "unknown", "references": "skipped"}
    result = normalize_documents([{"data": {"env_name": "Desk", "revisions": [
        revision(validation={"checks": {"runtime": False, "regression": "error"}}),
    ]}}])
    assert result["environments"][0]["revisions"][0]["checks"]["runtime"] == "failed"
    assert result["environments"][0]["revisions"][0]["passed"] is None


def test_import_history_only_is_ephemeral_and_cannot_fetch_local_artifacts(client):
    response = client.post("/env-evo/api/import", json={"documents": [
        {"name": "History.json", "data": {"env_name": "ImportedDesk", "revisions": [revision()]}},
    ]})
    env = response.json["environments"][0]
    assert response.status_code == 200
    assert env["registry"] is None
    assert "artifact_url" not in env["revisions"][0]
    assert response.json["imported"] is True
    assert "ImportedDesk" not in [e["name"] for e in client.get("/env-evo/api/catalog").json["environments"]]


def test_bad_document_does_not_hide_good_document_and_all_bad_import_fails(client, tmp_path):
    (tmp_path / "envs/evolution/broken.json").write_text("{", encoding="utf-8")
    assert client.get("/env-evo/api/catalog").json["stats"]["evolved"] == 1
    assert client.get("/env-evo/api/catalog").json["warnings"]
    response = client.post("/env-evo/api/import", json={"documents": [
        {"name": "bad.json", "data": {"env_name": "Bad", "revisions": [None]}},
        {"name": "good.json", "data": {"env_name": "Good", "revisions": []}},
    ]})
    assert response.status_code == 200 and len(response.json["warnings"]) == 1
    assert client.post("/env-evo/api/import", json={"documents": [{"data": []}]}).status_code == 400
    assert client.post("/env-evo/api/import", json={"documents": [None]}).status_code == 400


def test_page_and_assets(client):
    assert client.get("/env-evo/").status_code == 200
    for asset in ("env_evo_viewer.css", "env_evo_viewer.js"):
        assert client.get("/env-evo/assets/" + asset).status_code == 200


def test_local_attachments_and_missing_history(client, tmp_path):
    folder = tmp_path / "tasks/batch-1/logs/EnvEvo"
    write(folder / "decision.json", {"environment": "Desk", "action": "repair", "required_behavior": ["Valid names"]})
    write(folder / "validation.json", {"regression": {"baseline": {"passed": False}, "candidate": {"passed": True}}})
    write(folder / "result.json", {"edit_id": "edit-1"})
    (folder / "revision.diff").write_text("--- old\n+++ new\n-guess\n+valid names\n", encoding="utf-8")
    result = client.get(artifact_url(client)).json
    assert result["decision"]["required_behavior"] == ["Valid names"]
    assert result["validation"]["regression"]["baseline"]["passed"] is False
    assert "+valid names" in result["diff"]
    assert result["warnings"] == []
    missing = client.get(artifact_url(client, 2)).json
    assert missing["diff"] is None and missing["warnings"]


def test_versioned_reports_are_read_with_the_same_artifact_boundaries(client, tmp_path):
    relative = "reports/environments/operation-1/actions/000/attempts/000"
    write(tmp_path / "envs/evolution/Desk.json", {"env_name": "Desk", "revisions": [
        revision(artifact_path=relative),
    ]})
    folder = tmp_path / "tasks/batch-1" / relative
    write(folder / "decision.json", {"environment": "Desk", "action": "repair"})
    write(folder / "validation.json", {"passed": True})
    write(folder / "result.json", {"edit_id": "edit-1"})
    (folder / "revision.diff").write_text("+fixed\n")
    result = client.get(artifact_url(client)).json
    assert result["validation"]["passed"] and result["diff"] == "+fixed\n"
    assert not result["warnings"]
    outside = tmp_path / "outside.json"
    write(outside, {"environment": "Desk"})
    (folder / "decision.json").unlink()
    (folder / "decision.json").symlink_to(outside)
    assert client.get(artifact_url(client)).json["decision"] is None


def test_unknown_revision_and_stale_reference_are_rejected(client):
    assert client.get("/env-evo/api/environments/Unknown/revisions/1/artifacts").status_code == 404
    assert client.get("/env-evo/api/environments/Desk/revisions/0/artifacts").status_code == 404
    assert client.get("/env-evo/api/environments/Desk/revisions/1/artifacts?ref=old").status_code == 409


def test_artifacts_do_not_follow_external_batch_or_file_symlinks(client, tmp_path):
    outside = tmp_path / "outside"
    write(outside / "logs/EnvEvo/decision.json", {"environment": "Desk"})
    (tmp_path / "tasks").mkdir()
    (tmp_path / "tasks/batch-1").symlink_to(outside, target_is_directory=True)
    assert client.get(artifact_url(client)).json["decision"] is None
    (tmp_path / "tasks/batch-1").unlink()
    folder = tmp_path / "tasks/batch-1/logs/EnvEvo"
    folder.mkdir(parents=True)
    (folder / "decision.json").symlink_to(outside / "logs/EnvEvo/decision.json")
    assert client.get(artifact_url(client)).json["decision"] is None


def test_rerun_artifact_for_another_edit_is_not_misattributed(client, tmp_path):
    folder = tmp_path / "tasks/batch-1/logs/EnvEvo"
    write(folder / "decision.json", {"environment": "Desk", "action": "repair"})
    write(folder / "result.json", {"edit_id": "different-edit"})
    (folder / "revision.diff").write_text("+unrelated", encoding="utf-8")
    result = client.get(artifact_url(client)).json
    assert result["diff"] is None
    assert "do not match" in result["warnings"][0]


def test_each_action_reads_its_own_artifacts_in_the_same_batch(client, tmp_path):
    revisions = []
    for index, action in enumerate(("repair", "extend")):
        relative = f"logs/EnvEvo/actions/{index:03d}"
        edit = f"action-{index}"
        revisions.append(revision(action=action, edit_id=edit, artifact_path=relative))
        folder = tmp_path / "tasks/batch-1" / relative
        write(folder / "decision.json", {"environment": "Desk", "action": action})
        write(folder / "validation.json", {"reference_replays": index})
        write(folder / "result.json", {"edit_id": edit})
        (folder / "revision.diff").write_text(f"+{action} result", encoding="utf-8")
    write(tmp_path / "envs/evolution/Desk.json", {"env_name": "Desk", "revisions": revisions})
    write(tmp_path / "tasks/batch-1/logs/EnvEvo/decision.json", {"environment": "WrongDesk"})
    for step, action in enumerate(("repair", "extend"), 1):
        result = client.get(artifact_url(client, step)).json
        assert result["decision"]["action"] == action
        assert result["result"]["edit_id"] == f"action-{step - 1}"
        assert result["validation"]["reference_replays"] == step - 1
        assert result["diff"] == f"+{action} result"
        assert result["warnings"] == []


@pytest.mark.parametrize("artifact", [None, "/tmp", "logs/EnvEvo/../EnvEvo", "logs/Elsewhere/actions/000"])
def test_invalid_action_artifact_path_never_falls_back_to_batch_root(client, tmp_path, artifact):
    write(tmp_path / "envs/evolution/Desk.json", {"env_name": "Desk", "revisions": [
        revision(artifact_path=artifact),
    ]})
    write(tmp_path / "tasks/batch-1/logs/EnvEvo/decision.json", {"environment": "Desk"})
    result = client.get(artifact_url(client)).json
    assert result["decision"] is None
    assert result["warnings"]


@pytest.mark.parametrize("linked_part", ["logs", "logs/EnvEvo", "logs/EnvEvo/actions/000"])
def test_artifact_directories_cannot_link_to_another_batch(client, tmp_path, linked_part):
    write(tmp_path / "tasks/batch-2/logs/EnvEvo/actions/000/decision.json", {"environment": "Desk", "action": "repair"})
    write(tmp_path / "envs/evolution/Desk.json", {"env_name": "Desk", "revisions": [
        revision(artifact_path="logs/EnvEvo/actions/000"),
    ]})
    linked = tmp_path / "tasks/batch-1" / linked_part
    linked.parent.mkdir(parents=True)
    linked.symlink_to(tmp_path / "tasks/batch-2" / linked_part, target_is_directory=True)
    result = client.get(artifact_url(client)).json
    assert result["decision"] is None and result["warnings"]


def test_artifacts_allow_a_symlinked_tasks_root(client, tmp_path):
    storage = tmp_path / "task-storage"
    storage.mkdir()
    (tmp_path / "tasks").symlink_to(storage, target_is_directory=True)
    write(storage / "batch-1/logs/EnvEvo/decision.json", {"environment": "Desk", "action": "repair"})
    result = client.get(artifact_url(client)).json
    assert result["decision"]["environment"] == "Desk"


def test_registry_only_and_independent_history_directory(tmp_path):
    registry = tmp_path / "registry.json"
    write(registry, {"Desk": {"code_sha256": "current"}})
    history = tmp_path / "history"
    history.mkdir()
    app = create_app(registry=registry, evolution_dir=history)
    client = app.test_client()
    assert client.get("/env-evo/api/catalog").json["environments"][0]["revisions"] == []
    write(history / "Other.json", {"env_name": "Other", "revisions": [revision()]})
    assert client.get("/env-evo/api/catalog").json["stats"]["environments"] == 2


def test_project_sources_keep_registry_history_and_artifacts_together(client, tmp_path):
    write(tmp_path / "configs/environment_config_new.json", {"Desk": {"code_sha256": "new-after"}})
    write(tmp_path / "envs_new/evolution/Desk.json", {"env_name": "Desk", "revisions": [
        revision(after_sha256="new-after", edit_id="new-edit", reason="New data",
                 trigger_batch_path="/old/checkout/tasks_new/batch-1"),
    ]})
    folder = tmp_path / "tasks_new/batch-1/logs/EnvEvo"
    write(folder / "decision.json", {"environment": "Desk", "action": "repair"})
    write(folder / "result.json", {"edit_id": "new-edit"})
    (folder / "revision.diff").write_text("+new source", encoding="utf-8")
    original = client.get("/env-evo/api/catalog").json
    new = client.get("/env-evo/api/catalog?source=envs_new").json
    assert [s["id"] for s in new["sources"]] == ["envs", "envs_new"]
    assert original["source"]["id"] == "envs"
    assert new["source"]["id"] == "envs_new"
    assert new["stats"]["revisions"] == 1
    desk = new["environments"][0]
    assert desk["registry"]["code_sha256"] == "new-after"
    assert desk["current_matches_latest"] is True
    url = desk["revisions"][0]["artifact_url"]
    assert "source=envs_new" in url
    assert client.get(url).json["diff"] == "+new source"
    assert client.get(url.replace("source=envs_new", "source=envs")).status_code == 409
    assert client.get("/env-evo/api/catalog?source=../../outside").status_code == 400
    assert client.get("/env-evo/api/catalog").json["stats"]["revisions"] == 2


def test_explicit_paths_remain_the_default_project_source(tmp_path):
    write(tmp_path / "configs/environment_config.json", {"Old": {}})
    registry = tmp_path / "configs/environment_config_new.json"
    history = tmp_path / "envs_new/evolution"
    write(registry, {"New": {}})
    history.mkdir(parents=True)
    client = create_app(root=tmp_path, registry=registry, evolution_dir=history).test_client()
    assert client.get("/env-evo/api/catalog").json["source"]["id"] == "envs_new"
    assert client.get("/env-evo/api/catalog?source=envs").json["environments"][0]["name"] == "Old"


def test_custom_paths_and_empty_history_are_selectable(tmp_path):
    write(tmp_path / "configs/environment_config.json", {"Old": {}})
    registry = tmp_path / "custom.json"
    write(registry, {"Custom": {}})
    client = create_app(root=tmp_path, registry=registry, evolution_dir=tmp_path / "missing").test_client()
    result = client.get("/env-evo/api/catalog").json
    assert result["source"]["id"] == "custom"
    assert result["stats"]["evolved"] == 0
    assert result["warnings"]
    assert client.get("/env-evo/api/catalog?source=envs").json["source"]["id"] == "envs"


def test_recorded_batch_outside_task_collections_is_not_read(client, tmp_path):
    write(tmp_path / "outside/batch-1/logs/EnvEvo/decision.json", {"environment": "Desk"})
    write(tmp_path / "envs/evolution/Desk.json", {"env_name": "Desk", "revisions": [
        revision(trigger_batch_path=str(tmp_path / "outside/batch-1")),
    ]})
    assert client.get(artifact_url(client)).json["decision"] is None


@pytest.mark.parametrize("recorded", ["/old/checkout/tasks_new/batch-1", "/old/outside/batch-1"])
def test_recorded_collection_never_falls_back_to_another_collection(client, tmp_path, recorded):
    write(tmp_path / "envs/evolution/Desk.json", {"env_name": "Desk", "revisions": [
        revision(trigger_batch_path=recorded),
    ]})
    # A different collection can contain the same batch name and incomplete
    # artifacts, without an edit ID that would expose the wrong attribution.
    write(tmp_path / "tasks/batch-1/logs/EnvEvo/decision.json", {"environment": "Desk"})
    (tmp_path / "tasks/batch-1/logs/EnvEvo/revision.diff").write_text("+wrong collection")
    result = client.get(artifact_url(client)).json
    assert result["decision"] is None and result["diff"] is None


@pytest.mark.parametrize("absolute", [False, True])
def test_canonical_registry_uses_source_library_history_after_config_promotion(tmp_path, absolute):
    source = tmp_path / "envs_new/tools/Desk.py" if absolute else "envs_new/tools/Desk.py"
    write(tmp_path / "configs/environment_config.json", {"Desk": {
        "path": str(source), "code_sha256": "curated-after",
    }})
    write(tmp_path / "envs/evolution/Desk.json", {"env_name": "Desk", "revisions": [
        revision(after_sha256="old-after", reason="Old library"),
    ]})
    write(tmp_path / "envs_new/evolution/Desk.json", {"env_name": "Desk", "revisions": [
        revision(after_sha256="curated-after", reason="Curated library",
                 trigger_batch_path="/old/checkout/tasks_new/batch-1"),
    ]})
    folder = tmp_path / "tasks_new/batch-1/logs/EnvEvo"
    write(folder / "result.json", {"edit_id": "edit-1"})
    (folder / "revision.diff").write_text("+curated library", encoding="utf-8")
    client = create_app(root=tmp_path).test_client()
    catalog = client.get("/env-evo/api/catalog").json
    assert catalog["source"]["id"] == "envs_new"
    assert catalog["source"]["history_dir"] == str(tmp_path / "envs_new/evolution")
    assert len(catalog["sources"]) == 1
    desk = catalog["environments"][0]
    assert desk["current_matches_latest"] is True
    assert desk["revisions"][0]["reason"] == "Curated library"
    assert client.get(desk["revisions"][0]["artifact_url"]).json["diff"] == "+curated library"


def test_explicit_history_directory_overrides_registry_source_inference(tmp_path):
    write(tmp_path / "configs/environment_config.json", {"Desk": {"path": "envs_new/tools/Desk.py"}})
    history = tmp_path / "custom-history"
    write(history / "Desk.json", {"env_name": "Desk", "revisions": [revision(reason="Explicit history")]})
    client = create_app(root=tmp_path, evolution_dir=history).test_client()
    catalog = client.get("/env-evo/api/catalog").json
    assert catalog["source"]["id"] == "custom"
    assert catalog["source"]["history_dir"] == str(history)
    assert catalog["environments"][0]["revisions"][0]["reason"] == "Explicit history"


@pytest.mark.parametrize("suffix, source_id", [("_extra", "envs_extra"),
                                               ("_new", "envs_new:environment_config_new")])
def test_registries_sharing_a_library_keep_distinct_selectable_ids(tmp_path, suffix, source_id):
    write(tmp_path / "configs/environment_config.json", {"Canonical": {"path": "envs_new/tools/Canonical.py"}})
    alternate = tmp_path / f"configs/environment_config{suffix}.json"
    write(alternate, {"Alternate": {"path": "envs_new/tools/Alternate.py"}})
    client = create_app(root=tmp_path).test_client()
    catalog = client.get("/env-evo/api/catalog").json
    assert [source["id"] for source in catalog["sources"]] == ["envs_new", source_id]
    assert catalog["source"]["id"] == "envs_new"
    assert [entry["name"] for entry in catalog["environments"]] == ["Canonical"]
    selected = client.get("/env-evo/api/catalog", query_string={"source": source_id}).json
    assert selected["source"]["registry"] == str(alternate)
    assert selected["source"]["history_dir"] == str(tmp_path / "envs_new/evolution")
    assert [entry["name"] for entry in selected["environments"]] == ["Alternate"]
