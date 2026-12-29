"""Immutable pending-qualification snapshots, never qualification receipts."""
import asyncio
from copy import copy, deepcopy
from dataclasses import asdict

from src.gen.grade_gen import evidence
from src.gen.grade_gen.bindings import bound_evidence
from src.gen.grade_gen.grade import compile_grade_fcn, validate_grade_implementation
from src.gen.grade_gen.state import BOUND_POLICY_VERSION, QUALIFICATION_POLICY_VERSION, validate_contrast_unique
from src.gen.query_gen.query import load_turn
from src.tools.tool_schema import SCHEMA_EXPORTER_VERSION
from src.utils.hashing import sha256_json, sha256_text
from src.utils.telemetry import error_category


def reviewed_task(turn, task):
    """Binding-only repairs inherit the original blind rollout without duplicating its state."""
    while repair := task.construction.get("contract_repair"):
        task = next(t for t in turn.tasks
                    if t.candidate_index == repair["parent"] and t.candidate_index < task.candidate_index)
    return task


def qualified_receipt(task):
    candidate = asdict(task)
    construction = candidate["construction"]
    source_hash = sha256_text(candidate["grade_fcn"])
    final = [case for case in construction.get("audit_cases", []) if case.get("audit_grade_fcn_sha256") == source_hash]
    if not final:
        raise ValueError("No admitted independent Audit case tested the final grader")
    # An advisory coverage signal, not a demand to fabricate an alternate legal solution.
    reference = candidate["reference"]
    positives = []
    for case in [*construction.get("cases", []), *final]:
        if case.get("judge_decision") is not True or case.get("request_satisfied") is not True or case.get("error"):
            continue
        # GradeGen narrows trials to evidence environments, while the saved reference
        # includes the entire lifecycle. Missing inactive environments are not a variation.
        compared = {env: reference["final_state"][env] for env in case["final_state"] if env in reference["final_state"]}
        try:
            validate_contrast_unique(case, [{**reference, "final_state": compared}])
        except ValueError:
            continue
        positives.append(case["id"])
    candidate.update(grade_trustworthy=True, grade_status="successful")
    receipt = construction["qualification"] = {
        "status": "qualified",
        "policy_version": (BOUND_POLICY_VERSION if bound_evidence(construction.get("evidence", {}))
                           else QUALIFICATION_POLICY_VERSION),
        "input_sha256": construction["input_identity"]["digest"],
        "contract_sha256": sha256_json(candidate["spec"]),
        "evidence_sha256": evidence.qualification_evidence_digest(candidate),
        "grade_spec_sha256": sha256_json(candidate["grade_spec"]),
        "grade_fcn_sha256": source_hash,
        "final_audit_polarity": {"pass": sum(c.get("judge_decision") is True for c in final),
                                 "fail": sum(c.get("judge_decision") is False for c in final)},
        "distinct_positive_cases": positives,
    }
    if problem := evidence.qualification_problem(candidate):
        raise ValueError(f"Invalid qualification receipt: {problem}")
    return receipt


def provenance(gen, context, task):
    return {
        "world_sha256": sha256_json(context.current_turn.init_state),
        "input_identity": evidence.input_identity(gen, context, task),
        "request_sha256": sha256_text(task.query),
        "tool_calls_sha256": sha256_json(task.construction["tool_calls"]),
        "evidence_sha256": sha256_json(task.construction["evidence"]),
        "schema_exporter_version": task.construction["schema_exporter_version"],
        "blind_collision_samples": gen.config.blind_collision_samples,
        "difficulty_tier": gen.config.difficulty_tier,
        "phase_sha256": sha256_json(asdict(context.current_scenario.pending_phases[0])),
    }


def snapshot(gen, context, task, stage, draft=None):
    turn = asdict(context.current_turn)
    metadata = {
        "version": 1, "id": context.id, "stage": stage,
        "candidate": task.candidate_index, "turn_sha256": sha256_json(turn),
        **provenance(gen, context, task),
    }
    if stage != "contract_accepted":
        metadata["contrast_sha256"] = sha256_json([metadata["input_identity"], task.construction["cases"]])
    if stage == "grade_ready":
        metadata.update(draft=draft, code_sha256=sha256_text(draft["source"]))
    return {"metadata": metadata, "sha256": sha256_json(metadata), "turn": turn}


def restore(gen, context, metadata, turn):
    """Verify against the replayed lifecycle, not the opening claimed by the pending turn."""
    data = metadata["metadata"]
    if (metadata["sha256"] != sha256_json(data) or data["version"] != 1
            or data["id"] != context.id or data["turn_sha256"] != sha256_json(turn)):
        raise ValueError("pending turn or metadata checksum mismatch")
    loaded = load_turn(deepcopy(turn))
    phase = context.current_scenario.pending_phases[0]
    if loaded.init_state != context.current_scenario.final_state or loaded.start_time != context.current_scenario.end_time:
        raise ValueError("pending opening differs from replayed lifecycle")
    task = next(t for t in loaded.tasks if t.candidate_index == data["candidate"])
    if (not task.solvable or task.reference.termination_reason != "assistant_final"
            or not task.spec or task.covered != [phase.id] or task.grade_trustworthy
            or task.construction.get("qualification", {}).get("status") == "qualified"
            or data["stage"] not in {"contract_accepted", "contrast_ready", "grade_ready"}
            or data["schema_exporter_version"] != SCHEMA_EXPORTER_VERSION):
        raise ValueError("not a pending accepted contract")
    judges = task.construction["judges"]
    if (judges["forward"]["decision"] is not True or judges["backward"]["decision"] is not True
            or judges["review"]["accepted"] is not True):
        raise ValueError("pending contract lacks accepted judge evidence")
    # A binding-only repair inherits the preceding judged request and reference.
    # Its original blind report lives on the ancestor, not on the repair attempt.
    if gen.config.blind_collision_samples:
        reviewed = reviewed_task(loaded, task)
        report = reviewed.construction["blind_collision"]
        if (report["num_samples"] != gen.config.blind_collision_samples
                or report["observability_warning"] is not False or report["ambiguities"]):
            raise ValueError("pending contract lacks accepted blind evidence")
    probe = copy(context)
    probe.current_turn = loaded
    if any(data[key] != value for key, value in provenance(gen, probe, task).items()):
        raise ValueError("pending contract provenance changed")
    if data["stage"] != "contract_accepted":
        cases = task.construction["cases"]
        if (not isinstance(cases, list) or task.construction["input_identity"] != data["input_identity"]
                or data["contrast_sha256"] != sha256_json([data["input_identity"], cases])):
            raise ValueError("pending contrast evidence changed")
    if data["stage"] == "grade_ready":
        draft = data["draft"]
        if not draft["source"].strip() or data["code_sha256"] != sha256_text(draft["source"]):
            raise ValueError("pending grader source changed")
        if (any(not isinstance(draft[key], list) for key in
                ("trials", "audit_trials", "audit_rejections", "adjudicated", "confirmed"))
                or len(draft["trials"]) != len(cases) + 1 or draft["trials"][0]["id"] != "reference"
                or type(draft["repairs"]) is not int or not 0 <= draft["repairs"] <= gen.grade_gen.config.max_repairs
                or type(draft["audit_budget"]) is not int or draft["audit_budget"] < 1):
            raise ValueError("incomplete pending grader regressions")
    context.current_turn = loaded
    context.qualification_checkpoint = {**metadata, "turn": turn}


async def generate_grader(gen, context, task, draft, save_draft):
    # Scope the stage hooks to this invocation, not the shared family generator.
    # GradeGen owns compilation, trial evaluation, Audit, repairs and admission.
    scoped = copy(gen)
    grader = scoped.grade_gen = copy(gen.grade_gen)
    grader.config = copy(grader.config)
    implement = grader._implement_grade
    audit = grader._audit_grade
    repairs = draft["repairs"] if draft else 0
    grader.config.max_repairs -= repairs

    def save(ctx, source):
        save_draft({
            "source": source, "repairs": repairs, "audit_budget": ctx.audit_budget,
            "trials": deepcopy(ctx.trials), "audit_trials": deepcopy(ctx.audit_trials),
            "audit_rejections": deepcopy(ctx.audit_rejections),
            "adjudicated": sorted(ctx.adjudicated_trial_ids),
            "confirmed": [list(item) for item in sorted(ctx.confirmed_label_disputes)],
        })

    async def implement_or_restore(grade_context, **kwargs):
        nonlocal repairs
        minimum = getattr(grader.config, "min_final_audit_cases", 1)
        if kwargs.get("feedback") is not None:
            # The previous code failed. Keep every counterexample, including if
            # the implementation repair itself is interrupted.
            save(grade_context, grade_context.grade_fcn)
            code = await implement(grade_context, **kwargs)
            repairs += 1
            grade_context.audit_budget = max(grade_context.audit_budget,
                len(grade_context.audit_trials) + len(grade_context.audit_rejections) + minimum)
        elif draft is not None:
            source = draft["source"]
            compiled = compile_grade_fcn(source, execution_timeout=10.0)
            validate_grade_implementation(grade_context.grade_spec, compiled)
            for key in ("trials", "audit_trials", "audit_rejections", "audit_budget"):
                setattr(grade_context, key, deepcopy(draft[key]))
            grade_context.adjudicated_trial_ids = set(draft["adjudicated"])
            grade_context.confirmed_label_disputes = set(map(tuple, draft["confirmed"]))
            # Historical Audit cases remain scored regressions, never proof
            # that the restored source passed this run's independent Audit.
            for case in grade_context.audit_trials:
                if "audit_grade_fcn_sha256" in case:
                    case["prior_audit_grade_fcn_sha256"] = case.pop("audit_grade_fcn_sha256")
            grade_context.audit_budget = max(grade_context.audit_budget,
                len(grade_context.audit_trials) + len(grade_context.audit_rejections) + minimum)
            return source
        else:
            code = await implement(grade_context, **kwargs)
        save(grade_context, code)
        return code

    async def audit_and_checkpoint(grade_context, *args, **kwargs):
        try:
            await audit(grade_context, *args, **kwargs)
        except (asyncio.CancelledError, Exception) as exc:
            if isinstance(exc, asyncio.CancelledError) or error_category(exc) == "timeout":
                save(grade_context, grade_context.grade_fcn)
            raise

    grader._implement_grade = implement_or_restore
    grader._audit_grade = audit_and_checkpoint
    await evidence.generate_grader(scoped, context, task)
