"""Source provenance captured by `recorded`, against throwaway git repositories; no model calls."""
import json
import signal
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest

from scripts.gen import run_gen
from src.utils import provenance


def git(repo: Path, *args: str) -> str:
    return subprocess.run(["git", "-c", "user.email=t@example.invalid", "-c", "user.name=t", *args],
                          cwd=repo, check=True, capture_output=True, text=True).stdout.strip()


@pytest.fixture
def repo(tmp_path, monkeypatch):
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", "/dev/null")
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    monkeypatch.delenv(provenance.REQUIRE_CLEAN, raising=False)
    monkeypatch.delenv("TOOLAGENT_ROOT", raising=False)
    monkeypatch.setattr(provenance, "_RECORDS", {})
    monkeypatch.setattr(provenance, "_STARTUP", None)
    monkeypatch.setattr(provenance, "RUN_FOLDER", tmp_path / "runs")
    root = tmp_path / "repo"
    (root / "src").mkdir(parents=True)
    (root / "envs_new" / "tools").mkdir(parents=True)
    (root / ".gitignore").write_text("tasks/\n*.log\n")
    (root / "src" / "gen.py").write_text("A = 1\n")
    (root / "src" / "old.py").write_text("OLD = 1\n")
    (root / "envs_new" / "tools" / "Shop.py").write_text("class Shop: ...\n")
    git(root, "init", "-q")
    git(root, "add", ".")
    git(root, "commit", "-qm", "base")
    monkeypatch.setattr(provenance, "ROOT", root)
    return root


def record_of(path: Path) -> dict:
    return json.loads(path.read_text())


def test_clean_checkout_records_commit_and_clean(repo):
    state = provenance.source_state()
    assert state["commit"] == git(repo, "rev-parse", "HEAD")
    assert (state["worktree_clean"], state["dirty_files"], state["diff_sha256"]) == (True, [], "")
    assert state["source_provenance"]["status"] == "known"
    assert state["source_provenance"]["scheme"] == "git-worktree-v1"
    assert state["source_provenance"]["changes"] == {}


def test_dirty_files_cover_staged_unstaged_untracked_and_deleted_source_only(repo):
    (repo / "src" / "gen.py").write_text("A = 2\n")                          # unstaged
    (repo / "src" / "staged.py").write_text("B = 1\n")
    git(repo, "add", "src/staged.py")                                         # staged addition
    (repo / "src" / "old.py").unlink()                                        # deletion
    (repo / "envs_new" / "tools" / "Shop.py").write_text("class Shop: pass\n")  # tracked env code
    (repo / "envs_new" / "tools" / "New.py").write_text("class New: ...\n")     # untracked env code
    (repo / "src" / "blob.bin").write_bytes(b"\x00\xff\x00")                  # binary
    (repo / "src" / "empty.py").write_text("")                                # empty
    (repo / "src" / 'new\nline "q".py').write_text("C = 1\n")                 # newline and quote in a name
    (repo / "tasks").mkdir()
    (repo / "tasks" / "run.json").write_text("{}")                            # gitignored batch output
    (repo / "data" / "eval").mkdir(parents=True)
    (repo / "data" / "eval" / "rows.json").write_text("[]")                   # data folder, not ignored
    (repo / "outputs").mkdir()
    (repo / "outputs" / "forced.json").write_text("{}")
    git(repo, "add", "-f", "outputs/forced.json")                             # force-added data
    (repo / ".env").write_text("API_KEY=sk-secret\n")                         # secret, not ignored
    (repo / "server.pem").write_text("-----BEGIN-----\n")

    state = provenance.source_state()
    assert state["worktree_clean"] is False
    assert state["source_provenance"]["changes"] == {
        "envs_new/tools/New.py": "?", "envs_new/tools/Shop.py": "M", 'src/new\nline "q".py': "?",
        "src/blob.bin": "?", "src/empty.py": "?", "src/gen.py": "M", "src/old.py": "D", "src/staged.py": "A",
    }
    assert state["dirty_files"] == sorted(state["source_provenance"]["changes"])
    assert len(state["diff_sha256"]) == 64


def test_digest_is_stable_and_tracks_contents_not_only_names(repo):
    (repo / "src" / "gen.py").write_text("A = 2\n")
    (repo / "src" / "new.py").write_text("one\n")
    first = provenance.source_state()
    assert provenance.source_state()["diff_sha256"] == first["diff_sha256"]
    (repo / "src" / "new.py").write_text("two\n")
    second = provenance.source_state()
    assert second["dirty_files"] == first["dirty_files"]
    assert second["diff_sha256"] != first["diff_sha256"]
    (repo / "src" / "new.py").chmod(0o755)
    assert provenance.source_state()["diff_sha256"] != second["diff_sha256"]


def test_staged_only_changes_are_dirty_and_distinguished(repo):
    digests = []
    for patch in ("A = 2\n", "A = 3\n"):
        (repo / "src" / "gen.py").write_text(patch)
        git(repo, "add", "src/gen.py")
        (repo / "src" / "gen.py").write_text("A = 1\n")  # Worktree back at HEAD, index still differs
        assert git(repo, "diff", "HEAD") == ""
        state = provenance.source_state()
        assert (state["worktree_clean"], state["dirty_files"]) == (False, ["src/gen.py"])
        digests.append(state["diff_sha256"])
    assert digests[0] != digests[1]


def test_records_hold_no_diff_body(repo, tmp_path):
    (repo / "src" / "gen.py").write_text("TOKEN = 'body-marker-7f3a'\n")
    (repo / "src" / "fresh.py").write_text("UNTRACKED = 'body-marker-91c2'\n")
    path = tmp_path / "batch" / "run.json"
    with provenance.recorded("scengen", record_path=path):
        pass
    text = path.read_text()
    assert "body-marker" not in text
    saved = json.loads(text)
    assert saved["worktree_clean"] is False and saved["dirty_files"] == ["src/fresh.py", "src/gen.py"]


@pytest.mark.parametrize("setup", ["not_a_repo", "no_commit"])
def test_unknown_git_state_is_recorded_and_never_blocks(tmp_path, monkeypatch, setup):
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", "/dev/null")
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    monkeypatch.setenv("GIT_CEILING_DIRECTORIES", str(tmp_path))
    monkeypatch.setenv(provenance.REQUIRE_CLEAN, "1")
    monkeypatch.setattr(provenance, "_RECORDS", {})
    monkeypatch.setattr(provenance, "_STARTUP", None)
    root = tmp_path / "plain"
    root.mkdir()
    (root / "gen.py").write_text("A = 1\n")
    if setup == "no_commit":
        git(root, "init", "-q")
    monkeypatch.setattr(provenance, "ROOT", root)
    path = tmp_path / "batch" / "run.json"
    ran = []
    with provenance.recorded("envgen", record_path=path):
        ran.append(True)
    saved = record_of(path)
    assert ran == [True] and saved["outcome"] == "completed"
    assert (saved["commit"], saved["worktree_clean"], saved["dirty_files"], saved["diff_sha256"]) == (None, None, None, None)
    assert saved["source_provenance"]["status"] == "unknown" and saved["source_provenance"]["reason"]
    assert provenance.generation_startup("envgen")["worktree_clean"] is None


def test_dirty_tree_is_recorded_by_default(repo, tmp_path):
    (repo / "src" / "gen.py").write_text("A = 2\n")
    path = tmp_path / "batch" / "run.json"
    with provenance.recorded("ecogen", record_path=path) as record:
        record["admitted"] = 1
    saved = record_of(path)
    assert saved["outcome"] == "completed" and saved["worktree_clean"] is False
    assert saved["source_provenance"]["require_clean"] is False


def test_require_clean_rejects_a_dirty_tree_before_the_body(repo, tmp_path, monkeypatch):
    monkeypatch.setenv(provenance.REQUIRE_CLEAN, "1")
    (repo / "src" / "gen.py").write_text("A = 2\n")
    path = tmp_path / "batch" / "run.json"
    ran = []
    with pytest.raises(provenance.DirtyWorktreeError, match="src/gen.py"):
        with provenance.recorded("scengen", record_path=path):
            ran.append(True)
    saved = record_of(path)
    assert ran == []
    assert (saved["outcome"], saved["error_type"], saved["worktree_clean"]) == ("rejected", "DirtyWorktreeError", False)
    assert saved["finished_at"].endswith("Z") and saved["source_provenance"]["require_clean"] is True


def test_require_clean_admits_a_clean_tree(repo, tmp_path, monkeypatch):
    monkeypatch.setenv(provenance.REQUIRE_CLEAN, "1")
    (repo / "tasks").mkdir()
    (repo / "tasks" / "out.json").write_text("{}")  # Output data does not make the source dirty
    path = tmp_path / "batch" / "run.json"
    with provenance.recorded("scengen", record_path=path):
        pass
    assert record_of(path)["outcome"] == "completed"


def test_each_invocation_captures_its_own_start_state(repo, tmp_path):
    provenance.run_record()  # A cached process record cannot stand in for a later invocation
    first, second = tmp_path / "a" / "run.json", tmp_path / "b" / "run.json"
    with provenance.recorded("scengen", record_path=first):
        (repo / "src" / "gen.py").write_text("A = 2\n")  # Changed mid-run: the start state stays
    assert record_of(first)["worktree_clean"] is True and record_of(first)["outcome"] == "completed"
    with provenance.recorded("scengen", record_path=second):
        pass
    assert record_of(second)["worktree_clean"] is False and record_of(second)["dirty_files"] == ["src/gen.py"]


def test_resume_keeps_the_earlier_invocation_source_state(repo, tmp_path, monkeypatch):
    path = tmp_path / "batch" / "run.json"
    with provenance.recorded("scengen", record_path=path):
        pass
    (repo / "src" / "gen.py").write_text("A = 2\n")
    monkeypatch.setattr(provenance, "_RECORDS", {})
    with provenance.recorded("querygen", record_path=path):
        pass
    saved = record_of(path)
    [earlier] = saved["attempts"]
    assert (earlier["worktree_clean"], earlier["diff_sha256"]) == (True, "")
    assert saved["worktree_clean"] is False and saved["source_provenance"]["changes"] == {"src/gen.py": "M"}


async def run_gen_main(args):
    previous = signal.getsignal(signal.SIGTERM)
    try:
        await run_gen.main(args)
    finally:
        signal.signal(signal.SIGTERM, previous)


async def test_dirty_run_gen_rejects_at_entry_before_any_batch(repo, tmp_path, monkeypatch):
    monkeypatch.setenv(provenance.REQUIRE_CLEAN, "1")
    (repo / "src" / "gen.py").write_text("A = 2\n")
    started = []
    monkeypatch.setattr(run_gen, "run_scengen", lambda args: started.append(args))
    save_folder = tmp_path / "tasks"
    with pytest.raises(provenance.DirtyWorktreeError):
        await run_gen_main(SimpleNamespace(resume=None, save_folder=save_folder))
    assert started == [] and not save_folder.exists()
    [rejection] = (tmp_path / "runs").glob("*.scengen.json")
    saved = record_of(rejection)
    assert (saved["outcome"], saved["error_type"], saved["dirty_files"]) == ("rejected", "DirtyWorktreeError", ["src/gen.py"])


async def test_publications_after_a_clean_start_do_not_reject_later_batches(repo, tmp_path, monkeypatch):
    monkeypatch.setenv(provenance.REQUIRE_CLEAN, "1")
    batches = [tmp_path / "tasks" / name / "run.json" for name in ("b0", "b1")]

    async def run_scengen(args):
        with provenance.recorded("scengen", record_path=batches[0]):
            # This process publishes environment source between batches
            (repo / "envs_new" / "tools" / "Shop.py").write_text("class Shop: pass\n")
            (repo / "envs_new" / "tools" / "New.py").write_text("class New: ...\n")
        with provenance.recorded("scengen", record_path=batches[1]):
            pass

    monkeypatch.setattr(run_gen, "run_scengen", run_scengen)
    await run_gen_main(SimpleNamespace(resume=None, save_folder=tmp_path / "tasks"))
    first, second = map(record_of, batches)
    assert first["outcome"] == second["outcome"] == "completed"
    assert first["worktree_clean"] is True and first["diff_sha256"] == ""
    assert second["worktree_clean"] is False
    assert second["source_provenance"]["changes"] == {"envs_new/tools/New.py": "?", "envs_new/tools/Shop.py": "M"}
    startup = {"commit": git(repo, "rev-parse", "HEAD"), "worktree_clean": True, "diff_sha256": ""}
    assert first["source_provenance"]["startup"] == second["source_provenance"]["startup"] == startup
    assert not list((tmp_path / "runs").glob("*.json"))  # A passing entry check writes no record of its own
