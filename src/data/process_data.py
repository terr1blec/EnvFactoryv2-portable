import argparse
import hashlib
import json
import math
import random
from collections import Counter
from pathlib import Path

from src.data.task_bundle import LIFECYCLE, assessment_verdict
from src.utils.qwen_tool_serialization import serialize_tool_call
from src.gen.evidence import current_time_note
from src.tools.schema_version import task_schema_exporter_version
from src.gen.grade_gen.evidence import candidate_input_identity, qualification_diagnosis
from src.gen.query_gen.query import Attempt, Task, Turn, render_turns
from src.gen.query_gen.prompts import REFERENCE_ASSISTANT_PROMPT as INSTRUCTION
from src.gen.query_gen.complexity import difficulty_level, reference_profile
from src.gen.query_gen.execute import probe_outcome
from src.tools.tool_manager import BUILTIN_ENVS, ENVIRONMENT_NAME, ToolManager
from src.utils.data_root import portable_path, resolve_data_path
from src.utils.hashing import sha256_json, sha256_text
from src.utils.run_metadata import atomic_write
from src.utils.parser import to_JSON
from src.utils.query_sample import (
    is_query_sample, sample_turns, load_query_sample, query_sample_paths, selected_task_turn,
)


def _sample_tool_manager(sample: dict, tool_manager=None, *, frozen: bool = False):
    """Use an explicit manager, or rebuild the exact registry recorded by QueryGen."""
    if tool_manager is not None:
        return tool_manager
    config_path = sample.get("environment_config_path")
    if not isinstance(config_path, str) or not config_path.strip():
        raise ValueError(
            "Trusted export requires environment_config_path in the sample "
            "or an explicit ToolManager."
        )
    config_path = _frozen_bindings(sample)[0] if frozen else resolve_data_path(config_path)
    return ToolManager(config_path, check_determinism=False, require_snapshot_hashes=frozen)




def _trajectory_to_messages(trajectory: list) -> list:
    """Render a QueryGen trajectory as OpenAI chat messages for use as frozen history."""
    messages = []
    for step in trajectory:
        role, content = step.get("role"), step.get("content")
        if role == "user":
            messages.append({"role": "user", "content": content})
        elif role == "assistant":
            text = content if isinstance(content, str) else json.dumps(content, ensure_ascii=False)
            message = {"role": "assistant", "content": text}
            calls = step.get("tools")
            if calls:
                tool_calls = []
                for call in calls:
                    # Arguments must be an object, not the OpenAI API's JSON
                    # string: these messages are rendered by the chat template,
                    # which serializes `arguments` itself, so a string here comes
                    # out escaped inside quotes and teaches the policy a shape
                    # the tool parser cannot execute.
                    args = to_JSON(call.get("arguments", {}))
                    tool_calls.append({
                        "type": "function",
                        "function": {"name": call.get("name", ""),
                                     "arguments": args if isinstance(args, dict) else {}},
                    })
                message["tool_calls"] = tool_calls
            messages.append(message)
        elif role == "tool":
            # `tools` holds the results; `content` is an optional free-text note
            responses = list(step.get("tools") or [])
            if content:
                responses.append({"name": "", "result": content})
            for resp in responses:
                message = {"role": "tool", "content": resp.get("result", "")}
                if resp.get("name"):
                    message["name"] = resp["name"]
                messages.append(message)
    return messages


def _write_jsonl(path: Path, rows: list, shuffle: bool = False, seed: int = 42) -> None:
    """Replace an export with eligible rows, or remove it when none remain."""
    if not rows:
        path.unlink(missing_ok=True)
        print(f"No eligible rows; no export file -> {path}")
        return
    if shuffle:
        random.Random(seed).shuffle(rows)
        print(f"✅ Shuffled {len(rows)} row(s) with seed {seed}")
    path.parent.mkdir(parents=True, exist_ok=True)
    pending = path.with_suffix(".tmp")
    with pending.open("w", encoding="utf-8") as f:
        for row in rows:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")
    pending.replace(path)
    print(f"✅ Saved {len(rows)} rows -> {path}")


def _count_steps(trajectory: list) -> int:
    """Count agent decision steps (tool-call rounds plus the final answer) in a trajectory."""
    return sum(1 for step in trajectory or [] if step.get("role") == "assistant")


def _gold_tool_calls(trajectory: list) -> list:
    """Extract the gold tool-call sequence the trace reward matches a rollout against."""
    calls = []
    for step in trajectory or []:
        if step.get("role") != "assistant":
            continue
        for call in step.get("tools") or []:
            name, args = call.get("name"), call.get("arguments")
            # `arguments` is the raw parser string, so "{}" — a no-argument call —
            # is truthy and kept; only a genuinely absent one is dropped.
            if name and args is not None:
                args = to_JSON(args)
                calls.append({"name": name, "arguments": args if isinstance(args, dict) else {}})
    return calls


def turns_with_phases(sample: dict) -> list:
    """Pair every current-format turn with its scenario's phase ladder."""
    return [
        (turn, scenario.get("phases") or [])
        for scenario in sample.get("scenarios") or []
        for turn in scenario.get("turns") or []
    ]


def unlocked_envs(phases: list, turn: dict, init_state: dict) -> list:
    """Return the covered phase's cumulative active environment set."""
    covered = set((turn.get("best_task") or {}).get("covered") or [])
    phase = next(
        (phase for phase in phases if phase.get("id") in covered),
        None,
    )
    if phase is None:
        return []
    active = set(phase.get("envs") or [])
    return [env for env in init_state if env in active]


def _task_contract_problem(task: dict) -> str | None:
    """Known task defects are not the same as an unqualified Python grader.

    Inspect only the selected candidate's current evidence, never rejected siblings
    or historical repair feedback: a successfully repaired contract remains usable.
    """
    construction = task.get("construction") or {}
    qualification = construction.get("qualification") or {}
    if qualification.get("status") != "qualified":
        errors = [task.get("grade_error"), qualification.get("error"),
                  qualification.get("code"), qualification.get("reason")]
        for error in errors:
            text = str(error or "").lower().replace("_", " ")
            if "needs querygen contract review" in text:
                return "needs_querygen_contract_review"
            if "overrestrictive contract" in text:
                return "overrestrictive_contract"
    for group in ("cases", "audit_cases"):
        for trial in construction.get(group) or []:
            if trial.get("request_satisfied") is True and trial.get("judge_decision") is False:
                return "overrestrictive_contract"
    return None


def _standalone_grade_problem(sample: dict, turn: dict) -> str | None:
    """A present standalone Grade is an RL veto unless its safe pass is fresh."""
    from src.grade.admission import load_fresh_phase_grade

    registry = Path(sample.get("environment_config_path") or "")
    phase = turn.get("phase")
    if registry.name != LIFECYCLE or not phase:
        return None  # Raw checkpoints have no task-local Grade artifact.
    registry = Path(resolve_data_path(str(registry)))
    grade_path = registry.parent / phase / "grade.json"
    if not grade_path.exists():
        return None
    grade = load_fresh_phase_grade(registry.parent, phase)
    if grade is None:
        return "standalone_grade_stale_or_invalid"
    decision = grade.get("decision") or {}
    if not isinstance(decision, dict) or decision.get("status") != "passed" or decision.get("eval_grade_safe") is not True:
        return "standalone_grade_excluded"
    return None


def _task_and_attempts(
    turn: dict,
    *,
    require_trust: bool,
    reject=lambda reason, diagnostic=None: None,
) -> tuple[dict, list[dict]] | None:
    """Require current qualification for RL; retain judged-reference selection for SFT."""
    task = turn.get("best_task")
    if not isinstance(task, dict):
        reject("no_task")
        return None
    if problem := _task_contract_problem(task):
        reject(problem)
        return None
    from src.gen.task_quality import quality_acceptance
    from src.grade.admission import quarantined_reference

    if quality_acceptance(task.get("construction"))["status"] == "waived":
        reject("task_quality_waiver")
        return None
    if quarantined_reference(task.get("reference")):
        reject("quarantined_reference")
        return None
    if require_trust:
        if task.get("grade_fcn_is_draft") is True:
            reject("draft_grade_fcn")
            return None
        if task.get("grade_trustworthy") is not True:
            reject("untrusted")
            return None
        grade_fcn = task.get("grade_fcn")
        if not isinstance(grade_fcn, str) or not grade_fcn.strip():
            reject("missing_grade_fcn")
            return None
    reference = task.get("reference")
    if not isinstance(reference, dict) or (
        task.get("validity_status") != "valid"
        or not (reference.get("judge") or {}).get("decision")
    ):
        reject("invalid_reference")
        return None
    if require_trust:
        if problem := qualification_diagnosis(task):
            reject(problem.code, problem.diagnostic())
            return None
        if (verdict := assessment_verdict(task.get("construction") or {})) in {"drop", "disputed"}:
            reject(f"assessment_{verdict}")
            return None
    return task, [reference]


EXPORT_REJECTION_CATEGORIES = {
    "no_task": "eligibility", "untrusted": "eligibility", "missing_grade_fcn": "eligibility",
    "invalid_reference": "eligibility",
    "assessment_drop": "assessment", "assessment_disputed": "assessment",
    "source_exclusion": "exclusion", "task_quality_exclusion": "exclusion",
    "stale_input_identity": "receipt_stale",
}


class MissingExportFile(FileNotFoundError):
    """A frozen registry or environment source is absent; the export still fails."""

    def __init__(self, component: str, cause: FileNotFoundError, **details):
        self.diagnostic = {
            "category": "missing_file", "code": "missing_file", "component": component,
            "path": None if cause.filename is None else str(cause.filename), **details, "error": str(cause),
        }
        super().__init__(f"missing_file {json.dumps(self.diagnostic, ensure_ascii=False)}")


class ExportLog:
    """Filter counts and the dropped (task folder, phase, reason, diagnostic) of one export."""

    def __init__(self, *, source_exclusions: set[str] | None = None, task_exclusions=None):
        self.counts, self.excluded = Counter(), []
        self.source_exclusions = frozenset(source_exclusions or ())
        self.task_exclusions = dict(task_exclusions or {})

    def reject(self, sample: dict, turn: dict, reason: str, diagnostic: dict | None = None) -> None:
        if diagnostic is None:
            category = EXPORT_REJECTION_CATEGORIES.get(reason.partition(":")[0], "export_rejected")
            diagnostic = {"category": category, "code": reason}
        self.counts[f"rejected_{reason.partition(':')[0]}"] += 1
        covered = (turn.get("best_task") or {}).get("covered") or [None]
        self.excluded.append({"task": _task_folder(sample), "phase": covered[0], "reason": reason,
                              "diagnostic": diagnostic})

    @classmethod
    def from_source_exclusions(cls, path):
        """Consume source-wide quarantine and exact task-phase quality exclusions."""
        if path is None:
            return cls()
        report = json.loads(Path(path).read_text(encoding="utf-8"))
        sources, tasks = set(), {}
        for record in report.get("sources", []):
            digest = record.get("grade_fcn_sha256")
            if not isinstance(digest, str) or len(digest) != 64 or any(c not in "0123456789abcdef" for c in digest):
                raise ValueError("Source exclusions require lowercase SHA256 identities")
            sources.add(digest)
        for record in report.get("tasks", []):
            identity, phase = record.get("lifecycle_id"), record.get("phase")
            if not isinstance(identity, str) or not identity or not isinstance(phase, str) or not phase:
                raise ValueError("Task exclusions require lifecycle_id and phase")
            digest = record.get("grade_fcn_sha256")
            if digest is not None and (not isinstance(digest, str) or len(digest) != 64
                                      or any(c not in "0123456789abcdef" for c in digest)):
                raise ValueError("Task exclusion hashes must be lowercase SHA256 identities")
            tasks[(identity, phase)] = digest
        return cls(source_exclusions=sources, task_exclusions=tasks)


def _task_folder(sample: dict) -> str | None:
    registry = Path(sample.get("environment_config_path") or "")
    return registry.parent.name if registry.name == LIFECYCLE else sample.get("id")


def tool_call_trajectory_sha256(trajectory: list) -> str:
    """Hash ordered assistant calls, ignoring reasoning, results, IDs and batching.

    Arguments must be JSON objects; reject ambiguous or non-JSON values rather
    than repairing them. Object key order and JSON whitespace are immaterial,
    while call order, array order and argument values remain significant.
    """
    def reject_constant(value):
        raise ValueError(f"Nonfinite tool argument: {value}")

    def unique_object(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                raise ValueError(f"Duplicate tool argument key: {key}")
            result[key] = value
        return result

    def validate_json(value):
        if isinstance(value, dict):
            for key, item in value.items():
                if not isinstance(key, str):
                    raise ValueError("Tool argument object keys must be strings")
                validate_json(item)
        elif isinstance(value, list):
            for item in value:
                validate_json(item)
        elif value is None or isinstance(value, (str, bool, int)):
            return
        elif isinstance(value, float) and math.isfinite(value):
            return
        else:
            raise ValueError("Tool arguments must contain only finite JSON values")

    calls = []
    for step in trajectory:
        if step.get("role") != "assistant":
            continue
        for call in step.get("tools") or []:
            name, arguments = call.get("name"), call.get("arguments")
            if not isinstance(name, str) or not name:
                raise ValueError("Tool calls require a nonempty name")
            if isinstance(arguments, str):
                arguments = json.loads(arguments, parse_constant=reject_constant, object_pairs_hook=unique_object)
            if not isinstance(arguments, dict):
                raise ValueError("Tool arguments must be a JSON object")
            validate_json(arguments)
            calls.append({"name": name, "arguments": arguments})
    return sha256_json(calls, strict=True)


def sft_schema_mode(options: dict | None) -> str:
    """Direct reference exports retain the legacy default; strict validation is opt-in."""
    options = options or {}
    mode = options.get("sft_schema", "auto")
    if mode == "auto":
        return "legacy-action"
    if mode not in {"legacy-action", "reasoning-action"}:
        raise ValueError(f"Invalid SFT schema: {mode!r}")
    return mode


def validate_reasoning_loss_weight(value: float) -> float:
    """Accept finite nonnegative weights; booleans are masks, not numeric weights."""
    try:
        valid = type(value) in (int, float) and math.isfinite(value) and value >= 0
    except OverflowError:
        valid = False
    if not valid:
        raise ValueError("reasoning_loss_weight must be finite, nonnegative, and numeric")
    return float(value)


def _reasoning_and_content(step: dict) -> tuple[str, str]:
    """Only use saved reasoning or a genuine nonempty leading think block."""
    content = step.get("content") if isinstance(step.get("content"), str) else ""
    reasoning = step.get("reasoning_content")
    if content.lstrip().startswith("<think>") and "</think>" in content:
        think, _, rest = content.lstrip()[len("<think>"):].partition("</think>")
        if not isinstance(reasoning, str) or not reasoning.strip():
            reasoning = think
        content = rest.lstrip()
    return reasoning.strip() if isinstance(reasoning, str) else "", content


def _has_supervised_final_reply(trajectory: list) -> bool:
    if not trajectory:
        return False
    final = trajectory[-1]
    raw_content = final.get("content")
    # A truncated leading think block is not visible final-answer content.
    if (isinstance(raw_content, str) and raw_content.lstrip().startswith("<think>")
            and "</think>" not in raw_content):
        return False
    _, content = _reasoning_and_content(final)
    return (final.get("role") == "assistant" and final.get("loss") is not False
            and bool(content.strip()))


def _tool_batch_mask_reasons(calls: list, responses: list) -> list[str]:
    """Fail closed only when call/response pairing or execution order is damaged."""
    if not isinstance(calls, list) or not isinstance(responses, list):
        return ["invalid_tool_batch_structure"]
    if len(calls) != len(responses):
        return ["unanswered_tool_batch"]
    reasons = []
    for call, response in zip(calls, responses):
        if not isinstance(call, dict) or not isinstance(response, dict):
            reasons.append("invalid_tool_batch_structure")
            continue
        if not call.get("name") or response.get("name") != call["name"]:
            reasons.append("mismatched_tool_response")
        # A repeated tool name cannot expose reordered responses on its own.
        # Compare recorded identities when present, but never invent missing IDs.
        for key in ("call_id", "tool_call_id", "id"):
            if call.get(key) is not None and response.get(key) is not None and call[key] != response[key]:
                reasons.append("mismatched_tool_response_id")
        if (call.get("id") is not None and response.get("tool_call_id") is not None
                and call["id"] != response["tool_call_id"]):
            reasons.append("mismatched_tool_response_id")
    return list(dict.fromkeys(reasons))


def _failed_tool_result(result) -> bool:
    """Inspect execution envelopes, never nested business records or keywords."""
    prefixes = ("Error calling ", "Unknown function", "Invalid JSON", "Error:", "ERROR:")
    if isinstance(result, str):
        if result.lstrip().startswith(prefixes):
            return True
        try:
            result = json.loads(result)
        except ValueError:
            return False
    if isinstance(result, str):
        return result.lstrip().startswith(prefixes)
    if not isinstance(result, dict):
        return False
    if result.get("success") is False or result.get("error") or result.get("error_code"):
        return True
    envelope = result.keys() <= {"status", "ok", "success", "message", "detail", "error", "error_code"}
    # Bare ok/status flags are ambiguous. An execution envelope also explains the failure.
    if envelope and (result.get("message") or result.get("detail")) and (
        result.get("ok") is False or str(result.get("status", "")).strip().lower() in {"error", "failed", "failure"}
    ):
        return True
    # Swift wraps non-JSON execution text in a single result field.
    return result.keys() == {"result"} and _failed_tool_result(result["result"])


def _tool_call_failed(response: dict) -> bool:
    # Only the execution record's rejected flag is a transport rejection;
    # a returned business object can legitimately contain rejected=True.
    return response.get("rejected") is True or _failed_tool_result(response) or any(
        _failed_tool_result(response.get(key)) for key in ("result", "raw", "visible")
    )


def _sft_tool_response_content(response: dict) -> str:
    """Keep the existing visible response representation, including error context."""
    result = response.get("result", "")
    if isinstance(result, str):
        try:
            json.loads(result)
            return result
        except ValueError:
            return json.dumps({"result": result}, ensure_ascii=False)
    return json.dumps(result, ensure_ascii=False)


def _tool_call_mask_plan(trajectory: list, *, strict_ra: bool = False, mask_errors: bool = True) -> dict:
    """Any masked call masks the contiguous canonical SFT tool-call batch.

    Duplicate detection follows saved executions and resets at user/phase
    boundaries. Empty response placeholders do not split an emitted batch.
    """
    plan, previous, phase, response_index = {}, None, None, None
    pending = []

    def finish_batch():
        reasons = list(dict.fromkeys(reason for batch in pending
                                     for call in batch["calls"] for reason in call["reasons"]))
        for batch in pending:
            batch["batch_reasons"], batch["loss"] = reasons, not reasons
            for call in batch["calls"]:
                if reasons and call["loss"]:
                    call["reasons"] = ["batch_contains_masked_tool_call"]
                call["loss"] = not reasons
        pending.clear()

    for index, step in enumerate(trajectory):
        role = step.get("role")
        if role == "assistant":
            reasoning, content = (_reasoning_and_content(step) if strict_ra else
                                  (step.get("reasoning_content"), step.get("content")))
            boundary = bool(reasoning or content)
        else:
            boundary = role == "user" or (role == "tool" and bool(step.get("content") or step.get("tools")))
        if boundary:
            finish_batch()
        current_phase = step.get("phase")
        if step.get("role") in {"user", "system"} or (current_phase is not None and current_phase != phase):
            previous = None
        if current_phase is not None:
            phase = current_phase
        if step.get("role") == "tool" and index != response_index:
            previous = None  # An orphan response must not create false adjacency.
        calls = step.get("tools") if step.get("role") == "assistant" else None
        if not calls:
            continue
        if not isinstance(calls, list) or any(not isinstance(call, dict) for call in calls):
            raise ValueError("Invalid tool call batch structure")
        following = trajectory[index + 1] if index + 1 < len(trajectory) else {}
        response_index = index + 1 if following.get("role") == "tool" else None
        responses = (following.get("tools") or []) if following.get("role") == "tool" else []
        batch_reasons = _tool_batch_mask_reasons(calls, responses)
        entries = []
        for call_index, call in enumerate(calls):
            reasons = list(batch_reasons)
            if step.get("loss") is False or call.get("loss") is False:
                reasons.append("existing_loss_false")
            # Raw execution errors may not survive visible-response truncation.
            recorded = call.get("sft_mask_reasons") or []
            if not isinstance(recorded, list) or any(not isinstance(reason, str) for reason in recorded):
                raise ValueError("Invalid per-call mask reasons")
            reasons.extend(recorded)
            identity = None
            if not batch_reasons:
                response = responses[call_index]
                if mask_errors and _tool_call_failed(response):
                    reasons.append("failed_tool_call")
                try:
                    call_digest = tool_call_trajectory_sha256([{"role": "assistant", "tools": [call]}])
                    # Use the same serialization as the emitted tool_response;
                    # strict hashing rejects duplicate keys, nonfinite/lossy JSON.
                    response_digest = tool_call_trajectory_sha256([{"role": "assistant", "tools": [{
                        "name": "response", "arguments": '{"response":' + _sft_tool_response_content(response) + '}',
                    }]}])
                    identity = (call_digest, response_digest)
                except (TypeError, ValueError):
                    pass  # Unknown equality is not proof of a duplicate.
                if identity is not None and identity == previous:
                    reasons.append("adjacent_identical_tool_call_and_response")
            reasons = list(dict.fromkeys(reasons))
            entries.append({"trajectory_step": index, "call_index": call_index,
                            "tool_name": call.get("name"), "reasons": reasons, "loss": not reasons})
            # Retain failed/already-masked predecessors; never bridge a damaged batch.
            previous = identity
        plan[index] = {"batch_reasons": batch_reasons, "calls": entries}
        pending.append(plan[index])
    finish_batch()
    return plan


def _masked_reasoning_steps(trajectory: list, mask_plan: dict) -> set[int]:
    """Associate reasoning fragments with the next call batch, never a later turn.

    Separate assistant reasoning messages belong to the following calls until an
    emitted user/observation or earlier call intervenes. Empty tool placeholders
    and skipped system records are not message boundaries.
    """
    masked, preceding = set(), []
    for index, step in enumerate(trajectory):
        role = step.get("role")
        if role == "assistant":
            preceding.append(index)
            if step.get("tools"):
                if not mask_plan[index]["loss"]:
                    masked.update(preceding)
                preceding.clear()
        elif role == "user" or (role == "tool" and (step.get("content") or step.get("tools"))):
            preceding.clear()
    return masked


def _sft_call_schema_issue(call: dict, tools: list[dict]) -> str | None:
    """Validate exactly the corrected advertised schema plus closed Python kwargs."""
    from src.rollout.slime.format_mask import _schema_validator

    functions = {tool["function"]["name"]: tool["function"] for tool in tools}
    name = call.get("name")
    if name not in functions:
        return f"unknown_tool:{name}"
    arguments = call.get("arguments")
    try:
        # The canonicalizer also rejects duplicate keys, NaN and lossy JSON shapes.
        tool_call_trajectory_sha256([{"role": "assistant", "tools": [call]}])
        arguments = json.loads(arguments) if isinstance(arguments, str) else arguments
    except (TypeError, ValueError):
        return f"invalid_json_arguments:{name}"
    schema = functions[name].get("parameters") or {"type": "object", "properties": {}}
    extra = set(arguments) - set(schema.get("properties") or {})
    # build_schema_from_fn rejects **kwargs; additionalProperties omitted by
    # transformers therefore does NOT authorize unknown top-level parameters.
    if extra:
        return f"unexpected_parameters:{name}:{','.join(sorted(extra))}"
    errors = sorted(_schema_validator(json.dumps(schema, sort_keys=True)).iter_errors(arguments),
                    key=lambda error: (str(list(error.absolute_path)), error.message))
    if errors:
        error = errors[0]
        return f"schema:{name}:{'/'.join(map(str, error.absolute_path))}:{error.validator}"
    return None


def _validate_reasoning_action_attempt(attempt: dict, tools: list[dict]) -> tuple[str | None, dict]:
    """Require genuine current reasoning, schema-valid actions and a visible final reply."""
    trajectory = attempt.get("trajectory") or []
    audit = {"schema": "reasoning-action", "masked_tool_batches": [], "masked_tool_calls": [],
             "supervised_tool_calls": 0, "tool_call_loss_policy": "any-masked-call-masks-batch-and-reasoning-v2"}
    if not any(_reasoning_and_content(step)[0] for step in trajectory
               if step.get("role") == "assistant" and step.get("loss") is not False):
        return "missing_current_reasoning", audit
    if not _has_supervised_final_reply(trajectory):
        return "missing_current_supervised_final_reply", audit
    try:
        mask_plan = _tool_call_mask_plan(trajectory, strict_ra=True)
    except ValueError:
        return "invalid_current_tool_batch_structure", audit
    for index, batch in mask_plan.items():
        calls = trajectory[index]["tools"]
        reasons = batch["batch_reasons"]
        if reasons:
            audit["masked_tool_batches"].append({"trajectory_step": index, "reasons": reasons,
                                                  "tool_names": [call.get("name") for call in calls]})
        for call, mask in zip(calls, batch["calls"]):
            if not mask["loss"]:
                audit["masked_tool_calls"].append(dict(mask))
                continue
            if issue := _sft_call_schema_issue(call, tools):
                return f"invalid_current_tool_call:{issue}", audit
            audit["supervised_tool_calls"] += 1
    if not audit["supervised_tool_calls"]:
        return "no_valid_current_supervised_action", audit
    masked_reasoning = _masked_reasoning_steps(trajectory, mask_plan)
    if not any(_reasoning_and_content(step)[0] for index, step in enumerate(trajectory)
               if step.get("role") == "assistant" and step.get("loss") is not False
               and index not in masked_reasoning):
        return "no_valid_current_supervised_reasoning", audit
    return None, audit


def validate_swift_row(row: dict, *, sft_schema: str = "legacy-action", reasoning_loss_weight: float = 1.0) -> None:
    """Validate native MS-Swift SFT messages; intentional zero reasoning weight does not drop rows."""
    weight = validate_reasoning_loss_weight(reasoning_loss_weight)
    if sft_schema not in {"legacy-action", "reasoning-action"}:
        raise ValueError(f"Unknown SFT schema: {sft_schema!r}")
    if not isinstance(row, dict) or not isinstance(row.get("tools"), str):
        raise ValueError("SFT tools must be a JSON string")
    tools = json.loads(row["tools"])
    if not isinstance(tools, list) or not tools or any(
        not isinstance(tool, dict) or not isinstance(tool.get("function"), dict)
        or not isinstance(tool["function"].get("name"), str) or not tool["function"]["name"]
        for tool in tools
    ):
        raise ValueError("SFT requires valid named tools")
    names = {tool["function"]["name"] for tool in tools}
    messages = row.get("messages")
    if not isinstance(messages, list) or not messages or any(
        not isinstance(message, dict) or not isinstance(message.get("content"), str)
        or message.get("role") not in {"system", "user", "assistant", "tool_call", "tool_response"}
        for message in messages
    ):
        raise ValueError("Invalid SFT messages")
    if messages[0]["role"] != "system" or messages[-1]["role"] != "assistant":
        raise ValueError("SFT requires tools, a system prompt, and a final assistant reply")
    if not _has_supervised_final_reply(messages) or messages[-1].get("loss") is not True:
        raise ValueError("SFT final assistant reply must carry loss")
    batch_loss, reasoning = None, []
    for message in messages:
        role = message["role"]
        if role in {"assistant", "tool_call"} and type(message.get("loss")) is not bool:
            raise ValueError("SFT assistant and tool_call messages require boolean loss")
        scale = validate_reasoning_loss_weight(message.get("loss_scale", 1.0))
        is_reasoning = role == "assistant" and bool(_reasoning_and_content(message)[0])
        if role in {"assistant", "tool_call"} and not is_reasoning and scale != 1:
            raise ValueError("SFT reasoning weight must not change action/content/final loss_scale")
        if role == "assistant":
            if batch_loss is not None:
                reasoning = []
            batch_loss = None
            if is_reasoning:
                if message["loss"] and (weight == 0 or scale != weight):
                    raise ValueError("SFT reasoning loss does not match reasoning_loss_weight")
                reasoning.append(message)
        elif role == "tool_call":
            if batch_loss is not None and message["loss"] != batch_loss:
                raise ValueError("SFT parallel tool calls must share batch loss")
            batch_loss = message["loss"]
            if not batch_loss and any(part["loss"] for part in reasoning):
                raise ValueError("SFT masked batch must also mask its reasoning")
            call = json.loads(message["content"])
            if (not isinstance(call, dict) or not isinstance(call.get("name"), str)
                    or not isinstance(call.get("arguments"), dict)):
                raise ValueError("Invalid SFT tool call structure")
            if call["name"] not in names and message.get("loss") is True:
                raise ValueError(f"Invalid SFT tool call: {call['name']}")
            if sft_schema == "reasoning-action" and message.get("loss") is True:
                if issue := _sft_call_schema_issue(call, tools):
                    raise ValueError(f"Invalid supervised SFT tool call: {issue}")
        else:
            batch_loss, reasoning = None, []
            if role == "tool_response":
                json.loads(message["content"])
    if sft_schema == "reasoning-action":
        metadata = row.get("metadata")
        validation = metadata.get("sft_validation") if isinstance(metadata, dict) else None
        current_start = validation.get("current_message_start") if isinstance(validation, dict) else None
        if type(current_start) is not int or not 0 <= current_start < len(messages):
            raise ValueError("SFT requires a valid current_message_start boundary")
        if any(message.get("loss") is True for message in messages[:current_start]
               if message["role"] in {"assistant", "tool_call"}):
            raise ValueError("SFT history must remain masked")
        current = messages[current_start:]
        if not any(message["role"] == "assistant" and (weight == 0 or message.get("loss") is True)
                   and _reasoning_and_content(message)[0] for message in current):
            raise ValueError("SFT reasoning-action requires real current reasoning, supervised unless its weight is zero")
        if not any(message["role"] == "tool_call" and message.get("loss") is True for message in current):
            raise ValueError("SFT reasoning-action requires a valid current supervised action")




def _training_turns(sample: dict, *, require_trust: bool, tool_manager=None, log: ExportLog | None = None) -> list:
    """Each committed turn's selected task, with the history of earlier committed turns."""
    result = []
    history_safe = True
    builtin = {name.lower() for name in BUILTIN_ENVS | set(getattr(tool_manager, "builtin_servers", ()))}
    for turn, phases in turns_with_phases(sample):
        if log is not None:
            log.counts["turns_seen"] += 1
        selected = selected_task_turn(sample, turn)
        reject = ((lambda reason, diagnostic=None: log.reject(sample, turn, reason, diagnostic))
                  if log is not None else (lambda reason, diagnostic=None: None))
        admitted = _task_and_attempts(turn, require_trust=require_trust, reject=reject)
        if admitted is not None and require_trust:
            if problem := _standalone_grade_problem(sample, turn):
                reject(problem)
                admitted = None
        if admitted is not None and require_trust and log is not None:
            source = admitted[0]["construction"]["qualification"]["grade_fcn_sha256"]
            if source in log.source_exclusions:
                reject("source_exclusion")
                admitted = None
            task_key = (sample.get("id"), turn.get("phase"))
            if task_key in log.task_exclusions and log.task_exclusions[task_key] in {None, source}:
                reject("task_quality_exclusion")
                admitted = None
        task = turn.get("best_task") or {}
        reference = task.get("reference")
        reference = reference if isinstance(reference, dict) else {}
        envs = unlocked_envs(phases, turn, turn.get("init_state") or {}) or sample.get("envs") or []
        for env in set(envs) | set(turn.get("init_state") or {}) | set(reference.get("final_state") or {}):
            if env.lower() in builtin:
                raise ValueError(f"Builtin environment {env} cannot be exported for training.")
        # Earlier committed references also become training history, even when their row is skipped.
        for step in reference.get("trajectory") or []:
            if step.get("role") not in {"assistant", "tool"}:
                continue
            for call in step.get("tools") or []:
                name = call.get("name") or ""
                if name.lower().split("_", 1)[0] in builtin:
                    raise ValueError(f"Builtin tool {name} cannot be exported in training trajectories.")
        exportable = []
        current_safe = admitted is not None
        if require_trust and admitted is not None and not history_safe:
            reject("unsafe_reference_history")
            admitted = None
        if require_trust and reference.get("trajectory"):
            history_safe = history_safe and current_safe
        if admitted is not None:
            if selected:
                exportable.append(admitted)
            elif log is not None:
                log.counts["skipped_not_selected_phase"] += 1
        result.append((turn, phases, exportable))
    return result


def load_raw_data(raw_data_folders) -> list:
    """Load QueryGen sample files from one or more folders as ``[(path, sample)]``."""
    if isinstance(raw_data_folders, (str, Path)):
        raw_data_folders = [raw_data_folders]

    samples, seen = {}, set()
    for raw_data_folder in raw_data_folders:
        folder = Path(raw_data_folder)
        files = query_sample_paths(folder)
        if not files:
            print(f"⚠️ No sample files found in {folder}")

        for f in files:
            f = f.resolve()
            identity = f
            if f.is_file() and f.name in {LIFECYCLE, "task.json"}:
                identity = identity.parent
            if identity in seen:
                continue
            seen.add(identity)
            try:
                data = load_query_sample(f)
            except Exception as e:
                print(f"⚠️ Bad json, skip {f}: {e}")
                continue
            if not is_query_sample(data):
                print(f"⚠️ Not a QueryGen sample, skip {f}")
                continue
            if not f.is_file() or f.name in {LIFECYCLE, "task.json"}:
                identity = Path(resolve_data_path(data["environment_config_path"])).resolve()
            selection = data.get("task_selection")
            phase = (selection["scenario"], selection["turn"]) if selection else None
            lifecycle = samples.setdefault(identity, {})
            if phase is None:
                lifecycle.clear()
            elif None in lifecycle:
                continue
            lifecycle.setdefault(phase, (str(f), data))
    return [item for lifecycle in samples.values() for item in lifecycle.values()]


def connected_split_groups(token_lists):
    """Return a stable component key for each row, joining any shared split token."""
    parent = {}

    def root(key):
        parent.setdefault(key, key)
        while parent[key] != key:
            parent[key] = parent[parent[key]]
            key = parent[key]
        return key

    keys = []
    for first, *rest in token_lists:
        for token in rest:
            left, right = sorted((root(first), root(token)))
            parent[right] = left
        keys.append(first)
    return [root(key) for key in keys]


def split_raw_data(samples: list, train_val_split_ratio: float = 1.0):
    """Keep a lifecycle and related families in the same train/val partition."""
    if not 0 <= train_val_split_ratio <= 1:
        raise ValueError("train_val_split_ratio must be between 0 and 1")
    samples = list(samples)
    if not samples:
        return [], []
    keys = connected_split_groups(
        [str(sample.get("id") or path), *_family_split_tokens(sample)] for path, sample in samples
    )
    # Hash group keys so folder ordering does not determine the partition.
    groups = sorted(set(keys), key=sha256_text)
    train_ids = set(groups[:int(len(groups) * train_val_split_ratio)])
    train = [item for item, key in zip(samples, keys) if key in train_ids]
    val = [item for item, key in zip(samples, keys) if key not in train_ids]
    print(f"✅ Split {len(samples)} file(s) into {len(train)} train / {len(val)} val")
    return train, val


def _task_metrics(task: dict, reference: dict) -> dict:
    """Per-task construction metrics carried into RL rows for filtering and curricula."""
    construction = task.get("construction") or {}
    return {
        "grade_score": float(reference.get("grade_score") or 0.0),
        "solver_probe": probe_outcome(construction.get("solver_probe")),
        **({"assessments": [{key: value for key, value in run.items() if key != "trials"}
                            for run in construction["assessments"]]} if construction.get("assessments") else {}),
    }


def _task_difficulty(task: dict, reference: dict) -> dict:
    """One difficulty label for curricula, from the work the judged reference does."""
    trajectory = reference.get("trajectory") or []
    profile = reference_profile(trajectory)
    raw_checks = (task.get("spec") or {}).get("checks") or []
    checks = len(raw_checks)
    return {
        "level": difficulty_level(profile, raw_checks), "source": "structure", **profile, "checks": checks,
        "reference_calls": len(_gold_tool_calls(trajectory)),
        "levers": [lever.get("lever") for lever in (task.get("spec") or {}).get("levers") or []],
    }


def _family_records(record):
    """Visit only known sample/task containers, never arbitrary environment state."""
    if not isinstance(record, dict):
        return
    yield record
    for key in ("metadata", "task", "construction", "best_task", "family", "seed_receipt"):
        yield from _family_records(record.get(key))
    for key in ("scenarios", "turns", "tasks"):
        for child in record.get(key) or []:
            yield from _family_records(child)


def _family_split_tokens(record):
    return [
        "family:" + str(item[key])
        for item in _family_records(record)
        for key in ("family_id", "split_group", "contrastive_family_id")
        if item.get(key)
    ]


def _family_metadata(*records):
    result = {}
    for source in records:
        for record in _family_records(source):
            for key in ("family_id", "split_group", "variant_id", "archetype", "base_world_sha256"):
                if key in record:
                    result[key] = record[key]
    return result


def _row_identity(sample: dict, turn: dict, task: dict) -> dict:
    """Persist the phase clock, verified qualification identity and curation decision."""
    phase_id = (task.get("covered") or [None])[0]
    return {
        "id": f"{sample.get('id')}:{phase_id}",
        "phase_id": phase_id,
        **({"ecosystem": sample.get("ecosystem")} if "ecosystem" in sample else {}),
        "start_time": turn.get("start_time", ""),
        "grade_trustworthy": task["grade_trustworthy"],
        "qualification": dict(task["construction"]["qualification"]),
        **({"evidence_protocol_version": task["construction"]["evidence_protocol_version"]}
           if "evidence_protocol_version" in task["construction"] else {}),
        "input_identity": dict(task["construction"]["input_identity"]),
        "grade_fcn_sha256": task["construction"]["qualification"]["grade_fcn_sha256"],
        "assessment_verdict": assessment_verdict(task["construction"]),
        "curation": {"decision": "admit", "reason": "current_qualification"},
        **_family_metadata({k: v for k, v in sample.items() if k not in {"scenarios", "turns", "tasks"}},
                           task),
    }


def _frozen_bindings(sample: dict) -> tuple[Path, dict]:
    """Check the task-local boundary before any frozen module can be imported."""
    registry = Path(resolve_data_path(sample["environment_config_path"]))
    bindings = json.loads(registry.read_text(encoding="utf-8")).get("environment_bindings")
    if not isinstance(bindings, dict):
        raise ValueError("RL export requires a task's frozen environment_bindings, not a shared registry")
    snapshots = registry.parent.resolve() / "envs"
    for env, binding in bindings.items():
        relative = Path(binding["path"])
        path = (registry.parent / relative).resolve()
        if relative.is_absolute() or ".." in relative.parts or not path.is_relative_to(snapshots):
            raise ValueError(f"{env} does not point into the task's frozen envs/: {path}")
    return registry, bindings


def _snapshot_paths(sample: dict, active_envs: list[str], tool_manager: ToolManager) -> dict:
    """The active phase's frozen files, with hashes of the exact qualified code."""
    builtin = {name.lower() for name in BUILTIN_ENVS | set(getattr(tool_manager, "builtin_servers", ()))}
    for env in active_envs:
        if env.lower() in builtin:
            raise ValueError(f"Builtin environment {env} cannot be exported for training.")
    registry, bindings = _frozen_bindings(sample)
    if len({env.lower() for env in active_envs}) != len(active_envs):
        raise ValueError(f"Active environment names must be unique ignoring case: {active_envs}")
    paths = {}
    for env in active_envs:
        # Reject here what the training loader would reject on every rollout.
        if not ENVIRONMENT_NAME.fullmatch(env) or not tool_manager._servers[env]["tool_names"]:
            raise ValueError(f"{env} cannot be loaded for training: invalid name or no public tools")
        binding = bindings[env]
        path = (registry.parent / binding["path"]).resolve()
        source = path.read_bytes()
        digest = hashlib.sha256(source).hexdigest()
        if str(binding.get("sha256")).lower() != digest:
            raise ValueError(f"Frozen environment hash mismatch: {env}")
        if source != tool_manager._servers[env]["source_code"]:
            raise ValueError(f"Frozen environment changed during export: {env}")
        paths[env] = {"path": portable_path(path), "sha256": digest}
    if not paths:
        raise ValueError("RL export requires at least one active frozen environment")
    return paths



def _verified_export_turns(sample, training_turns, tool_manager, log):
    """Recompute immutable candidate inputs once, after the frozen import boundary."""
    verified = []
    previous = []
    history_safe = True
    for turn, phases, exportable in training_turns:
        task = turn.get("best_task") or {}
        if exportable and not history_safe:
            if log is not None:
                log.reject(sample, turn, "unsafe_reference_history")
            exportable = []
        # Even an unselected prior phase supplies solver-visible tool history.
        # Authenticate its inputs rather than trusting receipt hashes alone.
        if tool_manager is not None and _task_and_attempts(turn, require_trust=True) is not None:
            construction = task["construction"]
            stored = construction["input_identity"]
            identity = candidate_input_identity(
                tool_manager,
                opening=turn.get("init_state") or {}, query=task.get("query", ""),
                spec=task["spec"], evidence=construction.get("evidence") or {},
                tool_calls=construction.get("tool_calls") or [], history=render_turns(previous),
                opening_time=turn.get("start_time", ""),
                active_envs=unlocked_envs(phases, turn, turn.get("init_state") or {}),
                version=stored.get("version", 1),
                exporter_version=task_schema_exporter_version(task),
            )
            if identity != stored:
                if log is not None and exportable:
                    log.reject(sample, turn, "stale_input_identity")
                exportable = []
                if (task.get("reference") or {}).get("trajectory"):
                    history_safe = False
        verified.append((turn, phases, exportable))
        reference = task.get("reference")
        previous.append(Turn(best_task=Task(
            query=task.get("query", ""),
            reference=Attempt(trajectory=reference.get("trajectory") or []) if isinstance(reference, dict) else None,
        )))
    return verified



def _system_message(turn: dict) -> dict:
    """The assistant prompt with the clock the task was validated under."""
    return {"role": "system", "content": INSTRUCTION.strip() + current_time_note(turn.get("start_time", ""))}


def convert_to_slime_format(
    sample: dict,
    *,
    tool_manager=None,
    log: ExportLog | None = None,
) -> list:
    """Convert qualified tasks into RL rows with frozen environments and prior-turn history."""
    training_turns = _training_turns(sample, require_trust=True, tool_manager=tool_manager, log=log)
    own_manager = tool_manager is None and any(exportable for _, _, exportable in training_turns)
    try:
        if own_manager:
            tool_manager = _sample_tool_manager(sample, frozen=True)
        try:
            training_turns = _verified_export_turns(sample, training_turns, tool_manager, log)
            return _slime_rows(sample, tool_manager, log, training_turns)
        finally:
            if own_manager:
                tool_manager.shutdown()
    except FileNotFoundError as exc:
        missing = MissingExportFile("frozen_environment", exc)
        if log is not None:
            for turn, _, exportable in training_turns:
                if exportable:
                    log.reject(sample, turn, "missing_file", missing.diagnostic)
        raise missing from exc


def _slime_rows(sample, tool_manager, log, training_turns):
    rows = []
    history = []
    for turn, phases, exportable in training_turns:
        init_state = turn.get("init_state") or {}
        unlocked = unlocked_envs(phases, turn, init_state)

        for task, _ in exportable:
            reference = task.get("reference")
            gold_calls = _gold_tool_calls(reference.get("trajectory") or [])
            query = task.get("query", "")
            identity = _row_identity(sample, turn, task)
            env_paths = _snapshot_paths(sample, unlocked, tool_manager)

            prompt = [_system_message(turn)]
            prompt.extend(history)
            prompt.append({"role": "user", "content": query})

            rows.append({
                "id": identity["id"],
                "prompt": prompt,
                "label": {"ground_truth": gold_calls},
                "metadata": {
                    **{key: value for key, value in identity.items() if key != "id"},
                    "envs": env_paths,
                    "schema_exporter_version": task_schema_exporter_version(task),
                    "initial_state": init_state,
                    "final_state": reference.get("final_state") or {},
                    "grade_fcn": task.get("grade_fcn") or "",
                    "metrics": _task_metrics(task, reference),
                    "difficulty": _task_difficulty(task, reference),
                },
            })
        # Add the best attempt to history
        best_task = turn.get("best_task") or {}
        reference = best_task.get("reference")
        best_traj = reference.get("trajectory") if isinstance(reference, dict) else None
        if best_traj:
            history.extend(_trajectory_to_messages(best_traj))
    if log is not None and rows:
        log.counts["exported"] += len(rows)
    return rows


def _validate_direct_sft_options(options: dict | None) -> None:
    """Reject unsupported selection policies before loading sources or writing output."""
    unsupported = set(options or {}) - {"sft_schema", "reasoning_loss_weight"}
    if unsupported:
        raise ValueError("Unsupported direct SFT options: " + ", ".join(sorted(unsupported)))
    sft_schema_mode(options)
    validate_reasoning_loss_weight((options or {}).get("reasoning_loss_weight", 1.0))


def convert_to_swift_format(
        sample: dict, tool_manager: ToolManager,
        *, sft_options: dict | None = None, log: ExportLog | None = None,
    ) -> list:
    """Export native MS-Swift agent messages with conservative batch loss masks.

    Swift 4.6.2 renders JSON literals and preserves message loss natively with
    template_backend=swift. No ToolAgent training plugin is required.
    """
    def _trajectory_to_swift_messages(
            trajectory: list, think: bool = True, loss: bool = True,
            *, mask_records: list | None = None, message_offset: int = 0,
        ) -> list:
        messages = []
        # Match emitted text boundaries in both schemas, including empty think blocks.
        mask_plan = _tool_call_mask_plan(trajectory, strict_ra=think)
        masked_reasoning = _masked_reasoning_steps(trajectory, mask_plan)
        for index, step in enumerate(trajectory):
            role, content = step["role"], step["content"]
            assert isinstance(content, str)
            reasoning_content = step.get("reasoning_content")
            if think and role == "assistant":
                reasoning_content, content = _reasoning_and_content(step)
            if role == "user":
                assert content, f"User content should never be empty: {content}."
                messages.append({"role": "user", "content": content})
            elif role == "assistant":
                step_loss = loss and step.get("loss") is not False
                # Mask the reasoning associated with a rejected batch, not later recovery.
                if reasoning_content and think:
                    assert isinstance(reasoning_content, str)
                    reasoning_loss = step_loss and index not in masked_reasoning
                    reasoning_message = {"role": "assistant", "content": f"<think>\n{reasoning_content}\n</think>\n",
                                         "loss": reasoning_loss and reasoning_weight > 0}
                    if reasoning_weight != 1:
                        reasoning_message["loss_scale"] = reasoning_weight if reasoning_loss else 0.0
                    messages.append(reasoning_message)
                if content:
                    messages.append({"role": "assistant", "content": content, "loss": step_loss})
                tools = step.get("tools")
                if tools:
                    call_loss = step_loss and mask_plan[index]["loss"]
                    for tc, mask in zip(tools, mask_plan[index]["calls"]):
                        name = tc["name"]
                        args = tc["arguments"]
                        if isinstance(args, str):
                            args = to_JSON(args)
                        tool_call = serialize_tool_call(name, args)
                        if mask_records is not None and not call_loss:
                            mask_records.append({**mask, "message_index": message_offset + len(messages),
                                                 "loss": False})
                        # Native Swift keeps the first call's flags when merging;
                        # every call in this batch must have the same loss.
                        messages.append({"role": "tool_call", "content": tool_call, "loss": call_loss})
            elif role == "tool":
                # content
                if content:
                    messages.append({"role": "user", "content": content})
                # tool responses
                for tr in step.get("tools") or []:
                    messages.append({"role": "tool_response", "content": _sft_tool_response_content(tr)})
        return messages

    def _is_trainable(attempt: dict) -> bool:
        """Check whether an attempt is trainable."""
        # Judge decision is true
        if not (attempt.get("judge") or {}).get("decision"):
            return False

        # Terminate reason is assistant_final or max_step
        if attempt.get("termination_reason") not in ("assistant_final", "max_step"):
            return False

        # End with valid assistant message
        return _has_supervised_final_reply(attempt.get("trajectory") or [])

    _validate_direct_sft_options(sft_options)
    rows = []
    history = []
    strict_ra = sft_schema_mode(sft_options) == "reasoning-action"
    reasoning_weight = validate_reasoning_loss_weight((sft_options or {}).get("reasoning_loss_weight", 1.0))
    for turn, phases, exportable in _training_turns(sample, require_trust=False, tool_manager=tool_manager, log=log):
        # Tools must match the toolset the turn's gold trace actually ran under
        unlocked = unlocked_envs(phases, turn, turn.get("init_state") or {})
        for task, attempts in exportable:
            tool_schemas = tool_manager.filter_tools(
                unlocked or sample["envs"], exporter_version=task_schema_exporter_version(task),
            )
            tools = json.dumps(tool_schemas, ensure_ascii=False)
            # Each trainable attempt is a SFT sample
            for attempt in attempts:
                if not _is_trainable(attempt):
                    if log is not None:
                        log.reject(sample, turn, "sft_candidate_excluded:reference:untrainable_attempt")
                    continue
                if strict_ra:
                    # Also cover direct reference conversion, which does not use eval admission.
                    problem, audit = _validate_reasoning_action_attempt(attempt, tool_schemas)
                    if problem:
                        if log is not None:
                            log.reject(sample, turn, f"sft_candidate_excluded:reference:{problem}")
                        continue
                    audit["current_message_start"] = 1 + len(history)
                call_mask_records = []
                messages = (
                    [_system_message(turn)]
                    + history
                    + _trajectory_to_swift_messages(
                        trajectory=attempt["trajectory"], mask_records=call_mask_records,
                        message_offset=1 + len(history),
                    )
                )
                if log is not None:
                    log.counts["exported"] += 1
                rows.append({"messages": messages, "tools": tools, "metadata": {
                    **_family_metadata(
                        {k: v for k, v in sample.items() if k not in {"scenarios", "turns", "tasks"}}, task,
                    ),
                    "lifecycle_id": sample.get("id"), "phase": turn.get("phase"),
                    "schema_exporter_version": task_schema_exporter_version(task),
                    "trajectory_source": "reference",
                    "sft_tool_serialization": {
                        "policy": "json-literals-v1", "backend": "ms-swift-native",
                    },
                    "sft_call_masking": {
                        "policy": "any-masked-call-masks-batch-and-reasoning-v2",
                        "granularity": "tool_call_batch_and_reasoning", "masked_calls": call_mask_records,
                    },
                }})
                if reasoning_weight != 1:
                    rows[-1]["metadata"]["reasoning_loss_weight"] = reasoning_weight
                if strict_ra:
                    audit["masked_tool_calls"] = call_mask_records
                    rows[-1]["metadata"]["sft_validation"] = audit
                    audit["context_warnings"] = [
                        {"message_index": i, "reason": issue,
                         "scope": "historical_context" if i < audit["current_message_start"] else "masked_current_action"}
                        for i, message in enumerate(messages)
                        if message["role"] == "tool_call" and message.get("loss") is False
                        if (issue := _sft_call_schema_issue(json.loads(message["content"]), tool_schemas))
                    ]

        # Add best attempt messages to history
        best_task = turn.get("best_task") or {}
        reference = best_task.get("reference")
        if isinstance(reference, dict) and reference.get("trajectory"):
            history.extend(_trajectory_to_swift_messages(
                trajectory=reference["trajectory"], think=False, loss=False,
            ))
    return rows


def convert_to_slime_data(
    samples: list, output_path, shuffle: bool = False, seed: int = 42,
    log: ExportLog | None = None,
) -> list:
    """Convert a split to slime RL rows, write them as JSONL, and return them."""
    rows, row_ids = [], set()
    for path, sample in samples:
        try:
            for row in convert_to_slime_format(sample, log=log):
                if row["id"] in row_ids:
                    raise ValueError(f"Duplicate RL row id: {row['id']}")
                row_ids.add(row["id"])
                rows.append(row)
        except Exception as e:
            raise ValueError(f"Slime conversion failed for {path}: {e}") from e

    if output_path is not None:
        _write_jsonl(Path(output_path), rows, shuffle, seed)
    return rows


def convert_to_swift_data(
    samples: list,
    output_path,
    environment_config_path: str | None = None,
    shuffle: bool = False,
    seed: int = 42,
    *, sft_options: dict | None = None, log: ExportLog | None = None,
) -> list:
    """Write and return native MS-Swift agent-format SFT JSONL rows."""
    _validate_direct_sft_options(sft_options)
    tool_manager = (
        ToolManager(str(environment_config_path), check_determinism=False)
        if environment_config_path else None
    )

    rows = []
    try:
        for path, sample in samples:
            manager = None
            try:
                manager = _sample_tool_manager(sample, tool_manager)
                options = {}
                if sft_options is not None:
                    options["sft_options"] = sft_options
                if log is not None:
                    options["log"] = log
                rows.extend(convert_to_swift_format(sample, manager, **options))
            except Exception as e:
                print(f"⚠️ SFT conversion error ({path}): {e}")
            finally:
                if tool_manager is None and manager is not None:
                    manager.shutdown()
    finally:
        if tool_manager is not None:
            tool_manager.shutdown()

    if output_path is not None:
        _write_jsonl(Path(output_path), rows, shuffle, seed)
    return rows


def print_stats(path, samples: list, rows: list) -> None:
    """Report structural and reward statistics for a converted split."""
    path = Path(path)
    n_files = len(samples)
    if not rows:
        print(f"⚠️ No rows produced from {n_files} file(s) -> {path} (empty split)")
        return

    # Conversation structure, measured on the raw samples.
    n_turns = n_tasks = n_no_gold = 0
    gold_steps = []
    for _, sample in samples:
        turns = sample_turns(sample)
        for turn in turns:
            if not selected_task_turn(sample, turn):
                continue
            n_turns += 1
            tasks = turn.get("tasks") or []
            n_tasks += len(tasks)
            for task in tasks:
                reference = task.get("reference")
                if reference:
                    gold_steps.append(_count_steps(reference.get("trajectory") or []))
                    if not _gold_tool_calls(reference.get("trajectory") or []):
                        n_no_gold += 1

    n_solvable = len(gold_steps)  # tasks that become rows
    avg_turns = n_turns / n_files if n_files else 0.0
    avg_tasks = n_tasks / n_turns if n_turns else 0.0
    avg_steps = sum(gold_steps) / n_solvable if gold_steps else 0.0
    solvable_rate = n_solvable / n_tasks if n_tasks else 0.0

    stats = (
        f"📊 Stats: {len(rows)} rows from {n_files} file(s)\n"
        f"Avg turns per data {avg_turns:.1f} | "
        f"Avg tasks per turn {avg_tasks:.1f} | "
        f"Avg steps per task {avg_steps:.1f} | "
        f"Solvable tasks {solvable_rate:.0%} ({n_solvable}/{n_tasks})"
    )

    # Reward signal, measured on slime rows (SFT rows lack these fields)
    if "label" in rows[0]:
        gold_calls = [r["label"]["ground_truth"] for r in rows]
        info = [r["metadata"] for r in rows]
        n_calls = [len(calls) for calls in gold_calls]
        graded = sum(1 for i in info if i.get("grade_fcn"))
        metrics = [i.get("metrics") or {} for i in info]
        def mean(key):
            measured = [m[key] for m in metrics if isinstance(m.get(key), (int, float))]
            return sum(measured) / len(measured) if measured else None
        def shown(value):
            return "N/A" if value is None else f"{value:.2f}"
        stats += (
            f"\n        avg gold calls {sum(n_calls) / len(rows):.1f} | "
            f"references without gold calls {n_no_gold} | "
            f"graded rows {graded} | grade reward {shown(mean('grade_score'))}"
        )

    print(stats)


def _file_sha256(path) -> str | None:
    try:
        return hashlib.sha256(Path(path).read_bytes()).hexdigest()
    except OSError:
        return None # No eligible rows, so no file


def _source_runs(samples: list) -> list:
    """The generation runs behind the loaded task folders, from their plan.json."""
    runs = set()
    for _, sample in samples:
        runs.add((sample.get("plan") or {}).get("run_id"))
    return sorted(run for run in runs if run)


def bundle_environments(rows: list, destination) -> int:
    """Bundle each named source version once at ``envs/<EnvName>_<sha256>.py``."""
    destination = Path(destination)
    sources, paths, bindings = {}, {}, []
    # Verify every path and hash before copying any file.
    for row in rows:
        envs = row["metadata"]["envs"]
        if not isinstance(envs, dict) or not envs:
            raise ValueError("Bundling requires per-sample environment paths")
        for name, binding in envs.items():
            if not isinstance(name, str) or not ENVIRONMENT_NAME.fullmatch(name):
                raise ValueError(f"Invalid bundled environment name: {name!r}")
            relative = binding["path"]
            if ".." in Path(relative).parts:
                raise ValueError(f"{relative} traverses outside the data root and cannot be bundled")
            if relative not in paths:
                try:
                    source = Path(resolve_data_path(relative)).read_bytes()
                except FileNotFoundError as exc:
                    raise MissingExportFile("bundled_environment", exc, env=name) from exc
                digest = hashlib.sha256(source).hexdigest()
                paths[relative] = digest, source
            digest, source = paths[relative]
            if digest != str(binding["sha256"]).lower():
                raise ValueError(f"Frozen environment hash mismatch: {relative}")
            filename = f"{name}_{digest}.py"
            sources[filename] = source
            bindings.append((binding, f"envs/{filename}"))
    snapshots = destination.resolve() / "envs"
    if sources and (destination / "envs").resolve() != snapshots:
        raise ValueError("Bundle destination envs/ must not be a symlink outside the dataset")
    for filename, source in sources.items():
        atomic_write(destination / "envs" / filename, source)
    # Shared rows/bindings remain valid if validation or a file write fails.
    for binding, relative in bindings:
        binding["path"] = relative
    return len(sources)


def write_manifest(path, samples: list, outputs: list, logs: dict, *, reasoning_loss_weight: float = 1.0) -> None:
    """Each file with its rows and hash, the filter counts, the dropped phases, and the runs behind them."""
    from src.utils.provenance import run_record, utc_now

    record = run_record()
    first = next(iter(logs.values()), None)
    manifest = {
        "created_at": utc_now(),
        "exporter": {key: record[key] for key in ("commit", "dirty_files", "diff_sha256")},
        "source_runs": _source_runs(samples),
        "samples_loaded": len(samples),
        "files": {str(file): {"kind": kind, "split": split, "rows": len(rows), "sha256": _file_sha256(file)}
                  for kind, split, file, rows in outputs},
        "filters": {kind: dict(sorted(log.counts.items())) for kind, log in logs.items()},
        "excluded": first.excluded if first else [], # Retained for older manifest readers.
        "excluded_by_format": {kind: log.excluded for kind, log in logs.items()},
        "reasoning_loss_weight": validate_reasoning_loss_weight(reasoning_loss_weight),
        "source_exclusions": sorted(first.source_exclusions) if first else [],
    }
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
    print(f"✅ Manifest ({len(manifest['excluded'])} excluded phases) -> {path}")


def parse_args():
    parser = argparse.ArgumentParser(description="Process raw data samples into training samples.")
    parser.add_argument("--raw_data_folder", type=str, nargs="+", default=["tasks"])
    parser.add_argument("--slime_output_train_path", type=str, default=None)
    parser.add_argument("--slime_output_val_path", type=str, default=None)
    parser.add_argument("--swift_sft_output_path", type=str, default=None,
                        help="Native MS-Swift agent-format SFT JSONL (Swift 4.6.2, no plugin).")
    parser.add_argument(
        "--environment_config_path",
        type=str,
        default=None,
        help=(
            "Environment registry override for SFT only. RL always uses each task's frozen envs/."
        ),
    )
    parser.add_argument("--bundle_envs", action="store_true", default=False,
                        help="Copy the frozen environment files named by RL rows next to the outputs.")
    parser.add_argument("--manifest_path", type=str, default=None,
                        help="Where to write manifest.json; default: next to the first output file.")
    parser.add_argument("--source_exclusions_path", type=str, default=None,
                        help="Source-bound quarantine JSON (sources[].grade_fcn_sha256) for RL only.")
    parser.add_argument("--reasoning_loss_weight", "--reasoning-loss-weight", type=float, default=1.0,
                        help="SFT reasoning weight; zero masks reasoning, without changing source admission or text.")
    parser.add_argument("--train_val_split_ratio", type=float, default=1.0,
                        help="Fraction of lifecycles used for training; default: all training.")
    parser.add_argument("--shuffle", action="store_true", default=False, help="Shuffle the rows of each written file.")
    parser.add_argument("--seed", type=int, default=42)
    args = parser.parse_args()
    try:
        args.reasoning_loss_weight = validate_reasoning_loss_weight(args.reasoning_loss_weight)
    except ValueError as exc:
        parser.error(str(exc))
    return args


def main():
    args = parse_args()
    if args.slime_output_val_path and not args.slime_output_train_path:
        raise ValueError("--slime_output_val_path requires --slime_output_train_path")
    destinations = [Path(path).resolve() for path in (
        args.slime_output_train_path, args.slime_output_val_path, args.swift_sft_output_path,
    ) if path]
    manifest_path = args.manifest_path or (destinations[0].parent / "manifest.json" if destinations else None)
    if destinations:
        destinations.append(Path(manifest_path).resolve())
        if len(destinations) != len(set(destinations)):
            raise ValueError("Dataset and manifest output paths must be distinct")

    if args.slime_output_train_path:
        if not args.slime_output_val_path and args.train_val_split_ratio != 1.0:
            raise ValueError("A held-out split requires --slime_output_val_path; use ratio 1 for all training")
        if args.slime_output_val_path and args.train_val_split_ratio == 1.0:
            raise ValueError("--slime_output_val_path needs --train_val_split_ratio below 1; ratio 1 leaves it empty")

    samples = load_raw_data(args.raw_data_folder)
    print(f"✅ Load {len(samples)} raw data samples.")
    if not samples:
        # A missing or mistyped root must not delete the previous export.
        raise ValueError(f"No task folders or samples found in {args.raw_data_folder}; existing exports are unchanged")

    outputs, logs = [], {}
    if args.slime_output_train_path:
        train, val = split_raw_data(samples, args.train_val_split_ratio)
        slime_kwargs = {"shuffle": args.shuffle, "seed": args.seed}
        logs["slime"] = slime_kwargs["log"] = ExportLog.from_source_exclusions(args.source_exclusions_path)
        train_rows = convert_to_slime_data(train, None, **slime_kwargs)
        outputs.append(("slime", "train", args.slime_output_train_path, train_rows))
        print_stats(args.slime_output_train_path, train, train_rows)
        if args.slime_output_val_path:
            val_rows = convert_to_slime_data(val, None, **slime_kwargs)
            outputs.append(("slime", "val", args.slime_output_val_path, val_rows))
            print_stats(args.slime_output_val_path, val, val_rows)

    if args.swift_sft_output_path:
        sft_log = logs["sft"] = ExportLog()
        sft_options = {"reasoning_loss_weight": args.reasoning_loss_weight}
        swift_rows = convert_to_swift_data(
            samples, args.swift_sft_output_path, args.environment_config_path,
            shuffle=args.shuffle, seed=args.seed, sft_options=sft_options, log=sft_log,
        )
        print_stats(args.swift_sft_output_path, samples, swift_rows)
        outputs.append(("sft", "all", args.swift_sft_output_path, swift_rows))

    if outputs:
        # Bundle beside the JSONLs; a custom manifest path does not move the data root.
        if args.bundle_envs:
            rl_outputs = [(Path(path).resolve().parent, rows) for kind, _, path, rows in outputs if kind == "slime"]
            roots = {root for root, _ in rl_outputs}
            if len(roots) > 1:
                raise ValueError("Bundled RL train and validation files must share the same directory")
            if roots:
                bundle_root = roots.pop()
                count = bundle_environments([row for _, rows in rl_outputs for row in rows], bundle_root)
                print(f"✅ Bundled {count} frozen environment file(s) -> {bundle_root}")
        for kind, _, path, rows in outputs:
            if kind == "slime":
                _write_jsonl(Path(path), rows, args.shuffle, args.seed)
        write_manifest(manifest_path, samples, outputs, logs, reasoning_loss_weight=args.reasoning_loss_weight)


if __name__ == "__main__":
    main()
