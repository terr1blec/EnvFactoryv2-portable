"""AutomationBench 1.5 only: one native CLI invocation per independent slot."""
from collections import Counter
from math import comb, fsum


def expand(tasks, repeats):
    slots = []
    for task in tasks:
        for repeat in range(1, repeats + 1):
            slots.append(dict(task, index=len(slots) + 1, repeat=repeat))
    return slots


def metrics(tasks, results, repeats):
    def identity(row):
        return row["index"], row["domain"], row["name"], row["repeat"]

    expected = set(map(identity, tasks))
    if len(expected) != len(tasks) or len(set(map(identity, results))) != len(results):
        raise ValueError("Duplicate task-repeat slot")
    if not expected.issuperset(map(identity, results)):
        raise ValueError("Unexpected task-repeat slot")
    if not tasks or len(results) != len(tasks):
        return {}
    successes = Counter()
    for row in results:
        successes[row["name"]] += int(row["passed"])
    scores = {"partial_credit_mean": fsum(r["score"] for r in results) / len(results)}
    for k in range(1, repeats + 1):
        ways = comb(repeats, k)
        total = len(successes) * ways
        scores[f"pass_at_{k}"] = sum(ways - comb(repeats - c, k) for c in successes.values()) / total
        scores[f"pass_pow_{k}"] = sum(comb(c, k) for c in successes.values()) / total
    scores.update(avg_at_k=scores["pass_at_1"], pass_at_k=scores[f"pass_at_{repeats}"],
                  pass_pow_k=scores[f"pass_pow_{repeats}"])
    return scores
