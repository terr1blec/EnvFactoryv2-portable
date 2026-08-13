from dataclasses import dataclass, field
from typing import Callable, Dict, List

from src.utils.code import get_namespace


@dataclass
class GradeReport:
    constraints: List[dict] = field(default_factory=list)
    subgoals: List[dict] = field(default_factory=list)
    reward: float = 0.0
    success: bool = False
    error: str = ""

    @property
    def failed_constraint_ids(self) -> List[str]:
        return [item["id"] for item in self.constraints if not item["passed"]]

    @property
    def failed_subgoal_ids(self) -> List[str]:
        return [item["id"] for item in self.subgoals if not item["passed"]]

    def to_dict(self) -> dict:
        return {
            "constraints": self.constraints,
            "subgoals": self.subgoals,
            "reward": self.reward,
            "success": self.success,
            "error": self.error,
        }


def _validate_definitions(value: object, label: str, *, required: bool, subgoal: bool = False) -> List[dict]:
    if not isinstance(value, list):
        raise ValueError(f"{label} must be a list")
    if required and not value:
        raise ValueError(f"{label} must define at least one item")

    allowed = {"id", "description"} | ({"tier", "requires"} if subgoal else set())
    definitions = []
    for index, item in enumerate(value):
        if not isinstance(item, dict):
            raise ValueError(f"{label}[{index}] must be a dictionary")
        unsupported = set(item) - allowed
        if unsupported:
            raise ValueError(
                f"{label}[{index}] contains unsupported fields: {sorted(unsupported)}"
            )
        item_id = item.get("id")
        description = item.get("description")
        if not isinstance(item_id, str) or not item_id.strip():
            raise ValueError(f"{label}[{index}].id must be a non-empty string")
        if not isinstance(description, str) or not description.strip():
            raise ValueError(f"{label}[{index}].description must be a non-empty string")
        definition = {"id": item_id, "description": description}
        if subgoal:
            # Optional reward-shaping metadata; absent -> legacy equal-weight independent subgoals.
            tier = item.get("tier", "core")
            if tier not in ("core", "secondary"):
                raise ValueError(f"{label}[{index}].tier must be 'core' or 'secondary'")
            requires = item.get("requires", [])
            if not isinstance(requires, list) or not all(
                isinstance(r, str) and r.strip() for r in requires
            ):
                raise ValueError(
                    f"{label}[{index}].requires must be a list of subgoal id strings"
                )
            definition["tier"] = tier
            definition["requires"] = list(requires)
        definitions.append(definition)

    ids = [item["id"] for item in definitions]
    if len(ids) != len(set(ids)):
        raise ValueError(f"{label} ids must be unique")
    return definitions


def _effective_passed(raw_pass: Dict[str, bool], requires: Dict[str, List[str]]) -> Dict[str, bool]:
    """Dependency-gate subgoals: one counts only if it and all its (transitive) prerequisites passed; cycles resolve to False."""
    memo: Dict[str, bool] = {}

    def eff(sid: str, stack: frozenset) -> bool:
        if sid in memo:
            return memo[sid]
        if sid in stack:  # dependency cycle -> unsatisfiable
            return False
        if not raw_pass.get(sid, False):
            memo[sid] = False
            return False
        ok = all(eff(dep, stack | {sid}) for dep in requires.get(sid, []))
        memo[sid] = ok
        return ok

    return {sid: eff(sid, frozenset()) for sid in raw_pass}


def _normalize_results(value: object, definitions: List[dict], label: str) -> List[dict]:
    if not isinstance(value, list):
        raise ValueError(f"evaluate result {label} must be a list")

    by_id: Dict[str, dict] = {}
    for index, item in enumerate(value):
        if not isinstance(item, dict):
            raise ValueError(f"evaluate result {label}[{index}] must be a dictionary")
        unsupported = set(item) - {"id", "passed", "evidence"}
        if unsupported:
            raise ValueError(
                f"evaluate result {label}[{index}] contains unsupported fields: "
                f"{sorted(unsupported)}"
            )
        item_id = item.get("id")
        if not isinstance(item_id, str) or not item_id:
            raise ValueError(f"evaluate result {label}[{index}].id must be a string")
        if item_id in by_id:
            raise ValueError(f"evaluate result {label} ids must be unique")
        if not isinstance(item.get("passed"), bool):
            raise ValueError(f"evaluate result {label}[{index}].passed must be boolean")
        if not isinstance(item.get("evidence"), dict):
            raise ValueError(f"evaluate result {label}[{index}].evidence must be a dictionary")
        by_id[item_id] = item

    expected_ids = [item["id"] for item in definitions]
    if set(by_id) != set(expected_ids) or len(by_id) != len(expected_ids):
        raise ValueError(
            f"evaluate result {label} ids must exactly match {label}: "
            f"expected {expected_ids}, got {list(by_id)}"
        )

    results = []
    for definition in definitions:
        item = {
            "id": definition["id"],
            "description": definition["description"],
            "passed": by_id[definition["id"]]["passed"],
            "evidence": by_id[definition["id"]]["evidence"],
        }
        # Preserve reward-shaping metadata so evaluate() can gate on it.
        if "tier" in definition:
            item["tier"] = definition["tier"]
        if "requires" in definition:
            item["requires"] = definition["requires"]
        results.append(item)
    return results


def canonical_trajectory(trajectory: list) -> list:
    """Reduce a trajectory to its tool calls and results — the only turns generation-time
    capture and training-time reconstruction from rollout text produce identically, and
    the only ones a grade function may legitimately read (free-form text is ungradable)."""
    canonical = []
    for msg in trajectory or []:
        if not isinstance(msg, dict):
            continue
        tools = [t for t in (msg.get("tools") or []) if isinstance(t, dict)]
        if not tools:
            continue
        if msg.get("role") == "assistant":
            canonical.append({
                "role": "assistant",
                "tools": [{"name": t.get("name", ""), "arguments": t.get("arguments", "")} for t in tools],
            })
        elif msg.get("role") == "tool":
            canonical.append({
                "role": "tool",
                "tools": [{"name": t.get("name", ""), "result": t.get("result", "")} for t in tools],
            })
    return canonical


@dataclass
class GradeFCN:
    constraints: List[dict]
    subgoals: List[dict]
    evaluate_fn: Callable

    def evaluate(self, trajectory: list[dict], state: dict) -> GradeReport:
        try:
            raw = self.evaluate_fn(canonical_trajectory(trajectory), state)
            if not isinstance(raw, dict):
                raise ValueError("evaluate must return a dictionary")
            constraints = _normalize_results(
                raw.get("constraints"), self.constraints, "CONSTRAINTS"
            )
            subgoals = _normalize_results(
                raw.get("subgoals"), self.subgoals, "SUBGOALS"
            )
            constraints_ok = all(item["passed"] for item in constraints)

            # Dependency-gate then tier-weight; `counted` is the effective pass used for reward, `passed` stays the raw result.
            raw_pass = {s["id"]: bool(s["passed"]) for s in subgoals}
            requires = {s["id"]: s.get("requires", []) for s in subgoals}
            effective = _effective_passed(raw_pass, requires)
            for s in subgoals:
                s["counted"] = effective[s["id"]]

            core = [s for s in subgoals if s.get("tier", "core") == "core"]
            secondary = [s for s in subgoals if s.get("tier", "core") == "secondary"]
            core_pass = sum(effective[s["id"]] for s in core)
            sec_pass = sum(effective[s["id"]] for s in secondary)

            if not constraints_ok:
                reward = 0.0
            elif core and secondary:
                # Gate the bulk of the reward on core outcomes; secondary can only top it up.
                reward = 0.8 * (core_pass / len(core)) + 0.2 * (sec_pass / len(secondary))
            elif core:  # all-core: identical to legacy equal-weight fraction
                reward = core_pass / len(core)
            else:  # only secondary declared (unusual) — weight equally
                reward = sec_pass / len(secondary) if secondary else 0.0

            success = constraints_ok and core_pass == len(core) and sec_pass == len(secondary)
            return GradeReport(
                constraints=constraints,
                subgoals=subgoals,
                reward=reward,
                success=success,
            )
        except Exception as exc:
            return GradeReport(error=f"{type(exc).__name__}: {exc}")

    def grade(self, trajectory: list[dict], state: dict) -> float:
        """Return the scalar RL reward while preserving the legacy API."""
        return self.evaluate(trajectory, state).reward


def compile_grade_fcn(code: str) -> GradeFCN:
    """Compile and validate a structured generated grade function."""
    namespace = get_namespace(code)
    constraints = _validate_definitions(
        namespace.get("CONSTRAINTS"), "CONSTRAINTS", required=False
    )
    subgoals = _validate_definitions(
        namespace.get("SUBGOALS"), "SUBGOALS", required=True, subgoal=True
    )
    all_ids = [item["id"] for item in constraints + subgoals]
    if len(all_ids) != len(set(all_ids)):
        raise ValueError("CONSTRAINTS and SUBGOALS ids must be globally unique")

    # `requires` must reference declared subgoals (never a constraint or itself).
    subgoal_ids = {item["id"] for item in subgoals}
    for item in subgoals:
        for dep in item.get("requires", []):
            if dep == item["id"]:
                raise ValueError(f"SUBGOALS '{item['id']}' cannot require itself")
            if dep not in subgoal_ids:
                raise ValueError(
                    f"SUBGOALS '{item['id']}' requires unknown subgoal id '{dep}'"
                )

    evaluate_fn = namespace.get("evaluate")
    if not callable(evaluate_fn):
        raise ValueError("You must define evaluate(trajectory, state)")
    return GradeFCN(
        constraints=constraints,
        subgoals=subgoals,
        evaluate_fn=evaluate_fn,
    )
