"""Native score file locations, relative to one benchmark run."""
ARTIFACTS = {
    "automationbench_v1_5": ("aggregate.json", ["partial_credit_mean", "avg_at_k", "pass_at_k", "pass_pow_k",
                                               "full_benchmark_pass_rate", "smoke_pass_rate"]),
    "automationbench": ("aggregate.json", ["full_benchmark_pass_rate", "smoke_pass_rate"]),
    "bfcl_v3": ("summary.json", ["multi_turn_accuracy"]),
    "bfcl_v4_memory": ("summary.json", ["memory_accuracy"]),
    "claw_eval": ("summary.json", ["pass_at_3_rate", "strict_pass_3_rate"]),
    "mcp_atlas": ("atlas/*/summary.json", ["mean_coverage"]),
    "tau3_banking": ("metrics.json", ["avg_reward", "pass_hat_1"]),
    "vitabench": ("summary.json", ["full_cohort_score"]),
    "toolathlon": ("eval_stats.json", []),
    "vibelife": ("summary.json", ["mean_reward"]),
}



def native_file(directory, key, smoke=False):
    pattern = "smoke.json" if key == "vitabench" and smoke else ARTIFACTS[key][0]
    found = list(directory.glob(pattern))
    if len(found) > 1:
        raise ValueError(f"Ambiguous {key} score artifacts")
    return found[0] if found else None
