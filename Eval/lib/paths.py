"""All project paths are independent of the invocation directory."""
import os
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Paths:
    root: Path

    @property
    def bench(self) -> Path:
        return self.root / "Bench"

    @property
    def eval(self) -> Path:
        return self.root / "Eval"

    @property
    def configs(self) -> Path:
        return self.eval / "configs"

    @property
    def runtime(self) -> Path:
        return self.eval / "runtime"

    @property
    def secrets(self) -> Path:
        return self.eval / "secrets"

    @property
    def runs(self) -> Path:
        return self.eval / "runs"

    @property
    def adapters(self) -> Path:
        return self.eval / "adapters"

    @property
    def runners(self) -> Path:
        return self.eval / "runners"

    @property
    def serving(self) -> Path:
        return self.eval / "serving"


P = Paths(Path(os.environ.get("BENCH_EVAL_ROOT", Path(__file__).resolve().parents[2])).resolve())


def beneath(path: Path, parent: Path) -> Path:
    """Require a strict descendant, including after resolving existing symlinks."""
    resolved = path.resolve()
    if parent not in resolved.parents:
        raise ValueError(f"Expected a path under {parent}: {path}")
    return resolved
