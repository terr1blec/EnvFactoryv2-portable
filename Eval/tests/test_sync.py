import os
import shutil
import subprocess

import pytest

from lib.paths import P


def test_rsync_filters_keep_only_deployable_files(tmp_path):
    binary = shutil.which("rsync")
    if not binary:
        pytest.skip("rsync unavailable")
    source, sink, commands = (tmp_path / n for n in ("project", "destination", "bin"))
    for p in (source, sink, commands):
        p.mkdir()
    permitted = {"Bench/manifest.json", "Eval/lib/paths.py", "Eval/configs/judge.example.env", ".gitignore"}
    excluded = {".git/config", ".hpc4_legacy_ref/reference", "Bench/bfcl/README", "Eval/runtime/npu/x",
                "Eval/runs/run/out", "Eval/secrets/judge.env", "Eval/lib/__pycache__/cache", "unrelated"}
    for name in permitted | excluded:
        path = source / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("fixture")
    stub = commands / "rsync"
    stub.write_text("""#!/usr/bin/env python3
import os, sys
args = sys.argv[1:]
assert args[-1].startswith('hkust-hpc4:')
os.execv(os.environ['TEST_RSYNC'], ['rsync', *args[:-1], os.environ['TEST_DEST'] + '/'])
""")
    stub.chmod(0o755)
    env = dict(os.environ, BENCH_EVAL_ROOT=str(source), TEST_RSYNC=binary, TEST_DEST=str(sink),
               PATH=str(commands) + os.pathsep + os.environ["PATH"])
    subprocess.run(["bash", P.eval / "scripts/sync_to_hpc4.sh"], env=env, check=True, capture_output=True)
    assert {p.relative_to(sink).as_posix() for p in sink.rglob("*") if p.is_file()} == permitted
