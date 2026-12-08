"""The workflow-grade CLI keeps bounded concurrency and observable exit codes."""

from contextlib import nullcontext
import asyncio
import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from src.gen.artifacts import report_root
from src.gen.eco_gen.registry import load_ecosystems, save_ecosystems






@pytest.mark.asyncio
async def test_ecosystem_maintenance_limits_entire_operation_to_three(tmp_path, monkeypatch):
    from scripts.gen import run_ecogen
    from tests.test_ecosystem_workflow import _workflow_library
    from dataclasses import replace

    generator, spec, _ = _workflow_library(tmp_path)
    config = replace(generator.config, concurrency=3)
    save_ecosystems(config.ecosystem_config_path,
        {f"Item{i}": {**spec, "name": f"Item{i}"} for i in range(5)})
    active, peak, started = 0, 0, 0
    release, entered = asyncio.Event(), asyncio.Event()
    async def grade(**kwargs):
        nonlocal active, peak, started
        active += 1
        started += 1
        peak = max(peak, active)
        if started == 3:
            entered.set()
        await release.wait()
        active -= 1
        return {"ecosystem": kwargs["name"], "status": "passed"}
    monkeypatch.setattr(run_ecogen, "EcoGen", lambda _: SimpleNamespace(grade=grade))
    monkeypatch.setattr(run_ecogen, "recorded", lambda *args, **kwargs: nullcontext({}))
    task = asyncio.create_task(run_ecogen.run_maintenance(config))
    try:
        await asyncio.wait_for(entered.wait(), 5)
        assert started == active == 3
    finally:
        release.set()
    await task
    assert peak == 3 and started == 5


@pytest.mark.asyncio
@pytest.mark.parametrize("status,exit_code", [("passed", 0), ("failed", 1), ("incomplete", 2)])
async def test_grade_cli_returns_status_code(tmp_path, monkeypatch, status, exit_code):
    from scripts.gen import run_ecogen
    report = {"ecosystem": "A", "artifact": str(tmp_path / "grade.json"), "status": status}
    grade = AsyncMock(return_value=report)
    record = {}
    monkeypatch.setattr(run_ecogen, "load_settings", lambda _: SimpleNamespace(ecosystem_config_path=None, logging_level="INFO"))
    monkeypatch.setattr(run_ecogen.Gen, "load_section_runner_options", lambda *_: {"count": 1})
    monkeypatch.setattr(run_ecogen, "recorded", lambda *a, **kw: nullcontext(record))
    monkeypatch.setattr(run_ecogen, "load_ecosystems", lambda _: {"A": {"environments": ["M"]}})
    monkeypatch.setattr(run_ecogen, "EcoGen", lambda _: SimpleNamespace(grade=grade, _env_config=lambda: None))
    call = run_ecogen.main(run_ecogen.parser().parse_args(["--ecosystem", "A", "--grade"]))
    if exit_code:
        with pytest.raises(SystemExit) as caught:
            await call
        assert caught.value.code == exit_code
    else:
        await call
    assert grade.await_args.kwargs == {"name": "A"}



@pytest.mark.asyncio
async def test_unknown_name_never_creates_artifacts(tmp_path):
    from tests.test_ecosystem_workflow import _workflow_library

    gen, _, _ = _workflow_library(tmp_path)
    with pytest.raises(ValueError, match="Unknown ecosystem"):
        await gen.grade(name="Missing")
    assert not list(report_root(gen.config).rglob("grade.json"))


@pytest.mark.asyncio
async def test_cancelled_grade_records_incomplete_without_publication(tmp_path, monkeypatch):
    from tests.test_ecosystem_workflow import _workflow_library
    import src.gen.eco_gen.grade as grading

    gen, _, _ = _workflow_library(tmp_path)
    entered = asyncio.Event()
    async def blocked(*_args):
        entered.set()
        await asyncio.Future()
    monkeypatch.setattr(grading, "assess_workflow", blocked)
    task = asyncio.create_task(gen.grade(name="Linked"))
    await asyncio.wait_for(entered.wait(), 5)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    report = json.loads(next(report_root(gen.config).rglob("grade.json")).read_text())
    assert report["status"] == "incomplete" and report["findings"][-1]["code"] == "cancelled"
    assert "workflow_grade" not in load_ecosystems(gen.config.ecosystem_config_path)["Linked"]


@pytest.mark.asyncio
@pytest.mark.parametrize("change", ["source", "registry", "workflow", "document"])
async def test_workflow_grade_never_certifies_a_superseded_snapshot(tmp_path, monkeypatch, change):
    from tests.test_ecosystem_workflow import _workflow_library
    import src.gen.eco_gen.grade as grading

    gen, spec, entries = _workflow_library(tmp_path)
    originals = {name: Path(entry["path"]).read_bytes() for name, entry in entries.items()}
    async def assess(_generator, _name, _workflow, _roles, runtime):
        assert runtime._sources == originals
        if change == "source":
            Path(entries["Producer"]["path"]).write_text("# another publication")
        elif change == "registry":
            entries["Producer"]["run_id"] = "another-publication"
            gen.config.environment_config_path.write_text(json.dumps(entries))
        elif change == "workflow":
            spec["workflow"] += "\nAlso notify the owner."
            save_ecosystems(gen.config.ecosystem_config_path, {"Linked": spec})
        else:
            (gen.config.interface_folder / "Linked.md").write_text("# Revised workflow")
        return {"status": "passed"}
    monkeypatch.setattr(grading, "assess_workflow", assess)
    report = await gen.grade(name="Linked")
    assert report["status"] == "incomplete" and report["findings"][-1]["code"] == "stale_snapshot"
    assert "workflow_grade" not in load_ecosystems(gen.config.ecosystem_config_path)["Linked"]

