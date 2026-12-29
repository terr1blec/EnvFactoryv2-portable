import collections
import json

from adapters.claw_eval.context_failure import task_with_context_failure
from lib.run_meta import write_json

def events(path):
    start = end = grade = None
    with path.open() as stream:
        for line in stream:
            try:
                event = json.loads(line)
            except json.JSONDecodeError:
                continue
            kind = event.get("type")
            if kind == "trace_start":
                start = event
            elif kind == "trace_end":
                end = event
            elif kind == "grading_result":
                grade = event
    return start, end, grade

def collect(work, cohort):
    trials = collections.defaultdict(dict)
    context_failures = 0
    for path in sorted((work / "traces").glob("*.jsonl")):
        start, end, grade = events(path)
        if not start or not end or start.get("trace_id") != end.get("trace_id"):
            continue
        task = start["task_id"]
        if task not in cohort:
            continue
        context = task_with_context_failure(start, end)
        if context:
            passed = False
            context_failures += 1
        elif not end.get("failure_modes") and grade and isinstance(grade.get("passed"), bool):
            passed = grade["passed"]
        else:
            continue
        trials[task][start["trace_id"]] = passed
    missing = {task: len(trials.get(task, ())) for task in cohort if len(trials.get(task, ())) != 3}
    if missing:
        raise ValueError(f"{work.name}: {len(missing)}/{len(cohort)} tasks missing 3 valid trials; first samples {sorted(missing.items())[:8]}")
    return [list(trials[task].values()) for task in sorted(cohort)], context_failures

def finish(work, tasks):
    trials, limits = collect(work, tasks)
    count = len(tasks)
    passes = sum(any(row) for row in trials)
    strict = sum(all(row) for row in trials)
    write_json(work / "summary.json", dict(tasks=count, trials=count * 3, pass_at_3=passes,
               strict_pass_3=strict, pass_at_3_rate=passes / count, strict_pass_3_rate=strict / count,
               context_limit_trials=limits, complete=True))
