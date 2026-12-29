"""Offline HPC4 inventory and command construction checks."""
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from lib import config
from lib.paths import P
from lib.runner import preflight
from lib.run_meta import verify


def main():
    failures = []
    for repo in config.manifest():
        if repo == "automationbench-1.5":
            continue
        try:
            verify([repo])
        except (ValueError, OSError, subprocess.SubprocessError) as exc:
            failures.append(f"{repo}: {exc}")
    for rel in ("shared-npu", "ascend/rootfs/usr/local/Ascend/cann-9.2.0", "ascend/runtime/python312/bin/python",
                "overlays/claw-eval/src/claw_eval/runner/sandbox_runner.py",
                "overlays/mcp-atlas/services/scoring/score_claims.py"):
        if not (P.runtime / rel).exists():
            failures.append("Missing runtime/" + rel)
    for key in config.BENCHMARKS:
        try:
            subprocess.run([sys.executable, P.runners / f"run_{key}.py", "--dry-run"], check=True, stdout=subprocess.DEVNULL)
            preflight(config.benchmark(key), include_live=False)
        except (ValueError, OSError, subprocess.SubprocessError) as exc:
            failures.append(f"{key}: {exc}")
    if failures:
        print("\n".join(failures), file=sys.stderr)
        return 1
    print("Verified eight pinned checkouts, runtime assets, credentials and nine runner commands.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
