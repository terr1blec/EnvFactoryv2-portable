"""Named, reusable ecosystems; the environment registry owns implementation paths."""

import fcntl
import json
import os
import re
import tempfile
from collections import Counter
from contextlib import contextmanager
from copy import deepcopy
from pathlib import Path

from src.gen.task_contract import CHECK_SEMANTIC_DIMENSIONS, REQUEST_STYLES, TASK_FAMILIES
from src.tools.tool_manager import BUILTIN_ENVS, ENVIRONMENT_NAME
from src.utils.hashing import sha256_json
from src.utils.parser import parse_iso_time


def ecosystem_fingerprint(spec: dict) -> str:
    """Hash the ecosystem design content without grade/validation receipts."""
    return sha256_json(
        {k: v for k, v in spec.items() if k not in ("workflow_grade", "handoff_validation")},
        strict=True,
    )


@contextmanager
def ecosystem_lock(path):
    """Serialize ecosystem writers on the registry directory, independent of environment libraries."""
    folder = Path(path).resolve().parent
    folder.mkdir(parents=True, exist_ok=True)
    descriptor = os.open(folder, os.O_RDONLY)
    try:
        fcntl.flock(descriptor, fcntl.LOCK_EX)
        yield
    finally:
        os.close(descriptor)


def _validate_receipt(receipt, environments, key: str):
    if (not isinstance(receipt, dict)
            or not {"passed", "contract_hash", "source_hashes"} <= set(receipt)
            or set(receipt) - {"passed", "contract_hash", "source_hashes", "artifact"}
            or type(receipt["passed"]) is not bool
            or not isinstance(receipt["contract_hash"], str)
            or not re.fullmatch(r"[0-9a-f]{64}", receipt["contract_hash"])
            or ("artifact" in receipt and (not isinstance(receipt["artifact"], str)
                or not receipt["artifact"].strip()))
            or not isinstance(receipt["source_hashes"], dict)
            or any(name not in environments or not isinstance(value, str) or not re.fullmatch(r"[0-9a-f]{64}", value)
                   for name, value in receipt["source_hashes"].items())):
        raise ValueError(f"{key} must contain passed, contract_hash and member source_hashes")


def validate_ecosystem(raw: dict) -> dict:
    """Validate an ecosystem spec; retain read-only fields for already-published legacy ecosystems."""
    if not isinstance(raw, dict):
        raise ValueError("ecosystem must be a JSON object")
    name = raw.get("name")
    if not isinstance(name, str) or not re.fullmatch(r"[A-Za-z][A-Za-z0-9_-]*", name):
        raise ValueError("ecosystem name must start with a letter and contain only letters, digits, _ or -")
    description = raw.get("description")
    if not isinstance(description, str) or not description.strip():
        raise ValueError("ecosystem description must be non-empty prose")
    keywords = raw.get("keywords")
    if (not isinstance(keywords, list) or not keywords
            or any(not isinstance(k, str) or not k.strip() for k in keywords)):
        raise ValueError("ecosystem keywords must be a non-empty array of phrases")
    environments = raw.get("environments")
    if (not isinstance(environments, dict) or not environments
            or any(not isinstance(k, str) or not ENVIRONMENT_NAME.fullmatch(k)
                   or not isinstance(v, str) or not v.strip() for k, v in environments.items())):
        raise ValueError(
            "ecosystem environments must map alphanumeric environment names "
            "starting with a letter to responsibility descriptions"
        )
    lowered = [member.lower() for member in environments]
    if len(lowered) != len(set(lowered)):
        raise ValueError("ecosystem environment names must be unique ignoring case")
    if set(lowered) & {reserved.lower() for reserved in BUILTIN_ENVS}:
        raise ValueError("ecosystem members cannot use names reserved for host-provided environments")
    research_guidance = raw.get("research_guidance", {})
    if (not isinstance(research_guidance, dict)
            or any(not isinstance(member, str) or member not in environments
                   or not isinstance(text, str) or not text.strip()
                   for member, text in research_guidance.items())):
        raise ValueError("research_guidance must map ecosystem member names to non-empty research instructions")
    facts = raw.get("facts")
    if facts is not None and (not isinstance(facts, str) or not facts.strip()):
        raise ValueError("ecosystem facts must be non-empty prose when present")
    initial_time = None
    if "initial_time" in raw:
        value = raw["initial_time"]
        initial_time = parse_iso_time(value, require_timezone=True) if isinstance(value, str) else None
        if initial_time is None:
            raise ValueError("ecosystem initial_time must be a timezone-aware ISO 8601 timestamp")
    workflow = raw.get("workflow")
    if "workflow" in raw:
        if not isinstance(workflow, str) or not workflow.strip():
            raise ValueError("workflow must contain the Design agent's Markdown guide")
        if name.casefold() == "interface":
            raise ValueError("Choose an ecosystem name other than Interface, the shared template filename")
        if raw.get("handoffs") or raw.get("acceptance_cases") or "handoff_validation" in raw:
            raise ValueError("A workflow design uses Markdown guidance; legacy handoff fields are not allowed")
        workflow = workflow.strip()
    elif "workflow_grade" in raw:
        raise ValueError("workflow_grade requires a workflow guide")

    # Read-only compatibility for already-published legacy registries (e.g., envs_new).
    handoffs = raw.get("handoffs")
    if handoffs is not None and not isinstance(handoffs, list):
        raise ValueError("ecosystem handoffs must be an array")
    receipt_key = "workflow_grade" if workflow else "handoff_validation"
    receipt = raw.get(receipt_key)
    if receipt is not None:
        _validate_receipt(receipt, environments, receipt_key)

    return {
        "name": name, "description": description.strip(),
        "keywords": list(dict.fromkeys(k.strip() for k in keywords)),
        **({"facts": facts.strip()} if facts else {}),
        **({"initial_time": initial_time} if initial_time is not None else {}),
        **({"workflow": workflow} if workflow else {}),
        **({"handoffs": deepcopy(handoffs)} if handoffs else {}),
        **({receipt_key: deepcopy(receipt)} if receipt is not None else {}),
        **({"research_guidance": {member: text.strip() for member, text in research_guidance.items()}}
           if research_guidance else {}),
        "environments": {k: v.strip() for k, v in environments.items()},
    }


def _unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"Duplicate ecosystem registry key: {key!r}")
        result[key] = value
    return result


def load_ecosystems(path: str | Path) -> dict:
    """Missing registry means first use; malformed registries fail without being overwritten."""
    path = Path(path)
    if not path.exists():
        return {}
    raw = json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=_unique_object)
    if not isinstance(raw, dict):
        raise ValueError("ecosystem registry must be a JSON object keyed by unique name")
    result = {}
    for name, value in raw.items():
        if not isinstance(value, dict):
            raise ValueError(f"ecosystem {name!r} must be an object")
        if "name" in value and value["name"] != name:
            raise ValueError(f"ecosystem name does not match registry key {name!r}")
        result[name] = validate_ecosystem({**value, "name": name})
    return result


def ecosystem_payload(registry: dict) -> dict:
    """Normalize the registry once for ordinary writes and library transactions."""
    normalized = {}
    for name, value in registry.items():
        if value.get("name", name) != name:
            raise ValueError(f"ecosystem name does not match registry key {name!r}")
        normalized[name] = validate_ecosystem({**value, "name": name})
    return {name: {k: v for k, v in entry.items() if k != "name"}
            for name, entry in normalized.items()}


def save_ecosystems(path: str | Path, registry: dict) -> None:
    """Publish validated ecosystem definitions with one registry write."""
    write_ecosystem_json(path, ecosystem_payload(registry))


def write_ecosystem_json(path: str | Path, payload: dict) -> None:
    """Replace complete JSON atomically; registry writers also hold ecosystem_lock."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent,
                                         prefix=f".{path.name}.", delete=False) as output:
            temporary = Path(output.name)
            json.dump(payload, output, ensure_ascii=False, indent=2, allow_nan=False)
            output.write("\n")
        os.replace(temporary, path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def usable_ecosystems(registry: dict, admitted: list[str], max_envs: int, source_hashes=None) -> dict:
    """Return ecosystems whose members are admitted and whose current sources match their receipt."""
    available = set(admitted)

    def hashes_match(spec, receipt):
        return (source_hashes is not None
                and set(receipt.get("source_hashes", {})) == set(spec["environments"])
                and all(receipt.get("source_hashes", {}).get(name) == source_hashes.get(name)
                        and source_hashes.get(name) for name in spec["environments"]))

    def verified(spec):
        if spec.get("workflow"):
            receipt = spec.get("workflow_grade") or {}
            return (receipt.get("passed") is True
                    and receipt.get("contract_hash") == ecosystem_fingerprint(spec)
                    and hashes_match(spec, receipt))
        if spec.get("handoffs"):
            # Read-only pass-through for already-published legacy ecosystems (e.g., envs_new).
            receipt = spec.get("handoff_validation") or {}
            return receipt.get("passed") is True and hashes_match(spec, receipt)
        return True

    return {name: spec for name, spec in registry.items()
            if len(spec["environments"]) <= max_envs
            and set(spec["environments"]) <= available and verified(spec)}


def covered_environments(registry: dict) -> set[str]:
    return {env for spec in registry.values() for env in spec["environments"]}


def read_target_counts(task_root: str | Path) -> dict[str, int]:
    """Count scheduling attempts across batch folders, not the union of unexecuted future phases."""
    counts = {}
    for path in Path(task_root).glob("*/run.json"):
        try:
            batch = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        for chain in batch.get("chains", []) if isinstance(batch, dict) else []:
            target = chain.get("target_env")
            if isinstance(target, str) and target:
                counts[target] = counts.get(target, 0) + 1
    return counts


def _quality_cell(value) -> tuple[str, str] | None:
    if not isinstance(value, dict):
        return None
    family, presentation = value.get("family"), value.get("presentation")
    if isinstance(family, str) and isinstance(presentation, str) and family in TASK_FAMILIES and presentation in REQUEST_STYLES:
        return family, presentation
    return None


def _quality_summary(folder: Path) -> dict:
    """Read one compact summary, never large task or construction artifacts."""
    try:
        record = json.loads((folder / "run.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    quality = record.get("quality") if isinstance(record, dict) else None
    return quality if isinstance(quality, dict) else {}


def _reviewed_quality(summary: dict) -> list[dict]:
    actual = summary.get("actual")
    if not isinstance(actual, list):
        return []
    return [item for item in actual if _quality_cell(item) is not None
            and type(item.get("count")) is int and item["count"] > 0]


def _qualified_count(item: dict) -> int | None:
    value = item.get("qualified")
    return value if type(value) is int and 0 <= value <= item["count"] else None


def _recent_quality_folders(task_root: str | Path, exclude: Path | None) -> list[Path]:
    """Bound summary parsing to the newest 32 runs; directory/stat scans remain cheap."""
    paths = []
    for path in Path(task_root).glob("*/run.json"):
        if path.parent == exclude:
            continue
        try:
            paths.append((path.stat().st_mtime, str(path), path.parent))
        except OSError:
            continue
    return [folder for _, _, folder in sorted(paths, reverse=True)[:32]]


def _check_semantics_coverage(summary: dict) -> tuple[Counter, Counter]:
    """Selected-task dimension coverage reported by Review, never an independent proof.

    Missing/legacy metadata is unknown. A target, a family or check count cannot
    supply observed dimensions, and a partial report does not prove omitted ones absent.
    """
    value = summary.get("check_semantics")
    if not isinstance(value, dict) or value.get("source") != "review_reported":
        return Counter(), Counter(missing_summaries=1)
    names = ("assessed_tasks", "unassessed_tasks", "partial_tasks")
    counts = {name: value.get(name, 0 if name == "partial_tasks" else None) for name in names}
    if any(type(number) is not int or number < 0 for number in counts.values()):
        return Counter(), Counter(missing_summaries=1)
    total = counts["assessed_tasks"] + counts["unassessed_tasks"]
    if counts["partial_tasks"] > counts["unassessed_tasks"]:
        return Counter(), Counter(missing_summaries=1)
    dimensions = value.get("dimensions")
    if not isinstance(dimensions, dict):
        return Counter(), Counter(missing_summaries=1)
    observed = Counter({name: count for name, count in dimensions.items()
                        if name in CHECK_SEMANTIC_DIMENSIONS and type(count) is int and 0 < count <= total})
    return observed, Counter(counts)


def read_quality_coverage(task_root: str | Path, exclude: Path | None = None) -> dict[str, Counter]:
    """Keep requested hints, realized Review cells, grader-qualified cells and reservations distinct.

    Actual/qualified cells come only from the newest 32 compact run summaries. Missing legacy
    qualification remains unknown, never inferred from labels or targets. Qualification is not
    independent semantic certification. Terminal hints do not reserve a cell; known actuals
    replace their lifecycle's pending reservation.
    """
    counts = {name: Counter() for name in ("planned", "actual", "qualified", "pending",
                                           "check_semantics", "check_semantics_assessment")}
    summaries = {folder: _quality_summary(folder) for folder in _recent_quality_folders(task_root, exclude)}
    reviewed = {folder: _reviewed_quality(summary) for folder, summary in summaries.items()}
    for summary in summaries.values():
        dimensions, assessment = _check_semantics_coverage(summary)
        counts["check_semantics"].update(dimensions)
        counts["check_semantics_assessment"].update(assessment)
    for actual in reviewed.values():
        for item in actual:
            cell = _quality_cell(item)
            counts["actual"][cell] += item["count"]
            if qualified := _qualified_count(item):
                counts["qualified"][cell] += qualified
    for path in sorted(Path(task_root).glob("*/plan.json")):
        if path.parent == exclude:
            continue
        try:
            plan = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if not isinstance(plan, dict):
            continue
        target = _quality_cell(plan.get("quality_target"))
        if target is not None:
            counts["planned"][target] += 1
        if target is None or reviewed.get(path.parent):
            continue
        try:
            status = json.loads((path.parent / "status.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            status = {}
        outcome = status.get("outcome") if isinstance(status, dict) else None
        if outcome in (None, "running"):
            counts["pending"][target] += 1
    return counts


def read_prior_storylines(task_root: str | Path, target: str, exclude: Path, limit: int = 8,
                         *, include_recent: bool = False, related_envs: list[str] | None = None) -> list[str]:
    """Bound planned situations and actual examples; prefer shared capabilities over unrelated recency."""
    if limit <= 0:
        return []
    related = set(related_envs or ())
    paths = []
    for path in Path(task_root).glob("*/plan.json"):
        if path.parent == exclude:
            continue
        try:
            paths.append((path.stat().st_mtime, str(path), path))
        except OSError:
            continue
    plans = []
    for modified, name, path in sorted(paths, reverse=True)[:32]:
        try:
            plan = json.loads(path.read_text(encoding="utf-8"))
            phases = plan["phases"]
            if not isinstance(phases, list) or not phases or not all(isinstance(phase, dict) for phase in phases):
                continue
            opening = phases[0]
            if not isinstance(opening.get("envs"), list) or not all(isinstance(env, str) for env in opening["envs"]):
                continue
            on_target = target in opening["envs"]
            if on_target or include_recent:
                plans.append((modified, name, on_target, plan))
        except (OSError, ValueError, KeyError, IndexError, TypeError):
            continue
    if include_recent:
        selected = ([item for item in plans if item[2]][:(limit + 1) // 2]
                    + sorted((item for item in plans if not item[2]), key=lambda item: (
                        bool(related.intersection(item[3]["phases"][0]["envs"])), item[0], item[1],
                    ), reverse=True)[:limit // 2])
        for item in plans:
            if len(selected) >= limit:
                break
            if item not in selected:
                selected.append(item)
        selected.sort(key=lambda item: item[:2], reverse=True)
    else:
        selected = plans[:limit]
    lines = []
    for _, path, _, plan in selected:
        def brief(value, width):
            return " ".join(str(value).split())[:width]

        phases = plan["phases"]
        parts = [brief(plan.get("persona", ""), 160), brief(phases[0].get("event", ""), 240)]
        for phase in phases[:3]:
            if phase.get("situation"):
                parts.append("Planned situation: " + brief(phase["situation"], 300))
        if include_recent:
            parts.append("Environments: " + ", ".join(phases[0]["envs"]))
        target_cell = _quality_cell(plan.get("quality_target"))
        if target_cell is not None:
            parts.append(f"Requested only: {target_cell[0]}/{target_cell[1]}")
        summary = _quality_summary(Path(path).parent)
        for item in _reviewed_quality(summary)[:3]:
            qualified = _qualified_count(item)
            qualification = f"{qualified} grader-qualified" if qualified is not None else "qualification unknown"
            parts.append(f"Review actual: {item['family']}/{item['presentation']} "
                         f"({item['count']} phases; {qualification})")
        examples = summary.get("examples")
        if isinstance(examples, list):
            examples = [item for item in examples[:8] if _quality_cell(item) is not None
                        and isinstance(item.get("goal"), str) and item["goal"].strip()]
            for example in examples[-1:]:
                qualified = example.get("qualified")
                qualification = "qualification unknown"
                if type(qualified) is bool:
                    qualification = "grader-qualified" if qualified else "not grader-qualified"
                parts.append(f"Selected goal ({example['family']}/{example['presentation']}; "
                             f"{qualification}): {brief(example['goal'], 240)}")
                dimensions = example.get("check_semantics_dimensions")
                if isinstance(dimensions, list):
                    observed = sorted({name for name in dimensions if isinstance(name, str)
                                       and name in CHECK_SEMANTIC_DIMENSIONS})
                    if observed:
                        parts.append("Review-reported check dimensions (not independent proof): " + ", ".join(observed))
                decisions = example.get("decisions")
                if not isinstance(decisions, list):
                    decisions = []
                evidenced = [item for item in decisions[:2] if isinstance(item, dict)
                             and all(isinstance(item.get(key), str) and item[key].strip()
                                     for key in ("decision", "evidence")) and not item.get("leak")]
                if not evidenced:
                    parts.append("No evidenced residual decision recorded (routine work is allowed)")
                for decision in evidenced:
                    parts.append(f"Residual decision: {brief(decision['decision'], 180)}; "
                                 f"public/reference evidence: {brief(decision['evidence'], 240)}")
        lines.append(" | ".join(parts))
    return lines


def summarize_ecosystems(registry: dict) -> str:
    """Bound the Design prompt; full-catalog name validation remains with the caller."""
    if not registry:
        return "None."

    def compact(value, limit):
        value = " ".join(str(value).split())
        return value if len(value) <= limit else value[:limit - 1] + "…"

    lines, keywords, shapes = [], Counter(), Counter()
    for name, spec in registry.items():
        place = compact((spec.get("facts") or spec["description"]).split(". ")[0], 160)
        members = list(spec["environments"])
        shape = f"{len(members)} members"
        shapes[shape] += 1
        keywords.update(sorted(set(compact(k, 40) for k in spec["keywords"])))
        more = f" (+{len(members) - 6} more)" if len(members) > 6 else ""
        lines.append(
            f"- {compact(name, 80)}: {', '.join(compact(k, 40) for k in spec['keywords'][:6])}; "
            f"{place}; members: {', '.join(compact(m, 40) for m in members[:6])}{more}; shape: {shape}"
        )
    if sum(map(len, lines)) + len(lines) - 1 <= 12_000:
        return "\n".join(lines)

    header = (
        f"Catalog: {len(registry)} ecosystems. Frequent domain cues: "
        + ", ".join(f"{k} ({count})" for k, count in keywords.most_common(40))
        + ". Shapes: "
        + "; ".join(f"{shape} ({count})" for shape, count in shapes.most_common(8))
        + ".\nSelected setting examples (other details omitted; names remain reserved):"
    )
    selected, used = [], len(header)
    for line in reversed(lines):
        if used + len(line) + 1 > 12_000:
            break
        selected.append(line)
        used += len(line) + 1
    return "\n".join([header, *reversed(selected)])


def render_ecosystem(spec: dict, *, member=None) -> str:
    if not spec:
        return ""
    return "\n".join([
        f"Ecosystem: {spec['name']}", spec["description"],
        *([f"Shared facts every member uses: {spec['facts']}"] if spec.get("facts") else []),
        *([f"Shared initial_time: {spec['initial_time']}. Every member default current_time must represent this exact instant; align opening fixtures with it."]
          if spec.get("initial_time") else []),
        *([spec["workflow"]] if spec.get("workflow") else []),
        "Keywords: " + ", ".join(spec["keywords"]),
        "Environment responsibilities:",
        *(f"- {name}: {role}" for name, role in spec["environments"].items()),
    ])
