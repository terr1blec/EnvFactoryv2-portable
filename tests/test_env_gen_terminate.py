"""EnvGen.terminate publishes a run's artifact bundle only when it may replace what the name already holds."""

import json
from dataclasses import replace
from types import SimpleNamespace

import pytest

from src.gen.env_gen import EnvGen, EnvGenConfig, EnvGenContext


def _generator(tmp_path):
    generator = object.__new__(EnvGen)
    generator.config = EnvGenConfig(
        log_folder=tmp_path / "logs",
        temp_folder=tmp_path / "temp",
        research_folder=tmp_path / "research",
        sketch_folder=tmp_path / "sketches",
        tool_folder=tmp_path / "tools",
        judge_folder=tmp_path / "judges",
        rejected_folder=tmp_path / "rejected",
        environment_config_path=tmp_path / "envs.json",
    )
    for folder in ("temp_folder", "research_folder", "sketch_folder", "tool_folder", "judge_folder"):
        getattr(generator.config, folder).mkdir(parents=True, exist_ok=True)
    generator.logger = SimpleNamespace(logger=SimpleNamespace(info=lambda *_a, **_k: None, warning=lambda *_a, **_k: None), logs={})
    generator.tool_manager = SimpleNamespace(unregister_server=lambda _name: None)
    generator.context_manager = SimpleNamespace(close_session=lambda *_a, **_k: None)

    async def dump_log(*_args):
        return ""

    generator.dump_log = dump_log
    return generator


def _context(generator, tag):
    return EnvGenContext(
        config=generator.config, id=f"run-{tag}", env_name="Portal",
        research_report=f"report {tag}", sketch={"name": tag}, code=f"# code {tag}",
        default_state={"rows": tag},
    )


@pytest.mark.asyncio
async def test_a_rejected_rerun_keeps_every_artifact_of_the_accepted_run(tmp_path):
    generator = _generator(tmp_path)
    cfg = generator.config
    await generator.terminate(_context(generator, "accepted"), success=True)
    await generator.terminate(_context(generator, "rejected"), success=False)

    assert (cfg.tool_folder / "Portal.py").read_text() == "# code accepted"
    assert (cfg.sketch_folder / "Portal.json").read_text().count("accepted") == 1
    assert (cfg.research_folder / "Portal.md").read_text() == "report accepted"
    judge = json.loads((cfg.judge_folder / "Portal.json").read_text())
    assert judge["registered"] is True and judge["scenarios"][0]["schema"] == {"rows": "accepted"}
    assert "Portal" in json.loads(cfg.environment_config_path.read_text())


@pytest.mark.asyncio
async def test_a_rejected_first_run_leaves_its_evidence_outside_the_published_folders(tmp_path):
    generator = _generator(tmp_path)
    cfg = generator.config
    await generator.terminate(_context(generator, "rejected"), success=False)

    assert not list(cfg.tool_folder.iterdir()) and not list(cfg.judge_folder.iterdir())
    assert not list(cfg.research_folder.iterdir()) and not list(cfg.sketch_folder.iterdir())
    names = sorted(path.name.removeprefix("Portal.run1.run-reje.") for path in cfg.rejected_folder.iterdir())
    assert names == ["json", "judge.json", "md", "py"]
    assert not cfg.environment_config_path.exists() or "Portal" not in json.loads(cfg.environment_config_path.read_text() or "{}")


@pytest.mark.asyncio
async def test_a_requested_build_cannot_overwrite_an_existing_admission(tmp_path):
    generator = _generator(tmp_path)
    await generator.terminate(_context(generator, "first"), success=True)
    generator.config = replace(generator.config, expected_name="Portal")
    before = generator.config.environment_config_path.read_bytes()
    with pytest.raises(ValueError, match="already registered"):
        await generator.terminate(_context(generator, "second"), success=True)
    assert (generator.config.tool_folder / "Portal.py").read_text() == "# code first"
    assert generator.config.environment_config_path.read_bytes() == before


@pytest.fixture(autouse=True)
def _fixed_run_id(monkeypatch):
    monkeypatch.setattr("src.gen.env_gen.run_id", lambda: "run1")


@pytest.mark.asyncio
async def test_a_failed_commit_still_dumps_the_log_and_keeps_the_scratch_code(tmp_path, monkeypatch):
    generator = _generator(tmp_path)
    dumped = []

    async def dump_log(*args):
        dumped.append(args)
        return ""

    generator.dump_log = dump_log
    context = _context(generator, "a")
    context.code_path.write_text(context.code)
    monkeypatch.setattr("src.gen.env_gen.commit", lambda *_a, **_k: (_ for _ in ()).throw(OSError("disk full")))
    with pytest.raises(OSError):
        await generator.terminate(context, success=True)
    assert dumped and context.code_path.exists()


def test_library_folders_must_share_the_library_root(tmp_path):
    with pytest.raises(ValueError, match="inside the shared environment library"):
        EnvGenConfig(log_folder=tmp_path / "logs", temp_folder=tmp_path / "temp", tool_folder=tmp_path / "envs" / "tools",
                     sketch_folder=tmp_path / "elsewhere" / "sketches", research_folder=tmp_path / "envs" / "research",
                     judge_folder=tmp_path / "envs" / "judges", environment_config_path=tmp_path / "envs.json")
