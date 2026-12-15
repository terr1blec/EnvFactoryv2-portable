import json
import random
import subprocess
import sys

import pytest

from scripts.analysis.audit_prefix_runtime import audit, select
from scripts.analysis.generation_funnel import request_overlap, summarize
from src.rewards.grade_runtime import GRADE_TIMEOUT


def test_launch_schedule_check_imports_without_generator_dependencies():
    subprocess.run([sys.executable, "-S", "-B", "-c",
                    "from scripts.sft.audit_swift_schedule import paired_order"], check=True)


def test_topology_proof_binds_full_sampler_and_profiled_labels():
    from scripts.sft.audit_swift_schedule import topology_proof

    ids = list(range(64))
    lanes = [ids[::2], ids[1::2]]
    ref = dict(order=[[ids]], sp=4, dp=1, accum=32, seed=42, sha256="rows", sampler_sha256="sampler",
               lengths=list(range(10, 75)), labels=[5] * 65, dropped=[64])
    update, expected = topology_proof(ref, "rows", "sampler", [ids], 4, 2)
    assert (update, expected) == topology_proof(ref, "rows", "sampler", lanes, 2, 2)
    assert expected != topology_proof(dict(ref, labels=[6] * 65), "rows", "sampler", lanes, 2, 2)[1]
    assert update != topology_proof(ref, "rows", "sampler", lanes, 2, 1)[0]
    for mismatch in (dict(sha256="drift"), dict(sampler_sha256="drift"), dict(dp=2),
                     dict(dropped=[0]), dict(labels=[False] * 65), dict(lengths=[65537] * 65)):
        with pytest.raises(ValueError):
            topology_proof(dict(ref, **mismatch), "rows", "sampler", lanes, 2, 2)
    with pytest.raises(ValueError):
        topology_proof(ref, "rows", "sampler", lanes[::-1], 2, 2)
    with pytest.raises(ValueError):
        topology_proof(ref, "rows", "sampler", lanes, 2, 3)


def test_reasoning_mass_uses_both_lanes_and_includes_the_short_last_update():
    from scripts.sft.audit_reasoning_pair import denominators, update_counts

    rows = [[7, 5, i % 3] for i in range(36)]
    order = [list(range(start, 36, 2)) for start in (0, 1)]
    first, tail = update_counts(rows, order)
    assert tail == [[rows[32], rows[34]], [rows[33], rows[35]]]
    assert denominators(first)["full"] == 320
    assert denominators(tail) == {"full": 40, "half": 35}
    for bad in (order[:1], [order[0], order[0]]):
        with pytest.raises(ValueError):
            update_counts(rows, bad)
    for bad in ([tail[0], []], [[[7, 5, 6]], [[7, 5, 5]]], [[[5, 4, False]], [[7, 5, 1]]]):
        with pytest.raises(ValueError):
            denominators(bad)


def test_reasoning_mass_keeps_exact_half_units_and_rejects_an_observed_mismatch():
    torch = pytest.importorskip("torch")
    from scripts.sft.audit_reasoning_pair import normalized

    lanes = [[[4, 2, 1]], [[8, 7, 2]]]
    labels = torch.tensor([[-100, 4, -100, 8]])
    original = torch.tensor(18)

    def run(weights, arm="half", denominator=original, y=labels):
        scale = None if weights is None else torch.tensor([weights])
        return normalized([dict(labels=y, loss_scale=scale)], denominator, lanes, 0, arm)

    assert run([0., 1., 0., 1.], arm="full").item() == 18
    weighted = [0., .5, 0., 1.]
    actual = run(weighted)
    assert actual.item() == 15 and actual.dtype == original.dtype and original.item() == 18
    for bad in (None, [0., 1., 0., 1.], [0., .5, 1., 0.], [1., .5, 0., 1.], [0., .5, 0., float("nan")]):
        with pytest.raises(ValueError):
            run(bad)
    with pytest.raises(ValueError):
        run(weighted, denominator=torch.tensor(9))
    with pytest.raises(ValueError):
        run(weighted, arm="full")
    with pytest.raises(ValueError):
        run([.5, 0., 0., 1.], y=torch.tensor([[4, -100, -100, 8]]))


def test_timing_censors_timeouts_but_never_ignores_a_reward_change():
    ref = {
        ("t", i): dict(task_id="t", rep=i, input_sha256="task", actions_sha256=f"action-{i}",
                       status="verified", step_status="ok", step_seconds=0.5 if i == 0 else GRADE_TIMEOUT, gain=.01)
        for i in range(3)
    }
    sample = select(ref, {("t", 0): ref["t", 0]})
    chosen = {(item["task_id"], item["rep"]): item for item in sample}
    assert [s["split"] for s in sample] == ["probe", "stress", "stress"]
    runs = {k: dict(r, step_seconds=.2, isolated_worker=True,
                    prefix_control=dict(seconds=r["step_seconds"], fast_first=bool(k[1] % 2),
                                        equal=True, status="ok"))
            for k, r in ref.items()}
    runs["t", 1]["prefix_control"].update(status="timeout", equal=None)
    result = audit(ref, runs, chosen)
    assert result["probe"]["paired_equal"] == result["stress"]["paired_equal"] == 1
    assert result["stress"]["paired_faster"] == result["stress"]["control_timeouts"] == 1
    assert result["stress"]["fast_seconds"]["count"] == 2
    assert result["stress"]["paired_fast_seconds"]["count"] == 1
    runs["t", 1]["gain"] = 0
    with pytest.raises(ValueError, match="Changed replay"):
        audit(ref, runs, chosen)
    with pytest.raises(ValueError, match="Incomplete"):
        audit(ref, {}, chosen)


def test_dp_order_model_checks_coverage_and_holds_out_future_steps():
    pytest.importorskip("scipy")
    from scripts.analysis.estimate_dp_alignment import estimate, work

    rng = random.Random(3)
    lengths = [rng.randrange(1000, 64000) for _ in range(32 * 60)]
    order = [list(range(0, len(lengths), 2)), list(range(1, len(lengths), 2))]
    schedule = dict(sp=2, dp=2, accum=16, oversize=[], dropped=[], order=[order], lengths=lengths,
                    sha256="source", sampler_sha256="sampler")
    logs, t = [], 0
    for i in range(1, 61):
        before, after, _ = work([lane[16 * (i-1):16 * i] for lane in order], lengths)
        assert before[1] >= after[1] and before[2] >= after[2]
        t += 4 + before[1] * .05 + before[2] * .0005 + int(i > 40)
        logs.append({"global_step/max_steps": f"{i}/60", "train_speed(s/it)": t / i})
    projection = estimate(schedule, logs, fit_end=40)
    assert projection["projected_only"] and projection["fitted"] == 30 and projection["held_out"] == 20
    assert projection["held_out_synchronized"]["mae_seconds"] == pytest.approx(1.)
    assert projection["projected_wall_reduction"] > 0
    assert projection["projected_mixed_reduction"] == pytest.approx(projection["projected_wall_reduction"])
    summary = {"global_step/max_steps": "60/60", "train_runtime": t + 7, "train_loss": .5}
    complete = estimate(schedule, [*logs, summary, {"log_history": []}], fit_end=40)
    assert complete == dict(projection, train_runtime_seconds=t + 7)
    for invalid in (logs + logs[-1:], logs[:-1] + [summary], logs + [summary, summary],
                    logs + [dict(summary, train_runtime=10)]):
        with pytest.raises(ValueError, match="schedule disagree"):
            estimate(schedule, invalid, fit_end=40)
    with pytest.raises(ValueError, match="schedule disagree"):
        estimate(schedule, logs[1:], fit_end=40)
    with pytest.raises(ValueError, match="fallback"):
        estimate(dict(schedule, lengths=[66666] + lengths[1:]), logs, fit_end=40)
    with pytest.raises(ValueError, match="DP lanes"):
        work([[-1], [2]], lengths)
    order[0][0] = order[1][0]
    with pytest.raises(ValueError, match="Missing or repeated"):
        estimate(schedule, logs, fit_end=40)


def test_single_replica_is_a_negative_control_not_a_speedup_projection():
    pytest.importorskip("scipy")
    from scripts.analysis.estimate_dp_alignment import estimate

    rng = random.Random(11)
    lengths = [rng.randrange(1000, 64000) for _ in range(32 * 60)]
    ids = list(range(len(lengths)))
    source = dict(sp=2, dp=2, accum=16, oversize=[], dropped=[], lengths=lengths, labels=[1]*len(ids),
                  sha256="a", sampler_sha256="b", seed=42, model="small", torch="c", swift="d",
                  order=[[ids[::2], ids[1::2]]])
    single = dict(source, sp=4, dp=1, accum=32, order=[[ids]], model="big")
    logs, elapsed = [], 0
    for i in range(1, 61):
        elapsed += 2 + sum(lengths[32*(i-1):32*i]) / 30000
        logs.append({"global_step/max_steps": f"{i}/60", "train_speed(s/it)": elapsed/i})
    result = estimate(source, logs, fit_end=40, single_lane=single)
    assert result["single_lane_control"] and not any(k.startswith("projected") for k in result)
    assert result["held_out_throughput_baseline"]["mae_seconds"] < 1e-7
    assert result["held_out_synchronized"]["mae_seconds"] > .1
    for override in (dict(seed=0), dict(order=[[ids[::-1]]]), dict(dp=2), dict(labels=[])):
        with pytest.raises(ValueError, match="Single-lane"):
            estimate(source, logs, fit_end=40, single_lane=dict(single, **override))


def test_closed_generation_funnel_deduplicates_requests_and_retains_partial_timeout(tmp_path):
    folder = tmp_path / "job" / "run"
    logs = folder / "variant_a" / "logs" / "QueryGen"
    logs.mkdir(parents=True)
    (folder / "status.json").write_text(json.dumps(dict(reason_code="batch_timeout")))
    event = dict(job_id="job", out_dir=str(folder.parent), cluster="b", valid_tasks=2,
                 qualified_graders=1, finished_at="2026-12-13T01:10:00", elapsed_s=7200)
    (tmp_path / "progress.jsonl").write_text(json.dumps(event) + '\n{"job_id":')
    call = dict(request_id="id", started_at="2026-12-13T01:00:00+08:00",
                outcome="ok", duration_seconds=10., usage_status="reported", usage={"completion_tokens": 33})
    failure = dict(call, request_id="failed", outcome="error", error_type="Timeout", usage=None,
                   usage_status="unreturned")
    run = dict(kind="agent_run", run_id="a", agent="ProposeAgent", retries={"timeout": 1}, requests=[call, failure])
    data = {"_telemetry": [run]}
    for name in ["one.json", "two.json"]:
        (logs / name).write_text(json.dumps(data))
    stats = summarize(tmp_path)
    assert stats["closed"] == stats["qualified"] == stats["timed_out_with_qualified"] == 1
    assert stats["valid"] == 2 and stats["retries"] == {"timeout": 1}
    requests = stats["by_start_utc"]["2026-12-12T17:00Z"]
    assert requests["reported_completion"] == 33 and requests["requests"] == 2
    assert requests["ok_p50"] == 10 and requests["reported"] == 1
    overlap = stats["request_overlap"]["groups"]["timeout"]
    assert overlap["union_seconds"] == 10 and overlap["exclusive_by_agent"] == {"ProposeAgent": 10}
    assert not overlap["single_by_agent"]
    call["duration_seconds"] = 5
    (logs / "two.json").write_text(json.dumps(data))
    with pytest.raises(ValueError, match="Conflicting run"):
        summarize(tmp_path)


def test_overlap_does_not_count_parallel_calls_or_join_different_worlds():
    jobs = {k: dict(reason="done", elapsed_s=20, resumed=k == "r", qualified_graders=1) for k in "abcr"}

    def call(job, agent, start, seconds):
        return dict(job=job, agent=agent, started_at=f"2026-12-12T01:00:{start:02d}Z", duration_seconds=seconds,
                    outcome="ok")

    reqs = [call("a", "p", 0, 10), call("a", "p", 1, 1), call("a", "q", 5, 6),
            call("a", "z", 11, 0), call("b", "q", 0, 2), call("r", "q", 0, 12)]
    result = request_overlap(jobs, reqs)
    assert result["excluded_resumed"] == result["no_requests"] == 1
    assert result["groups"]["other"] == dict(jobs=2, job_seconds=40, union_seconds=13, mixed_seconds=5,
        exclusive_by_agent={"p": 5, "q": 3}, single_by_agent={"p": 4, "q": 3})
    with pytest.raises(ValueError, match="duration"):
        request_overlap(jobs, [call("a", "p", 0, -1)])
    fast = [call("a", "p", t, 5) for t in range(1, 7)]
    slow = [call("b", "q", t, 90) for t in range(6)]
    pending = [call("a", "q", 0, 180 + t) for t in range(4)]
    early = request_overlap(jobs, [*pending, *fast, *slow])["first_six_ok_p50_seconds"]
    assert early["lt90"]["jobs"] == early["ge90"]["jobs"] == 1


def test_generation_forward_slice_requires_a_shared_append_only_journal(tmp_path):
    progress = tmp_path / "progress.jsonl"
    snapshots, journal = [], ""
    for i in range(3):
        job = tmp_path / f"job{i}"
        (job / "run").mkdir(parents=True)
        (job / "run/status.json").write_text(json.dumps(dict(reason_code="completed")))
        # Deliberately identical timestamps: the boundary is the committed bytes.
        event = dict(job_id=job.name, out_dir=str(job), cluster="b", valid_tasks=i + 1,
                     qualified_graders=i, finished_at="2026-12-13T01:10:00", elapsed_s=40)
        journal += json.dumps(event) + "\n"
        progress.write_text(journal + "{")
        snapshots.append(summarize(tmp_path))
    a, b, c = snapshots
    segment = summarize(tmp_path, after=a, through=b)
    assert segment["after_sha256"] == a["journal_sha256"] and segment["closed"] == 1
    assert segment["qualified"] == 1 and segment["valid"] == 2
    assert summarize(tmp_path, after=c)["closed"] == 0
    with pytest.raises(ValueError, match="prefix"):
        summarize(tmp_path, after=c, through=a)
    progress.write_text(journal + journal.splitlines(keepends=True)[0])
    with pytest.raises(ValueError, match="Duplicate"):
        summarize(tmp_path, after=c)
    progress.write_text(journal.replace("job0", "jobX"))
    with pytest.raises(ValueError, match="prefix"):
        summarize(tmp_path, after=a)


def test_paired_placement_is_one_common_permutation_under_the_measured_sampler():
    pytest.importorskip("scipy")
    from scripts.sft.balance_exposure_updates import BUDGETS, batches_of, reposition
    from src.utils.hashing import sha256_json

    positions = list(range(176))
    random.Random(51).shuffle(positions)
    proof = dict(order=[positions[::2], positions[1::2]], seed=42, sp=2, dp=2, accum=16,
                 dataset_num_proc=16, rows=len(positions))
    sources = dict(paired_equal="a", paired_saturated="b")
    receipt = dict(proof, order_sha256=sha256_json(proof, strict=True), sources=sources)
    summary = dict(seed=42, sha256={name + ".jsonl": digest for name, digest in sources.items()},
                   arms={name: dict(rows=len(positions)) for name in sources})
    with pytest.raises(ValueError, match="mismatch"):
        batches_of(dict(receipt, accum=8), summary)
    groups = batches_of(receipt, summary)
    pairs = []
    for i in range(176):
        left = dict(task_id=str(i % 44), rep=i // 44, **dict.fromkeys(BUDGETS, 100))
        right = dict(left, task_id=str(20 + i), labels=100 + (1 if i % 2 else -1)) if i < 12 else left
        pairs.append((left, right))
    perm, stats = reposition(pairs, groups, 42)
    assert sorted(perm) == list(range(176))
    assert reposition(pairs, groups, 42)[0] == perm
    assert sum(stats["after"]["changed_per_step"]) == 12
    assert stats["after"]["changed_per_step"][0] == stats["after"]["changed_per_step"][-1] == 0
    for g in groups:
        for side in [0, 1]:
            assert len({pairs[perm[i]][side]["task_id"] for i in g}) == len(g)


def test_sparse_null_retries_preserve_the_acceptance_bounds():
    pytest.importorskip("scipy")
    from scripts.sft.balance_exposure_updates import BUDGETS, reposition

    rng = random.Random(82)
    positions = list(range(176))
    rng.shuffle(positions)
    batches = [positions[i:i+32] for i in range(0, len(positions), 32)]
    pairs = []
    for i in range(176):
        left = dict(task_id=str(i % 44), rep=i // 44, **dict.fromkeys(BUDGETS, 100))
        left["required_nulls"] = rng.choice([1, 2, 4]) if i < 12 else rng.choice([0, 0, 0, 0, 0, 1, 4])
        right = (dict(left, task_id=str(50+i), labels=100+rng.randint(-53, 53),
                      required_nulls=rng.choice([1, 2, 3, 4])) if i < 12 else left)
        pairs.append((left, right))
    perm, stats = reposition(pairs, batches, 42)
    assert sorted(perm) == list(range(len(pairs)))
    assert 0 < stats["placement_null_weight"] < 1
    assert stats["after"]["max_relative"]["labels"] <= .02 < stats["before"]["max_relative"]["labels"]
    assert stats["after"]["max_relative"]["required_nulls"] <= stats["before"]["max_relative"]["required_nulls"]
    with pytest.raises(ValueError, match="calipers"):
        reposition([(a, dict(b, labels=500) if a != b else b) for a, b in pairs], batches, 42)


def test_wave_alignment_keeps_the_exact_multiset_per_update_including_the_tail(tmp_path):
    pytest.importorskip("scipy")
    from scripts.sft.audit_swift_schedule import update_fingerprint
    from scripts.sft.balance_exposure_updates import pair_waves

    raw = [i % 16 + 1 for i in range(40)]
    pairs = [(dict(tokens=n), dict(tokens=n + 1)) for n in raw]
    left, right = list(range(0, 40, 2)), list(range(1, 40, 2))[::-1]
    groups = [left[:16] + right[:16], left[16:] + right[16:]]
    perm, stats = pair_waves(pairs, groups, 42)
    assert all(sorted(perm[i] for i in b) == sorted(b) for b in groups)
    assert stats["joint"] == stats["independent_lower_bound"]
    assert stats["joint"]["max_tokens"][0] < stats["control"]["max_tokens"][0]

    def signature(indices):
        path = tmp_path / "rows"
        path.write_text("".join(f"{i}\n" for i in indices))
        return update_fingerprint(path, [left, right])

    assert signature(range(40)) == signature(perm)
    perm[left[-1]], perm[left[0]] = perm[left[0]], perm[left[-1]]
    assert signature(range(40)) != signature(perm)
    with pytest.raises(ValueError, match="Incomplete"):
        signature(range(39))
    with pytest.raises(ValueError, match="native lengths"):
        pair_waves(pairs + [(dict(tokens=70000), dict(tokens=5))], groups, 42)
