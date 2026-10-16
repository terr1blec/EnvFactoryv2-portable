from src.app import log_viewer


def test_log_viewer_scans_legacy_and_v3_roots(tmp_path, monkeypatch):
    legacy = tmp_path / "log"
    current = tmp_path / "log_v3"
    (legacy / "EnvGen").mkdir(parents=True)
    (current / "QueryGen").mkdir(parents=True)
    legacy_run = legacy / "EnvGen" / "20260901_010101_env.json"
    current_run = current / "QueryGen" / "20260901_020202_query.json"
    legacy_run.write_text("{}", encoding="utf-8")
    current_run.write_text("{}", encoding="utf-8")

    monkeypatch.setattr(log_viewer, "_LOG_ROOTS", (str(legacy), str(current)))
    log_viewer._scan_cache.clear()

    assert log_viewer.get_available_log_directories() == ["EnvGen", "QueryGen"]
    assert log_viewer.scan_log_folders() == [
        str(current_run),
        str(legacy_run),
    ]
