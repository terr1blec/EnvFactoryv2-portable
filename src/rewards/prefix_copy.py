"""Reduce isolation overhead for the optional, repeated prefix evaluations."""
from __future__ import annotations

from dataclasses import replace
from functools import lru_cache
import marshal
from pathlib import Path

from src.rewards.grade_runtime import GradeFCN, _HOST_END


class _World(dict):
    def __deepcopy__(self, memo):
        return marshal.loads(self._image)


class _Tape(list):
    def __deepcopy__(self, memo):
        return marshal.loads(self._image)


def _snapshot(value):
    # Each observe() still gets its own ordinary, mutable Python tree. Images
    # are produced here from the parsed worker inputs, never read from the
    # wire, saved to disk, or reused after this one prefix evaluation.
    if type(value) not in (dict, list):
        return value
    try:
        image = marshal.dumps(value)
    except (ValueError, TypeError, OverflowError):
        return value
    root = _World(value) if type(value) is dict else _Tape(value)
    root._image = image
    return root


@lru_cache(maxsize=1)
def _helper_source():
    # Importing src.gen pulls in generation SDKs not installed in RL workers.
    path = Path(__file__).resolve().parents[1] / "gen/grade_gen/helpers.py"
    try:
        return path.read_text(encoding="utf-8").strip()
    except OSError:
        return ""


def prefix_grader(grade):
    """Only the canonical bound host deep-copies roots before each observation.

    Never patch the source, observer, copy module, or the original terminal
    grader. Unknown, legacy and custom evaluate() implementations stay exact.
    """
    if not isinstance(grade, GradeFCN):
        return grade
    host, marker, _ = grade.source.partition(_HOST_END)
    helper = _helper_source()
    code = getattr(grade.evaluate_fn, "__code__", None)
    if not (marker and helper and code and code.co_firstlineno == host.count("\n") - 1
            and f"\n{helper}\n\nCONSTRAINTS = " in host
            and host.endswith("def evaluate(trajectory, initial_state, final_state):\n"
                              "    return _gg_evaluate(_gg_bindings, observe, trajectory, "
                              "initial_state, final_state, _gg_drift)\n")):
        return grade

    def evaluate(trajectory, initial, final):
        return grade.evaluate_fn(_snapshot(trajectory), _snapshot(initial), _snapshot(final))

    return replace(grade, evaluate_fn=evaluate)
