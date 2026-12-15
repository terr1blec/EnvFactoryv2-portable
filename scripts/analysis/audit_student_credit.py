"""Audit archived local calibration generations, never request new samples.

Verify immutable inputs, original engine token IDs, public observations, final
world and original selected grade. Emit receipts only, not prompts or answers.
"""
from __future__ import annotations

import argparse
import asyncio
from collections import Counter
from copy import copy, deepcopy
import hashlib
import json
import math
import os
from pathlib import Path
import statistics
import subprocess
import time

from scripts.analysis.replay_teacher_credit import checked_tools, execute_frozen_calls
from scripts.analysis.sft_coverage import rows
from src.rewards.grade_runtime import GRADE_TIMEOUT, compile_grade_fcn
from src.rewards.step_credit import in_worker, mentioned_ids
from src.rollout.slime.format_mask import align_token_spans, locate_tool_call_token_spans
from src.rollout.slime.local_feedback import FEEDBACK_SPANS, call_feedback_weights, feedback_settings
from src.rollout.slime.step_feedback import MAX_RELATIVE_L1, evidence_tilt, step_health, supported_spans
from src.tools.tool_manager import get_snapshot_tool_manager
from src.tools.tool_parser import Qwen35ToolParser
from src.utils.hashing import sha256_json
from src.utils.qwen_tool_serialization import loads_strict, visible_final
from src.utils.tool_result import is_error_tool_response
from src.utils.trajectory import FINAL_REPLY, normalize_trajectory


def generations(sample):
    n = sample["response_length"]
    mask = sample["loss_mask"]
    if len(mask) != n or not 0 < n <= len(sample["tokens"]) or not set(mask) <= {0, 1}:
        raise ValueError("Invalid response mask or length")
    ids = sample["tokens"][-n:]
    i = 0
    while i < n:
        if not mask[i]:
            i += 1
            continue
        first = i
        while i < n and mask[i]:
            i += 1
        yield first, ids[first:i]


class RecordedRuntime:
    """Serve a recorded completion only to the identical policy-visible prefix."""
    aborted = False

    def __init__(self, sample, tokenizer):
        self.sample = sample
        self.tokenizer = tokenizer
        self.turns = list(generations(sample))
        self.used = 0
        self.error = None

    def stop(self, reason):
        # The rollout distinguishes a host assertion from a model/tool error.
        self.error = reason
        raise AssertionError(reason)

    async def post(self, url, payload, headers=None):
        if self.used >= len(self.turns):
            self.stop("extra_turn")
        offset, ids = self.turns[self.used]
        n = len(self.sample["tokens"]) - self.sample["response_length"] + offset
        if payload["input_ids"] != self.sample["tokens"][:n]:
            self.stop("prefix_changed" if self.used else "prompt_changed")
        if len(ids) > payload["sampling_params"]["max_new_tokens"]:
            self.stop("budget_changed")
        probs = self.sample["rollout_log_probs"][offset:offset + len(ids)]
        self.used += 1
        text = self.tokenizer.decode(ids, skip_special_tokens=False, clean_up_tokenization_spaces=False)
        return {"text": text, "meta_info": {
            "finish_reason": {"type": "stop"}, "completion_tokens": len(ids),
            "output_token_logprobs": [[p, t, None] for p, t in zip(probs, ids, strict=True)],
        }}


def same_feedback(left, right):
    """Compare the entire shadow/apply decision, ignoring only runtime telemetry."""
    timing = {"seconds", "queue_seconds", "worker_seconds"}
    return {k: v for k, v in left.items() if k not in timing} == {
        k: v for k, v in right.items() if k not in timing}


def call_exposure(args, events, positions, mask, metadata):
    """Count actor tokens still exposed to the terminal advantage, not gradient magnitudes."""
    if positions is None or len(positions) != len(events):
        if metadata.get("step_credit_spans"):
            raise ValueError("Step feedback requires aligned decisions")
        return None
    rejected = bytearray(len(mask))
    generated = sum(mask)
    for kind, field in FEEDBACK_SPANS.items():
        for a, b, weight, _ in call_feedback_weights(
            feedback_settings(args, kind), metadata.get(field, ()), len(mask), generated
        ):
            if weight > 0:
                rejected[a:b] = b"\x01" * (b - a)
    paid = {(a, b) for a, b, _ in metadata.get("step_credit_spans", ())}
    if not paid.issubset(map(tuple, positions)):
        raise ValueError("Step feedback does not match the executed decisions")
    counts = Counter(calls=0, failed_calls=0, call_tokens=0, failed_tokens=0,
                     unpenalized_tokens=0, unpenalized_failed_tokens=0)
    last = 0
    for event, (a, b) in zip(events, positions, strict=True):
        if not 0 <= last <= a < b <= len(mask) or not all(mask[a:b]):
            raise ValueError("Decision spans must cover distinct generated tokens")
        last = b
        if event["name"] == FINAL_REPLY:
            continue
        failed = not event["ok"] or is_error_tool_response(event["result"])
        free = b - a - sum(rejected[a:b])
        if (a, b) in paid and (failed or free != b - a):
            raise ValueError("Step credit overlaps failed or locally penalized calls")
        counts.update(calls=1, failed_calls=int(failed), call_tokens=b - a, failed_tokens=(b - a) * failed,
                      unpenalized_tokens=free, unpenalized_failed_tokens=free * failed)
    return dict(counts)


async def check_rollout(row, config, record, tokenizer, orders, *, linked=False, compare_coarse=False):
    """Compare off/shadow/apply on completed episodes. No model, router, or optimizer."""
    from slime.utils.types import Sample
    from src.eval.task_calibration import CalibrationConfig
    from src.rollout.slime.generate import generate
    from src.rollout.slime.reward import reward
    from src.tools.frozen_menu import menu_order

    source = record["sample"]
    if source["status"] != "completed":
        return {"reason": "unfinished"}
    config = CalibrationConfig(**{k: v for k, v in config.items() if k in CalibrationConfig.__dataclass_fields__})
    md = deepcopy(row["metadata"])
    tools, status = checked_tools(row, get_snapshot_tool_manager(md["envs"]), orders)
    if status == "tool_identity_mismatch":
        return {"reason": status}
    md.update(menu_order(tools))
    args = config.args()
    args.advantage_estimator, args.rewards_normalization = "grpo", True
    args.n_samples_per_prompt = max(2, config.k)
    args.reward_use_shaped, args.reward_step_weight, args.reward_step_link_share = True, .25, 0.
    # This audit compares direct vs. read links, even for archives collected with V2.
    args.reward_step_prerequisite_share = 0.
    proof = {}
    variants = [("off", 0.), ("shadow", 0.), ("apply", 0.)]
    if linked:
        variants.extend([("shadow", .15), ("apply", .15)])
    for mode, share in variants:
        args.reward_step_mode = mode
        args.reward_step_link_share = share
        prefix = "linked_" if share else ""
        runtime = RecordedRuntime(source, tokenizer)
        sample = Sample(index=record["row_index"], group_index=record["row_index"],
                        prompt=deepcopy(row["prompt"]), label=deepcopy(row["label"]), metadata=deepcopy(md))
        try:
            await generate(args, sample, config.sampling(), runtime=runtime)
        except AssertionError:
            if not runtime.error:
                raise
            return {"reason": runtime.error, "used": runtime.used, "mode": mode}
        for field in ("tokens", "loss_mask", "rollout_log_probs", "response_length"):
            if getattr(sample, field) != source[field]:
                return {"reason": field, "used": runtime.used, "mode": mode}
        if sample.status.value != source["status"] or runtime.used != len(runtime.turns) or sample.remove_sample:
            return {"reason": "termination", "used": runtime.used, "mode": mode}
        for key in ("executed_trajectory", "rollout_state"):
            after, before = sample.metadata[key], source["metadata"][key]
            if key == "executed_trajectory":
                after, before = normalize_trajectory(after), normalize_trajectory(before)
            if sha256_json(after, strict=True) != sha256_json(before, strict=True):
                return {"reason": key, "used": runtime.used, "mode": mode}
        if mode == "off" and compare_coarse:
            # Reuse a verified prefix, not a second stochastic trajectory. Use
            # the live scalar path so length deductions and clipping are real.
            baseline, clone = copy(args), deepcopy(sample)
            baseline.reward_use_shaped = False
            coarse = await reward(baseline, clone)
            if clone.remove_sample or not coarse["graded"]:
                raise ValueError("Missing paired coarse grade")
        # The reward hook consumes the private trace. Retain offsets only, never observations.
        trace = getattr(sample, "_step_trace", None)
        positions = tuple(trace.spans) if trace is not None and not trace.error else None
        del trace
        result = await reward(args, sample)
        if sample.remove_sample or not result["graded"] or result["raw_success"] != record["reward"]["raw_success"]:
            raise ValueError("Rollout grade changed")
        digest = sha256_json(result, strict=True)
        if proof.setdefault("grade_sha256", digest) != digest:
            raise ValueError("Step mode changed the terminal reward")
        if mode == "off" and compare_coarse:
            if any(result[k] != coarse[k] for k in ("coarse_reward", "shaped_reward", "raw_success", "penalty")):
                raise ValueError("Paired reward components changed")
            selected = result if dict(config.training_settings).get("reward_use_shaped", False) else coarse
            proof.update(coarse_score=coarse["score"], archive_score_matches=math.isclose(
                selected["score"], record["reward"]["score"], abs_tol=1e-7))
        credit = sample.metadata.get("step_credit")
        spans = sample.train_metadata.get("step_credit_spans")
        if (mode == "off") != (credit is None) or bool(spans) != (mode == "apply" and credit.get("active", False)):
            raise ValueError("Unexpected step metadata transport")
        if mode == "apply" and compare_coarse:
            exposure = call_exposure(args, normalize_trajectory(sample.metadata["executed_trajectory"]),
                                     positions, sample.loss_mask, sample.train_metadata)
            if proof.setdefault("call_exposure", exposure) != exposure:
                raise ValueError("Read transfer changed call exposure")
        if credit:
            proof[prefix + mode] = credit
            if mode == "apply":
                if not same_feedback(proof[prefix + "shadow"], credit):
                    return {"reason": "feedback_changed", "mode": prefix + mode}
                proof[prefix + "n_spans"] = len(spans or [])
                if share and credit["status"] == "ok" and proof["apply"]["status"] == "ok":
                    for field in ("mass", "initial", "direct_read_gain"):
                        if not math.isclose(credit[field], proof["apply"][field], abs_tol=1e-8):
                            raise ValueError("Read transfer changed conserved credit")
        proof.update(score=result["score"], used=runtime.used)
    return dict(proof, reason="exact")


class Hard10Parser(Qwen35ToolParser):
    """Diagnostic only: replay the archived boolean and integral-float spelling.

    Never accept arbitrary strings as booleans, even though the legacy parser
    mapped them to False. The parsed objects must still match the host exactly.
    """

    @staticmethod
    def _coerce(value, schema_type):
        types = set(schema_type if isinstance(schema_type, list) else [schema_type]) - {"null"}
        if types == {"boolean"} and value.strip() in {"True", "False"}:
            return value.strip() == "True"
        parsed = Qwen35ToolParser._coerce(value, schema_type)
        if types == {"number"} and type(parsed) is float and parsed.is_integer():
            return int(parsed)
        return parsed


def align(sample, events, tokenizer, tools, share, *, historical=False):
    parser = Hard10Parser() if historical else Qwen35ToolParser()
    prefix = sample["tokens"][:-sample["response_length"]]
    context = dict(known=mentioned_ids(tokenizer.decode(prefix)), actions=[], turns=[], share=share)
    spans, parsed, reply = [], [], None
    for offset, ids in generations(sample):
        text = tokenizer.decode(ids, skip_special_tokens=False, clean_up_tokenization_spaces=False)
        content = text.removesuffix(tokenizer.eos_token)
        calls = parser.extract_tool_calls(content, tools)
        if calls:
            local = locate_tool_call_token_spans(parser, tokenizer, ids, text, tools, calls, range(len(calls)))
            parsed.extend((c.name, loads_strict(c.arguments)) for c in calls)
            if context is not None:
                context["turns"].extend([len(context["actions"])] * len(calls))
                context["actions"].append(mentioned_ids(content))
        elif parser.is_tool_call_attempt(content):
            context = None
            continue
        else:
            full = "<think>" + content if "</think>" in content and "<think>" not in content else content
            reply, closed = visible_final(full)
            if not closed or not reply or events[-1]["name"] != FINAL_REPLY or events[-1]["result"] != reply:
                raise ValueError("Unaligned terminal generation")
            left = content.rfind(reply)
            local = align_token_spans(tokenizer, ids, text, [(left, left + len(reply))])
        spans.extend((a + offset, b + offset) for a, b in local)
    executed = [(e["name"], e["arguments"]) for e in events if e["name"] != FINAL_REPLY]
    if (not reply or len(spans) != len(events)
            or sha256_json(executed, strict=True) != sha256_json(parsed, strict=True)):
        raise ValueError("Parser changed an archived action")
    return spans, context


def matches_grade(report, reward, shaped):
    """Old hard10 stored only the coarse grade; current Slime stores both."""
    expected = report.shaped_reward if shaped else report.reward
    return (not report.error and report.success == bool(reward["raw_success"])
            and math.isclose(expected, reward["grade_reward"], abs_tol=1e-7)
            and all(key not in reward or math.isclose(value, reward[key], abs_tol=1e-7)
                    for key, value in (("coarse_reward", report.reward), ("shaped_reward", report.shaped_reward))))


def evaluate(row, record, tokenizer, orders, *, historical=False, shaped=False):
    sample = record["sample"]
    md, logged = row["metadata"], sample["metadata"]
    # "failure" also classifies graded policy misses. Dropping them would
    # select on the outcome and destroy the original comparison groups.
    if (record["outcome"] != "policy" or sample["remove_sample"]
            or not record["reward"]["graded"] or record["reward"]["grader_error"]):
        return {"status": "invalid_attempt"}
    if not all(md[k] == logged[k] for k in ("grade_fcn", "initial_state", "envs", "input_identity")):
        raise ValueError("Student sample does not match the frozen task")
    manager = get_snapshot_tool_manager(md["envs"])
    tools, status = checked_tools(row, manager, orders)
    if status == "tool_identity_mismatch":
        return {"status": status}
    initial, trajectory = md["initial_state"], logged["executed_trajectory"]
    events = normalize_trajectory(trajectory)
    calls = [e for e in events if e["name"] != FINAL_REPLY]
    replay = execute_frozen_calls(manager, {t["function"]["name"]: t for t in tools}, initial, calls)
    if replay["status"] != "exact":
        return replay
    actual, trace = replay["actual"], replay["trace"]
    if sha256_json(actual, strict=True) != sha256_json({**initial, **logged["rollout_state"]}, strict=True):
        return {"status": "world_mismatch"}
    grade = compile_grade_fcn(md["grade_fcn"], execution_timeout=GRADE_TIMEOUT)
    report = grade.evaluate(trajectory, initial, actual)
    if not matches_grade(report, record["reward"], shaped):
        return {"status": "grade_mismatch"}
    info = dict(status="verified", graded=True, failure=record["failure"], n_calls=len(calls),
                invalid=replay["invalid"], coarse=report.reward,
                tool_errors=sum(not e["ok"] or is_error_tool_response(e["result"]) for e in calls),
                shaped=report.shaped_reward, success=report.success, generated=sum(sample["loss_mask"]),
                term=logged["termination_reason"], completed=sample["status"] == "completed",
                constraints=len(report.failed_constraint_ids),
                collateral=report.collateral.get("passed", True), tools_sha256=sha256_json(tools))
    if sample["status"] != "completed" or trace.error:
        return dict(info, step_status=trace.error or "truncated")
    if md.get("expected_action_mode") == "readonly_reply" and any(trace.updates):
        return dict(info, step_status="readonly_effect")
    try:
        spans, links = align(sample, events, tokenizer, tools, .15, historical=historical)
    except ValueError as exc:
        return dict(info, step_status="alignment", issue=str(exc)[:80])
    train = sample["train_metadata"]
    bad = [span for field in FEEDBACK_SPANS.values() for span in train.get(field, [])]
    blocked = [i for i, (a, b) in enumerate(spans)
               if i in replay["invalid"] or any(a < y and b > x for x, y in bad)]
    # Include parse failures that never reached execution. They have no call
    # index and would otherwise disappear from a "clean" student receipt.
    stats = logged.get("rollout_stats") or {}
    info.update(aligned=len(spans), blocked=blocked, feedback_spans=len(bad),
                parse_failures=stats.get("num_parse_failures"))
    for name, ctx in (("direct", None), ("linked", links)):
        start = time.monotonic()
        try:
            result = in_worker(dict(code=md["grade_fcn"], initial=initial, final=actual, trajectory=trajectory,
                updates=trace.updates, expected=dict(coarse_reward=report.reward,
                    shaped_reward=report.shaped_reward, success=report.success,
                    grade_report_sha256=report.evidence_digest()), shaped=True, link_context=ctx,
                blocked=blocked))
        except subprocess.TimeoutExpired:
            result = {"status": "timeout"}
        info[name] = dict(status=result["status"], seconds=round(time.monotonic() - start, 5))
        info["step_status"] = info["direct"]["status"]
        if result["status"] != "ok":
            if name == "direct" and result["status"] in {"zero", "hard_gate"}:
                break
            continue
        selected = supported_spans(spans, result, train, sample["loss_mask"])
        tilt = evidence_tilt(selected, sample["response_length"], info["generated"], .25)
        magnitude = sum((b-a)*z for a, b, z in tilt) / info["generated"]
        if (not math.isfinite(magnitude) or not 0 <= magnitude <= MAX_RELATIVE_L1 + 1e-7
                or any(not 0 < z <= .25 + 1e-7 for _, _, z in tilt)):
            raise ValueError("Credit budget violated on original actor tokens")
        info[name].update(active=bool(tilt), mass=result["mass"], read_gain=result["read_gain"],
            row_splits=result["row_splits"], protected_writes=result["protected_writes"],
            final_gain=result["final_gain"], relative_l1=magnitude,
            positive=[(i, events[i]["name"], g) for i, g in enumerate(result["gains"]) if g])
    return info


def load_archive(data, run, stages):
    manifest = json.loads((run / "manifest.json").read_text())
    run_id = manifest.pop("run_identity")
    config = manifest["config"]
    dataset = data / Path(config["dataset"]).name
    if (sha256_json(manifest) != run_id or hashlib.sha256(dataset.read_bytes()).hexdigest() != config["dataset_sha256"]
            or dict(config["training_settings"])["max_tool_response_length"] != 0):
        raise ValueError("Archive or public observation contract changed")
    source = list(rows(dataset))
    if type(config["k"]) is not int or config["k"] < 1:
        raise ValueError("Invalid group size")
    if config.get("limit") is not None:
        if type(config["limit"]) is not int or config["limit"] < 1:
            raise ValueError("Invalid archive limit")
        source = source[:config["limit"]]
    if stages:
        for row in source:
            row["metadata"]["calibration_stage"] = stages[row["id"]]
    if (not source or len({r["id"] for r in source}) != len(source)
            or sha256_json(source) != manifest["dataset_identity"]):
        raise ValueError("Dataset inputs differ from archive")
    return run_id, config, source


def archive_records(run, run_id, config, source):
    from src.eval.task_calibration import AttemptRecord

    seen = set()
    for record in rows(run / "attempts.jsonl"):
        attempt = AttemptRecord(**record)
        attempt.validate(run_id, source, config["k"])
        if attempt.key in seen:
            raise ValueError("Duplicate archived repetition")
        seen.add(attempt.key)
        yield source[attempt.row_index], record


def group_report(task_ids, receipts, k, *, linked):
    """Compare both scalar choices and credit modes on *identical* complete K groups.

    Truncations and prefix mismatches count against coverage. Never center a
    smaller set of siblings or import a missing member from another run.
    """
    groups = {tid: {} for tid in task_ids}
    if not groups or len(groups) != len(task_ids) or type(k) is not int or k < 2:
        raise ValueError("Expected a unique, nonempty probe and K >= 2")
    reasons, counts = Counter(), Counter()
    exposure = Counter()
    modes = ("direct", "linked") if linked else ("direct",)
    statuses = {mode: Counter() for mode in modes}
    run = None
    for r in receipts:
        tid, i = r["task_id"], r["rep"]
        if run is None:
            run = r["run_id"]
        if (not run or r["run_id"] != run or tid not in groups or type(i) is not int
                or not 0 <= i < k or i in groups[tid] or r["parser"] != "schema-v2"):
            raise ValueError("Unpaired or duplicate student receipt")
        reason = r["rollout"]["reason"] if r["status"] == "verified" else r["status"]
        if reason == "exact" and not r["rollout"]["archive_score_matches"]:
            reason = "archive_score_changed"
        reasons[reason] += 1
        groups[tid][i] = r if reason == "exact" else None
    for members in groups.values():
        if len(members) != k or None in members.values():
            continue
        rows_in_group = [members[i] for i in range(k)]
        proofs = [r["rollout"] for r in rows_in_group]
        coarse, shaped = [[p[name] for p in proofs] for name in ("coarse_score", "score")]
        if (not all(math.isfinite(x) for x in coarse + shaped)
                or not all(r["completed"] and type(r["generated"]) is int and r["generated"] > 0
                           for r in rows_in_group)):
            raise ValueError("Invalid exact student group")
        prior = statistics.pstdev(coarse) > 1e-6
        active = statistics.pstdev(shaped) > 1e-6
        counts["exact_groups"] += 1
        counts["generated"] += sum(r["generated"] for r in rows_in_group)
        counts["coarse_nonflat"] += prior
        counts["shaped_nonflat"] += active
        counts["gained_nonflat"] += active and not prior
        counts["lost_nonflat"] += prior and not active
        counts["all_miss_nonflat"] += active and not any(r["success"] for r in rows_in_group)
        # A missing span is not a zero-error attempt. Never re-center a subset.
        if all(p.get("call_exposure") is not None for p in proofs):
            exposure["aligned_groups"] += 1
            for p in proofs:
                exposure.update(p["call_exposure"])
            for label, scores, nonflat in (("coarse", coarse, prior), ("shaped", shaped, active)):
                center = statistics.fmean(scores)
                for score, p in zip(scores, proofs, strict=True):
                    positive = nonflat and score > center + 1e-8
                    exposure[label + "_positive_samples"] += positive
                    for kind, key in (("call", "unpenalized_tokens"), ("failed", "unpenalized_failed_tokens")):
                        n_tokens = p["call_exposure"][key] if positive else 0
                        exposure[f"{label}_positive_{kind}_tokens"] += n_tokens
                        exposure[f"{label}_positive_{kind}_mass"] += n_tokens * (score - center)
        mean = statistics.fmean(shaped)
        for mode in modes:
            key = "linked_apply" if mode == "linked" else "apply"
            outcomes = [p[key] for p in proofs]
            statuses[mode].update(x["status"] for x in outcomes)
            affected = [(x, s) for x, s in zip(outcomes, shaped, strict=True)
                        if active and x.get("active") and abs(s - mean) > 1e-8]
            counts[mode + "_supported_groups"] += bool(affected)
            counts[mode + "_boosted_samples"] += sum(s > mean for _, s in affected)
            counts[mode + "_protected_samples"] += sum(s < mean for _, s in affected)
            if mode == "linked":
                counts["read_transfer_groups"] += any(x.get("link_gain", 0) > 0 for x, _ in affected)
    n = len(groups)
    attempted = sum(reasons.values())
    return dict(planned_groups=n, k=k, attempted=attempted, missing=n * k - attempted,
                excluded_groups=n - counts["exact_groups"], reasons=dict(reasons),
                exact=dict(counts) if counts else None,
                call_exposure=dict(exposure) if exposure else None,
                health_on_exact={m: step_health(s) for m, s in statuses.items()})


def planned_coverage(plans, seen, reports):
    """Continuation runs can repeat planned tasks but never an actual attempt."""
    slots = {(tid, i) for tid, (_, k) in plans.items() for i in range(k)}
    if not seen <= slots or sum(r["attempted"] for r in reports) != len(seen):
        raise ValueError("Coverage does not match archived slots")
    exact = sum((r["exact"] or {}).get("exact_groups", 0) for r in reports)
    return dict(unique_tasks=len(plans), duplicate_plans=sum(r["planned_groups"] for r in reports) - len(plans),
                attempted=len(seen), missing_unique_slots=len(slots - seen), exact_within_run=exact)


def main():
    from transformers import AutoTokenizer
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("runs", nargs="+", type=Path)
    parser.add_argument("--data", type=Path, required=True)
    parser.add_argument("--stages", type=Path)
    parser.add_argument("--orders", type=Path)
    parser.add_argument("--check-rollout", action="store_true",
                        help="Additionally replay every exact input prefix through Slime off/shadow/apply on CPU")
    parser.add_argument("--check-linked", action="store_true",
                        help="Include share=.15 shadow/apply and check conservation on the same prefixes")
    parser.add_argument("--group-report", type=Path,
                        help="Paired coarse/shaped scores and actor support by run, only exact K groups")
    parser.add_argument("--hard10-historical", action="store_true",
                        help="Reproduce the historical calibration only, never use as a schema-v2 receipt")
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    if args.check_rollout and args.hard10_historical:
        parser.error("The actual rollout always uses schema-v2, never the historical parser")
    if (args.check_linked or args.group_report) and not args.check_rollout:
        parser.error("--check-linked and --group-report require --check-rollout")
    if args.group_report and (args.group_report.exists() or args.group_report.resolve() == args.out.resolve()):
        parser.error("Supply a separate new --group-report path")
    stages = json.loads(args.stages.read_text()) if args.stages else {}
    orders = json.loads(args.orders.read_text()) if args.orders else None
    os.environ["TOOLAGENT_ROOT"] = str(args.data.resolve())
    tokenizer, seen = None, set()
    plans, summaries = {}, []
    with args.out.open("x") as out:
        for run in args.runs:
            run_id, config, source = load_archive(args.data, run, stages)
            if args.group_report:
                for row in source:
                    binding = (sha256_json(row, strict=True), config["k"])
                    if config["k"] < 2 or plans.setdefault(row["id"], binding) != binding:
                        raise ValueError("Require K >= 2 and identical inputs for repeated probe tasks")
            group_receipts = []
            for row, record in archive_records(run, run_id, config, source):
                if tokenizer is None:
                    root = Path(config["model"])
                    paths = sorted(p for p in root.rglob("*") if p.is_file())
                    files = [(str(p.relative_to(root)), p.stat().st_size, p.stat().st_mtime_ns) for p in paths]
                    model_id = hashlib.sha256(json.dumps(files).encode()).hexdigest()
                    tokenizer = AutoTokenizer.from_pretrained(str(root), local_files_only=True)
                key = row["id"], record["repetition"]
                if key in seen or model_id != config["model_identity"]:
                    raise ValueError("Duplicate student attempt or wrong archived checkpoint identity")
                seen.add(key)
                shaped = dict(config["training_settings"]).get("reward_use_shaped", False)
                if type(shaped) is not bool:
                    raise ValueError("Invalid archived grading mode")
                receipt = evaluate(row, record, tokenizer, orders, historical=args.hard10_historical, shaped=shaped)
                if args.check_rollout and receipt["status"] == "verified":
                    receipt["rollout"] = asyncio.run(check_rollout(
                        row, config, record, tokenizer, orders, linked=args.check_linked,
                        compare_coarse=bool(args.group_report)))
                receipt["parser"] = "hard10-historical" if args.hard10_historical else "schema-v2"
                receipt.update(task_id=key[0], rep=key[1], model_sha256=model_id, run_id=record["run_identity"],
                               input_sha256=row["metadata"]["input_identity"]["digest"],
                               grade_fcn_sha256=row["metadata"]["grade_fcn_sha256"])
                out.write(json.dumps(receipt, allow_nan=False) + "\n")
                if args.group_report:
                    group_receipts.append(receipt)
                print(key[0][:8], key[1], receipt["status"], receipt.get("step_status", "-"), flush=True)
            if args.group_report:
                report = group_report([r["id"] for r in source], group_receipts, config["k"], linked=args.check_linked)
                summaries.append(dict(run_id=run_id, source_protocol=config.get("protocol"), **report))
    if args.group_report:
        from src.eval.task_calibration import PROTOCOL, calibration_sources
        from src.utils.hashing import sha256_file
        coverage = planned_coverage(plans, seen, summaries)
        with args.group_report.open("x") as out:
            json.dump(dict(protocol=PROTOCOL, replay_sources=calibration_sources(), audit=sha256_file(Path(__file__)),
                           receipts=sha256_file(args.out), coverage=coverage, runs=summaries),
                      out, indent=2, allow_nan=False)


if __name__ == "__main__":
    main()
