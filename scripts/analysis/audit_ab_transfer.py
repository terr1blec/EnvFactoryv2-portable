"""Read saved limited_zapier receipts. Optional local Gmail lookup replay, never a regrade.

Run in the project root: python -m scripts.analysis.audit_ab_transfer RUN_DIR
With --replay, use the pinned AutomationBench venv and checkout on PYTHONPATH.
"""

import argparse
from array import array
from collections import Counter, defaultdict
import json
import math
from pathlib import Path
import random

from scripts.analysis.tool_turns import summarize as turn_counts
from scripts.eval.run_automationbench_sglang import PIN, attempts, read, verified
from src.utils.hashing import sha256_file, sha256_json


SLICE_ERROR = "slice indices must be integers or None or have an __index__ method"
LOOKUPS = {"gmail_find_email", "gmail_list_emails"}
SHEETS = {"google_sheets_get_spreadsheet_by_id", "google_sheets_find_worksheet"}


def chat_events(path):
    log = path / "model-http.jsonl"
    if log.exists():
        with log.open() as f:
            for line in f:
                try:
                    event = json.loads(line)
                except ValueError:
                    yield None
                    continue
                if event.get("path", "/chat/completions").rstrip("/").endswith("/chat/completions"):
                    yield event


def repetition_evidence(ids):
    """Repeated 32-token endpoints inside one turn. No overlap across calls.

    The alarm is a retrospective diagnostic, not a rollout stop condition.
    Only signal after two adjacent 512-token blocks are each >=90% repeated.
    """
    tokens = array("I", ids)
    data, size = tokens.tobytes(), tokens.itemsize
    seen = set()
    hits = block = streak = 0
    alarm = None
    for end in range(32, len(ids) + 1):
        window = data[(end - 32) * size:end * size]
        if window in seen:
            hits += 1
            block += 1
        else:
            seen.add(window)
        if end % 512 == 0:
            streak = streak + 1 if block * 10 >= 512 * 9 else 0
            if end >= 2048 and streak >= 2 and alarm is None:
                alarm = end
            block = 0
    return hits, alarm


def reasoning_receipt(events, row, tokenizer, *, check_tokenizer=None):
    """Measure only turns that agree with the independent HTTP receipt."""
    if row is None:
        return dict(timeout=1)
    messages = [m for m in row["messages"] if m["role"] == "assistant"]
    if not messages or len(events) != len(messages) or row["num_model_calls"] != len(messages):
        return dict(unaligned=1)
    turns = []
    for event, msg in zip(events, messages, strict=True):
        content = msg.get("reasoning_content") or ""
        if (not event or event.get("status_code") != 200 or not isinstance(content, str)
                or event.get("reasoning_chars") != len(content)
                or event.get("tool_calls") != len(msg.get("tool_calls") or [])
                or type(event.get("completion_tokens")) is not int or event["completion_tokens"] < 0):
            return dict(unaligned=1)
        calls = msg.get("tool_calls") or []
        visible_bytes = len((msg.get("content") or "").encode()) + sum(len(c.encode()) for c in calls)
        turns.append((content, event["finish_reason"] == "length", event["completion_tokens"],
                      bool(calls), visible_bytes))
    counts = Counter(aligned_tasks=1, aligned_passed=int(row["passed"]), turns=len(turns))
    # The next prompt also contains tool observations. A small increment
    # despite them is a discrepancy, not a measurement of discarded IDs.
    for event, following in zip(events, events[1:]):
        before, after = event.get("prompt_tokens"), following.get("prompt_tokens")
        if (event["finish_reason"] == "length" and event.get("tool_calls")
                and type(before) is int and type(after) is int and min(before, after) >= 0
                and event["completion_tokens"] >= 16384):
            delta = after - before
            counts.update(capped_with_next=1, next_prompt_smaller=int(delta < 0),
                          next_prompt_small_increment=int(0 <= delta * 4 < event["completion_tokens"]),
                          next_prompt_large_increment=int(delta * 4 >= event["completion_tokens"] * 3))
    for text, capped, tokens, has_calls, visible_bytes in turns:
        # Tokenizing the parsed reasoning field alone is an estimate: the
        # original generation IDs, whitespace and boundary markers are absent.
        ids = tokenizer.encode(text, add_special_tokens=False).ids
        if check_tokenizer is not None and ids != check_tokenizer.encode(text, add_special_tokens=False).ids:
            raise ValueError("Control and treatment tokenize an observed reasoning turn differently")
        hits, alarm = repetition_evidence(ids)
        counts.update(aligned_output=tokens, reasoning=len(ids), repeated32=hits,
                      reencoded_over_output=int(len(ids) > tokens))
        if capped:
            counts.update(length_turns=1, length_output=tokens, length_reasoning=len(ids),
                          length_repeated32=hits, length_with_calls=int(has_calls))
            # A discrepancy, not missing-token arithmetic. The response
            # serializer retains structured arguments, not the original XML.
            if tokens >= 16384 and has_calls and (visible_bytes + len(text.encode())) * 4 < tokens:
                counts.update(short_payload_at_cap=1, short_payload_output=tokens)
        if alarm is not None:
            counts.update(alarms=1, capped_alarms=int(capped), post_alarm_reasoning=len(ids) - alarm)
    if counts["alarms"]:
        counts.update(alarm_tasks=1, alarm_passed=int(row["passed"]))
    if counts["length_turns"]:
        counts.update(length_tasks=1, length_passed=int(row["passed"]),
                      length_tasks_with_alarm=int(bool(counts["alarms"])))
    return counts


def join_decode_counts(events, pending, counts):
    """Account for usage discrepancies without retaining generation content."""
    for event in events:
        if not event or event.get("status_code") != 200:
            continue
        raw = pending.pop(event.get("decode_sha256"), None)
        if not raw:
            raise ValueError("Missing or reused server decode receipt")
        tokens = event.get("completion_tokens")
        if type(tokens) is not int or tokens != raw["completion_tokens"]:
            raise ValueError("Server/HTTP completion usage disagrees")
        counts["joined"] += 1
        if raw["output_ids_count"] != tokens:
            counts["unverified_id_count"] += 1
        if event["finish_reason"] != "length":
            continue
        counts.update(length=1, length_output=tokens, length_bytes=raw["raw_bytes"])
        if raw["output_ids_count"] != tokens:
            counts["length_unverified_id_count"] += 1
        elif raw["raw_bytes"] * 4 < tokens:
            counts["length_short_before_parse"] += 1
        elif not raw["closes"]:
            counts["length_no_close"] += 1
        elif raw["suffix_opens"]:
            counts["length_more_opens"] += 1
        elif raw["suffix_bytes"] * 2 >= raw["raw_bytes"]:
            counts["length_majority_suffix"] += 1
            counts["suffix_whitespace_only"] += not raw["suffix_trimmed_bytes"]
        else:
            counts["length_other"] += 1
        if raw["distinct_last_512"] is not None and tokens >= 512:
            counts["length_last_512_at_most_8_ids"] += raw["distinct_last_512"] <= 8


def paired_reasoning(pairs):
    """Separate changes in turn count and mean reasoning length on the same tasks."""
    aligned = [(a, b) for a, b in pairs if a.get("aligned_tasks") and b.get("aligned_tasks")]
    # Conditioning on two realized generations is descriptive, not a
    # randomized comparison. Include the full matched slice alongside it.
    clean = [(a, b) for a, b in aligned if not a.get("length_turns") and not b.get("length_turns")]

    def aggregate(values):
        result = {"tasks": len(values)}
        for i, name in enumerate(("control", "treatment")):
            total = Counter()
            for pair in values:
                total.update(pair[i])
            result[name] = {k: total[k] for k in ("aligned_passed", "aligned_output", "turns", "reasoning",
                                                   "length_output", "short_payload_output", "repeated32")}
        return result

    return dict(matched=aggregate(aligned), neither_capped=aggregate(clean))


def sheet_provenance(messages):
    """Only count strings from public messages, never inspect answer keys or initial state.

    Sheet lookup errors echo guesses. Do not treat these or another action in
    the same turn as a discovery. A text match alone does not prove causality.
    """
    public, observations, previous = [], [], set()
    counts = Counter()
    for msg in messages:
        if msg["role"] in ("system", "user"):
            public.append(msg.get("content") or "")
        elif msg["role"] == "tool":
            try:
                result = json.loads(msg["content"])
            except (ValueError, TypeError):
                continue
            if isinstance(result, dict) and not result.get("error") and result.get("success") is not False:
                observations.append(msg["content"])
        elif msg["role"] == "assistant":
            batch, looked_up = set(), 0
            for raw in msg.get("tool_calls") or []:
                call = json.loads(raw)
                if call["name"] not in SHEETS:
                    continue
                looked_up += 1
                args = call["arguments"]
                if isinstance(args, str):
                    try:
                        args = json.loads(args)
                    except ValueError:
                        args = None
                if not isinstance(args, dict):
                    counts["invalid_arguments"] += 1
                    continue
                handle = args.get("spreadsheet") or args.get("spreadsheet_id")
                if not handle and call["name"] == "google_sheets_get_spreadsheet_by_id":
                    handle = args.get("id")
                if not isinstance(handle, str) or not handle.strip():
                    counts["missing_handle"] += 1
                    continue
                if handle in batch:
                    counts["same_turn_reuse"] += 1
                elif handle in previous:
                    counts["prior_turn_reuse"] += 1
                elif any(handle in s for s in public):
                    counts["first_in_prompt"] += 1
                elif any(handle in s for s in observations):
                    counts["first_in_result"] += 1
                else:
                    counts["first_no_match"] += 1
                batch.add(handle)
            if looked_up:
                counts.update(lookup_turns=1, calls=looked_up, multi_turns=int(looked_up > 1),
                              turns_with_many_handles=int(len(batch) >= 4))
            previous.update(batch)
    counts.update(tasks=1, distinct_per_task_sum=len(previous), tasks_with_calls=int(bool(counts["calls"])))
    return counts


def budget_receipt(path, row, *, events=None):
    """Include observed HTTP cost for timeouts; never infer their missing final state."""
    stats = Counter()
    for event in chat_events(path) if events is None else events:
        if event is None:
            stats["invalid_events"] += 1
            continue
        stats["requests"] += 1
        stats["length_stops"] += event.get("finish_reason") == "length"
        stats["repeat_events"] += bool(event.get("seen_identical_tool_calls"))
        cost = event.get("completion_tokens")
        if type(cost) is int and cost >= 0:
            stats["observed_tokens"] += cost
            stats["metered"] += 1
    flags = set()
    if (not stats["requests"] or stats["invalid_events"] or stats["requests"] != stats["metered"]
            or (row is not None and row.get("num_model_calls", stats["requests"]) != stats["requests"])):
        flags.add("missing_usage")
    if stats["length_stops"]:
        flags.add("length")
    if stats["repeat_events"]:
        flags.add("repeat")
    if row is None:
        flags.add("timeout")
        return stats, flags
    if row["passed"]:
        flags.add("passed")
    calls, observations = {}, defaultdict(Counter)
    previous, streak = None, 0
    for msg in row["messages"]:
        if msg["role"] == "assistant":
            for raw in msg.get("tool_calls") or []:
                call = json.loads(raw)
                args = call["arguments"]
                if isinstance(args, str):
                    try:
                        args = json.loads(args)
                    except ValueError:
                        pass
                calls[call["id"]] = json.dumps([call["name"], args], sort_keys=True)
        elif msg["role"] == "tool":
            key, response = calls[msg["tool_call_id"]], msg["content"]
            observations[key][response] += 1
            if len(observations[key]) > 1:
                flags.add("changed_result")
            if observations[key][response] >= 3:
                flags.add("same_result_3")
            streak = streak + 1 if previous == (key, response) else 1
            previous = (key, response)
            if streak >= 3:
                flags.add("consecutive_same_result_3")
    return stats, flags


def budget_summary(records):
    """All costs are logged latest-attempt completions, not total billing."""
    if not records:
        raise ValueError("No attempted tasks")
    costs = sorted(stats["observed_tokens"] for stats, _ in records)
    total = sum(costs)
    passes = sum("passed" in flags for _, flags in records)
    slices = {}
    for flag in ("missing_usage", "timeout", "length", "repeat", "changed_result",
                 "same_result_3", "consecutive_same_result_3"):
        selected = [(s, f) for s, f in records if flag in f]
        tokens = sum(s["observed_tokens"] for s, _ in selected)
        slices[flag] = dict(tasks=len(selected), passed=sum("passed" in f for _, f in selected),
                            timeout=sum("timeout" in f for _, f in selected), observed_tokens=tokens,
                            token_share=tokens / total if total else None)
    return dict(tasks=len(records), official_results=len(records) - slices["timeout"]["tasks"],
                observed_tokens=total, observed_tokens_per_pass=total / passes if passes else None,
                observed_task_p95=costs[math.ceil(.95 * len(costs)) - 1],
                length_stops=sum(s["length_stops"] for s, _ in records), slices=slices)


def paired_budget(control, treatment):
    """Describe where observed token spending moved; don't classify timeouts as flips."""
    buckets = defaultdict(list)
    for a, b in zip(control, treatment, strict=True):
        if "timeout" in a[1] or "timeout" in b[1]:
            key = "unknown"
        else:
            key = {(True, True): "retained", (True, False): "regressed",
                   (False, True): "gained", (False, False): "neither"}["passed" in a[1], "passed" in b[1]]
        buckets[key].append((a, b))
    result = {}
    for key, pairs in buckets.items():
        group = {"tasks": len(pairs)}
        for i, label in enumerate(("control", "treatment")):
            records = [pair[i] for pair in pairs]
            flags = Counter(f for _, fs in records for f in fs)
            group[label] = dict(observed_tokens=sum(s["observed_tokens"] for s, _ in records),
                                length=flags["length"], repeat=flags["consecutive_same_result_3"],
                                missing_usage=flags["missing_usage"])
        result[key] = group
    return result


def budget_frontier(records, control=None):
    """Strict passes actually observed within a whole-task budget, not a decoder rerun."""
    if not records or (control is not None and len(control) != len(records)):
        raise ValueError("Need complete matched task lists")

    def within(pair, limit):
        stats, flags = pair
        # Logs are a lower bound on cost. A known failure or an already
        # over-budget attempt cannot be a missing within-budget success.
        if stats["observed_tokens"] > limit or not flags.intersection({"passed", "timeout"}):
            return False
        if flags.intersection({"missing_usage", "timeout"}):
            return None
        return True

    out = {}
    for limit in (8192, 16384, 32768, 65536):
        current = [within(r, limit) for r in records]
        n, passed, unknown = len(current), current.count(True), current.count(None)
        item = dict(tasks=n, passed=passed, unknown=unknown)
        if control is not None:
            previous = [within(r, limit) for r in control]
            known = [(a, b) for a, b in zip(previous, current, strict=True) if None not in (a, b)]
            net = passed - previous.count(True)
            item.update(control_passed=previous.count(True), control_unknown=previous.count(None),
                        complete_pairs=len(known), wins=known.count((False, True)), losses=known.count((True, False)),
                        net_pass_bounds=[net - previous.count(None), net + unknown])
        out[str(limit)] = item
    return out


def replay_first_turn(cases):
    from automationbench.domains import get_domain_dataset
    from automationbench.runner import WorldState, strip_none_values
    from automationbench.tools.zapier.gmail.message import gmail_find_email, gmail_list_emails

    functions = {f.__name__: f for f in (gmail_find_email, gmail_list_emails)}
    counts = Counter()
    tasks = defaultdict(set)
    for domain, by_name in cases.items():
        for row in get_domain_dataset(domain):
            info = json.loads(row["info"])
            name = info["task_name"]
            if name not in by_name:
                continue
            world = WorldState(**strip_none_values(info["initial_state"]))
            for tool, args in by_name.pop(name):
                lookup = functions[tool]
                try:
                    lookup(world, **args)
                except TypeError as exc:
                    if str(exc) != SLICE_ERROR:
                        raise
                else:
                    raise ValueError(f"Cannot reproduce {name} {tool}")
                counts["reproduced"] += 1
                tasks["reproduced"].add(name)
                limit = args["max_results"]
                if not isinstance(limit, str) or not limit.isdecimal():
                    raise ValueError(f"Not an unambiguous decimal in {name}")
                result = json.loads(lookup(world, **{**args, "max_results": int(limit)}))
                for key, hit in (("success", result.get("success")), ("nonempty", result.get("messages"))):
                    if hit:
                        counts[key] += 1
                        tasks[key].add(name)
        if by_name:
            raise ValueError(f"Unmatched task names: {list(by_name)}")
    return {"calls": dict(counts), "tasks": {k: len(v) for k, v in tasks.items()}}


def comparable(left, right):
    """Only transport, output directory and model identity may differ."""
    invariant = lambda p: {k: v for k, v in p.items() if k not in {"base_url", "run_dir", "model", "model_path"}}
    tasks = left["tasks"]
    if (not tasks or len({(t["domain"], t["name"]) for t in tasks}) != len(tasks)
            or tasks != right["tasks"] or invariant(left["protocol"]) != invariant(right["protocol"])):
        raise ValueError("Control and treatment require identical ordered tasks, decoder and protocol")


def checked_result(path, task, protocol):
    """A timeout marker alone is not a terminal receipt (the job may still be writing)."""
    row = verified(path, task, protocol)
    marker = path / "timeout.json"
    if marker.is_file():
        timeout = read(marker)
        if (row is None and timeout.get("exit_code") == 124 and timeout.get("seconds") == protocol["task_timeout"]
                and (path / "exit.json").is_file() and read(path / "exit.json").get("exit_code") == 124):
            return None
        raise ValueError(f"Inconsistent timeout receipt: {path}")
    if row is None:
        raise ValueError(f"Investigate invalid receipt: {path}")
    return row


def paired_delta(tasks, control, treatment, draws=2000, seed=20261213):
    """Paired by task; intervals reflect task resampling, not repeated generation."""
    domains = defaultdict(list)
    for task, old, new in zip(tasks, control, treatment, strict=True):
        if any(s is not None and (type(s) not in (float, int) or not 0 <= s <= 1) for s in (old, new)):
            raise ValueError("Invalid score")
        domains[task["domain"]].append((old, new))
    if not domains or draws < 1:
        raise ValueError("Need tasks and bootstrap draws")

    def delta(pairs):
        n = len(pairs)
        wins = sum(a != 1 and b == 1 for a, b in pairs)
        losses = sum(a == 1 and b != 1 for a, b in pairs)
        net = wins - losses
        missing_a = sum(a is None for a, b in pairs)
        missing_b = sum(b is None for a, b in pairs)
        matched = [(a, b) for a, b in pairs if a is not None and b is not None]
        # Do not turn a control timeout into a "new pass" (or a missing
        # treatment into a regression). Keep the original zero-fill estimand
        # separately, with worst/best bounds over all unknown outcomes.
        known = dict(n=len(matched), wins=sum(a < 1 and b == 1 for a, b in matched),
                     losses=sum(a == 1 and b < 1 for a, b in matched),
                     retained=sum(a == b == 1 for a, b in matched),
                     neither=sum(a < 1 and b < 1 for a, b in matched),
                     near_to_pass=sum(.8 <= a < 1 and b == 1 for a, b in matched),
                     pass_to_near=sum(a == 1 and .8 <= b < 1 for a, b in matched))
        return dict(n=n, wins=wins, losses=losses, control_timeouts=missing_a, treatment_timeouts=missing_b,
                    complete_pairs=known, unknown_pairs=n - len(matched),
                    strict_pass_delta=net / n, strict_partial_delta=sum((b or 0) - (a or 0) for a, b in pairs) / n,
                    missing_outcome_bounds=[(net - missing_a) / n, (net + missing_b) / n])

    score = delta(list(zip(control, treatment, strict=True)))
    score["missing_policy"] = "zero_fill_except_complete_pairs"
    score["by_domain"] = {d: delta(values) for d, values in domains.items()}
    rng = random.Random(seed)
    signed = [[int(b == 1) - int(a == 1) for a, b in pairs] for pairs in domains.values()]
    net = sorted(sum(sum(rng.choices(g, k=len(g))) for g in signed) / score["n"] for _ in range(draws))
    score["strict_pass_task_bootstrap"] = dict(seed=seed, draws=draws,
                                                p025=net[math.ceil(draws * .025) - 1],
                                                p975=net[math.ceil(draws * .975) - 1])
    return score


def audit(root, replay, budget=False, *, control=None, reasoning=False):
    manifest = read(root / "manifest.json")
    protocol = manifest["protocol"]
    if protocol["revision"] != PIN or protocol["toolset"] != "limited_zapier":
        raise ValueError("Expected the pinned limited_zapier protocol")
    tasks = manifest["tasks"]
    if not tasks or len({(t["domain"], t["name"]) for t in tasks}) != len(tasks):
        raise ValueError("Expected a non-empty manifest of distinct tasks")
    if control:
        baseline = read(control / "manifest.json")
        comparable(baseline, manifest)
    monitored = protocol.get("decode_audit", False)
    if monitored:
        diagnostics, pending = Counter(), {}
        with (root / "decode-counts.jsonl").open() as stream:
            for line in stream:
                record = json.loads(line)
                key = record["decode_sha256"]
                if not key or key in pending:
                    raise ValueError("Duplicate or missing server response ID")
                pending[key] = record
    if reasoning:
        from tokenizers import Tokenizer
        tokenizer_file = Path(protocol["model_path"]) / "tokenizer.json"
        fingerprint = sha256_file(tokenizer_file)
        tokenizer = Tokenizer.from_file(str(tokenizer_file))
        tokenizer.no_padding()
        tokenizer.no_truncation()
        thinking = Counter()
        matched_reasoning = []
        check_tokenizer = None
        if control:
            control_file = Path(baseline["protocol"]["model_path"]) / "tokenizer.json"
            control_fingerprint = sha256_file(control_file)
            # Swift can re-serialize a tokenizer with extra multimodal special
            # tokens. Require exact IDs on every measured turn of both arms.
            if fingerprint != control_fingerprint:
                check_tokenizer = Tokenizer.from_file(str(control_file))
                check_tokenizer.no_padding()
                check_tokenizer.no_truncation()
    previous, current = [], []
    counts = Counter()
    domains = defaultdict(Counter)
    cases = defaultdict(lambda: defaultdict(list))
    partial = 0.0
    costs, reference_costs = [], []
    domain_costs, sheet_handles = defaultdict(list), Counter()
    turns_by_domain = defaultdict(Counter)
    for i, task in enumerate(tasks):
        paths = attempts(root, i)
        if not paths:
            raise ValueError(f"Unattempted task {i}; not a finished run")
        path = paths[-1]
        row = checked_result(path, task, protocol)
        current.append(row["score"] if row else None)
        if control:
            old = attempts(control, i)
            if not old:
                raise ValueError(f"Unattempted control task {i}")
            receipt = checked_result(old[-1], task, baseline["protocol"])
            previous.append(receipt["score"] if receipt else None)
        if budget or reasoning or monitored:
            events = list(chat_events(path))
            costs.append(budget_receipt(path, row, events=events))
            turns_by_domain[task["domain"]].update(turn_counts(events, row))
            if control:
                old_events = list(chat_events(old[-1]))
                reference_costs.append(budget_receipt(old[-1], receipt, events=old_events))
            domain_costs[task["domain"]].append(costs[-1])
            if row and task["domain"] == "hr":
                sheet_handles.update(sheet_provenance(row["messages"]))
            if reasoning:
                current_turns = reasoning_receipt(events, row, tokenizer, check_tokenizer=check_tokenizer)
                thinking.update(current_turns)
                if control:
                    reference_turns = reasoning_receipt(old_events, receipt, tokenizer, check_tokenizer=check_tokenizer)
                    matched_reasoning.append((reference_turns, current_turns))
            if monitored:
                join_decode_counts(events, pending, diagnostics)
        domain = task["domain"]
        domains[domain]["attempted"] += 1
        if row is None:
            counts["timeout"] += 1
            domains[domain]["timeout"] += 1
            continue
        events = set()
        partial += row["score"]
        if row["passed"]:
            events.add("passed")
        elif row["score"] >= 0.8:
            events.add("near_pass")
        if row["score"] == 0:
            events.add("zero_completed")
        failed = [a for a in row["assertion_results"] if not a.get("excluded") and not a["passed"]]
        if len(failed) == 1 and row["score"] > 0:
            events.add("one_missing_nonzero")
        calls = {}
        turn = 0
        for msg in row["messages"]:
            if msg["role"] == "assistant":
                turn += 1
                for raw in msg.get("tool_calls") or []:
                    call = json.loads(raw)
                    calls[call["id"]] = (turn, call)
            if msg["role"] != "tool":
                continue
            index, call = calls[msg["tool_call_id"]]
            tool = call["name"]
            if domain == "hr" and tool in SHEETS:
                counts["hr_sheet_lookups"] += 1
                try:
                    response = json.loads(msg["content"])
                except json.JSONDecodeError:
                    counts["hr_sheet_non_json"] += 1
                    continue
                if isinstance(response, dict) and response.get("error"):
                    counts["hr_sheet_errors"] += 1
                    if "not found" in str(response["error"]).lower():
                        counts["hr_sheet_not_found"] += 1
                    events.add("hr_sheet_error_tasks")
            if tool not in LOOKUPS or msg["content"].strip() != SLICE_ERROR:
                continue
            counts["gmail_slice_calls"] += 1
            events.add("gmail_slice_tasks")
            if index == 1:
                events.add("gmail_first_turn_tasks")
                cases[domain][task["name"]].append((tool, json.loads(call["arguments"])))
        counts.update(events)
        domains[domain].update(events)
    n = len(tasks)
    result = dict(model=protocol["model"], n=n, parser=protocol.get("qwen_argument_parser", "legacy"),
                  manifest_sha256=sha256_json(manifest, strict=True), scores_sha256=sha256_json(current, strict=True),
                  missing_outcome_bounds=[counts["passed"] / n, (counts["passed"] + counts["timeout"]) / n],
                  official_complete=not counts["timeout"], strict_pass=counts["passed"] / n,
                  strict_partial=partial / n, counts=counts, domains=domains)
    if control:
        result["paired"] = dict(control=baseline["protocol"]["model"],
                                manifest_sha256=sha256_json(baseline, strict=True),
                                scores_sha256=sha256_json(previous, strict=True),
                                **paired_delta(tasks, previous, current))
    if replay:
        result["first_turn_only"] = replay_first_turn(cases)
    if budget or reasoning or monitored:
        result["latest_attempt_budget"] = budget_summary(costs)
        result["task_completion_frontier"] = budget_frontier(costs, reference_costs if control else None)
        result["tool_turns"] = dict(by_domain=turns_by_domain, total=sum(turns_by_domain.values(), Counter()))
        if control:
            result["paired"]["observed_budget"] = paired_budget(reference_costs, costs)
        result["budget_by_domain"] = {domain: budget_summary(values) for domain, values in domain_costs.items()}
        result["hr_sheet_provenance"] = sheet_handles
    if monitored:
        if not diagnostics["joined"]:
            raise ValueError("Empty server/HTTP audit")
        # Probe responses, abandoned requests and previous attempts need
        # not have a client-side receipt in the latest attempt.
        result["decode_counts"] = dict(unmatched_server_rows=len(pending), **diagnostics)
    if reasoning:
        if fingerprint != sha256_file(tokenizer_file):
            raise ValueError("Tokenizer changed during reasoning audit")
        result["reasoning_diagnostic"] = dict(tokenizer_sha256=fingerprint, **thinking)
        if control:
            if control_fingerprint != sha256_file(control_file):
                raise ValueError("Control tokenizer changed during reasoning audit")
            result["paired_reasoning"] = dict(
                control_tokenizer_sha256=control_fingerprint,
                token_check="identical_file" if check_tokenizer is None else "exact_observed_ids",
                **paired_reasoning(matched_reasoning))
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("--replay", action="store_true")
    parser.add_argument("--budget", action="store_true", help="Tail cost and exact tool-result repetition diagnostics")
    parser.add_argument("--reasoning", action="store_true",
                        help="Estimate reasoning length and within-turn repetition with the logged model tokenizer")
    parser.add_argument("--control", type=Path, help="Matched reference run, identical protocol and tasks")
    parser.add_argument("--out", type=Path, help="Write a new receipt without modifying the run directory")
    args = parser.parse_args()
    result = json.dumps(audit(args.root, args.replay, args.budget, control=args.control, reasoning=args.reasoning),
                        allow_nan=False, indent=2, sort_keys=True)
    if args.out:
        with args.out.open("x") as file:
            file.write(result + "\n")
    print(result)
