import hashlib
import json
import os
import shlex
import subprocess
import sys
from pathlib import Path

import pytest


LAUNCHER = Path(__file__).resolve().parents[1] / "scripts/sft/run_swift_hpc3.sh"


@pytest.mark.parametrize("gpus,accum,overrides", [
    (4, 32, {}),
    (4, 16, {"GLOBAL_BATCH_SIZE": "32"}),
    (8, 16, {}),
    (8, 16, {"USE_LIGER_KERNEL": "true", "LAZY_TOKENIZE": "true"}),
])
def test_portable_draw_flags(tmp_path, gpus, accum, overrides):
    dataset = tmp_path / "train.jsonl"
    dataset.write_text("{}\n")
    env = dict(PATH=os.defpath, DRY_RUN="1", PROJECT_DIR=str(tmp_path), MODEL_PATH=str(tmp_path),
               NGPUS_PER_NODE=str(gpus), TRITON_CACHE_DIR=str(tmp_path / "cache"), SWIFT_BIN="swift", **overrides)
    output = subprocess.check_output(["bash", LAUNCHER.with_name("run_swift_portable.sh"), dataset],
                                     env=env, text=True)
    args = shlex.split(output.splitlines()[-1])
    assert args[args.index("--sequence_parallel_size") + 1] == "2"
    assert args[args.index("--per_device_train_batch_size") + 1] == "1"
    assert args[args.index("--gradient_accumulation_steps") + 1] == str(accum)
    assert args[args.index("--loss_scale") + 1] == "default"
    for flag in ("is_binary_loss_scale", "use_liger_kernel", "use_logits_to_keep", "load_from_cache_file", "lazy_tokenize"):
        assert args[args.index("--" + flag) + 1] == overrides.get(flag.upper(), "false")


@pytest.mark.parametrize("gpus,overrides", [(4, {}), (8, {}), (8, {
    "SAVE_STRATEGY": "steps", "SAVE_STEPS": "25", "SAVE_TOTAL_LIMIT": "2",
    "SAVE_ONLY_MODEL": "false", "PER_DEVICE_TRAIN_BATCH_SIZE": "2",
    "GRADIENT_ACCUMULATION_STEPS": "8", "NUM_TRAIN_EPOCHS": "4",
    "LEARNING_RATE": "2e-5", "WARMUP_RATIO": "0.1", "WEIGHT_DECAY": "0.2",
}), (4, {"SAVE_STRATEGY": "steps"}), (4, {"MODEL_FAMILY": "qwen3"})])
def test_launcher_dry_run(tmp_path, gpus, overrides):
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    for name, status in [("module", 0), ("swift", 1)]:
        stub = bin_dir / name
        stub.write_text(f"#!/bin/sh\nexit {status}\n")
        stub.chmod(0o755)
    (tmp_path / "config.json").write_text("{}")
    dataset = tmp_path / "train data.jsonl"
    dataset.touch()
    env = {
        "PATH": f"{bin_dir}:{os.defpath}", "USER": "tester", "DRY_RUN": "1",
        "SFT_PREFIX": str(tmp_path), "CONDA_PREFIX": str(tmp_path),
        "MODEL_PATH": str(tmp_path), "PROJECT_DIR": str(tmp_path),
        "NGPUS_PER_NODE": str(gpus), **overrides,
    }
    args = shlex.split(subprocess.check_output(["bash", str(LAUNCHER), str(dataset)], env=env, text=True))
    assert args[:4] == [f"NPROC_PER_NODE={gpus}", "CELOSS_PARALLEL_SIZE=2048", str(bin_dir / "swift"), "sft"]
    expected = {
        "per_device_train_batch_size": "1", "gradient_accumulation_steps": "16",
        "num_train_epochs": "3", "learning_rate": "1e-5", "warmup_ratio": "0.05",
        "weight_decay": "0.1", "save_strategy": "epoch", "save_total_limit": "3",
        "save_only_model": "true", "dataset": str(dataset),
    }
    guards = dict(load_args="false", preserve_thinking="true", add_non_thinking_prefix="false",
                  disable_ignore_empty_think="true", freeze_llm="false", freeze_vit="true", freeze_aligner="true")
    if overrides.get("MODEL_FAMILY") == "qwen3":
        assert all("--" + key not in args for key in guards)
        expected["agent_template"] = "hermes"
    else:
        expected.update(guards, agent_template="qwen3_5")
    if overrides.get("SAVE_STRATEGY") == "steps":
        expected["save_steps"] = "100"
    else:
        assert "--save_steps" not in args
    for option, default in expected.items():
        assert args[args.index("--" + option) + 1] == overrides.get(option.upper(), default)


def test_launcher_model_size_9_dry_run(tmp_path):
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    for name, status in [("module", 0), ("swift", 1)]:
        stub = bin_dir / name
        stub.write_text(f"#!/bin/sh\nexit {status}\n")
        stub.chmod(0o755)
    (tmp_path / "config.json").write_text("{}")
    dataset = tmp_path / "train.jsonl"
    dataset.touch()
    env = {
        "PATH": f"{bin_dir}:{os.defpath}", "USER": "tester", "DRY_RUN": "1",
        "SFT_PREFIX": str(tmp_path), "CONDA_PREFIX": str(tmp_path),
        "MODEL_SIZE": "9", "MODEL_PATH": str(tmp_path), "PROJECT_DIR": str(tmp_path),
        "NGPUS_PER_NODE": "4",
    }
    args = shlex.split(subprocess.check_output(["bash", str(LAUNCHER), str(dataset)], env=env, text=True))
    assert args[args.index("--deepspeed") + 1] == "zero3"
    assert args[args.index("--sequence_parallel_size") + 1] == "4"
    assert args[args.index("--gradient_accumulation_steps") + 1] == "32"
    profile = dict(env, SEQUENCE_PARALLEL_SIZE="2", PROFILE_STEPS="40", NUMERIC_LOSS_SCALE="1")
    cmd = ["bash", str(LAUNCHER), str(dataset)]
    args = shlex.split(subprocess.check_output(cmd, env=profile, text=True))
    for key, value in {"sequence_parallel_size": "2", "gradient_accumulation_steps": "16",
                       "max_steps": "40", "save_strategy": "no", "use_liger_kernel": "false",
                       "is_binary_loss_scale": "false", "callbacks": "envfactory_profile",
                       "external_plugins": str(LAUNCHER.with_name("envfactory_profile.py"))}.items():
        assert args[args.index("--" + key) + 1] == value
    bad = subprocess.run(cmd, env=dict(profile, GRADIENT_ACCUMULATION_STEPS="32"), capture_output=True, text=True)
    assert bad.returncode != 0 and "Unexpected effective GBS" in bad.stderr
    bad = subprocess.run(cmd, env=dict(profile, PROFILE_WARMUP="40"), capture_output=True, text=True)
    assert bad.returncode != 0 and "Invalid PROFILE_WARMUP" in bad.stderr
    bad = subprocess.run(cmd, env=dict(profile, PROFILE_ALIGN="1"), capture_output=True, text=True)
    assert bad.returncode != 0 and "9B needs PROFILE_SP_ORDER" in bad.stderr
    for override in (dict(PROFILE_CAPTURE="1"), dict(PROFILE_STEPS=""), dict(NUMERIC_LOSS_SCALE="1"),
                     dict(GLOBAL_BATCH_SIZE="16"), dict(MODEL_SIZE="4")):
        settings = dict(profile, PROFILE_SP_ORDER="not_visited", NUMERIC_LOSS_SCALE="0")
        bad = subprocess.run(cmd, env={**settings, **override}, capture_output=True, text=True)
        assert bad.returncode != 0 and "PROFILE_SP_ORDER requires" in bad.stderr


def test_profile_de_duplicates_sp_but_not_independent_dp_and_disallows_missing_ranks():
    from scripts.analysis.summarize_sft_profile import summarize

    rows = [dict(rank=rank, dp=rank // 2, world=4, sp=2, step=step, warmup=1, steps=3, capture=False,
                 fetch=.5, wall=2, peak_bytes=300 + rank, batches=[[10, 6, 5], [20, 12, 11]])
            for rank in range(4) for step in range(1, 4)]
    out = summarize(rows)
    assert out["tokens"] == 120 and out["labels"] == 72 and out["weighted"] == 64
    assert out["labels_per_gpu_s"] == 4.5 and out["peak_bytes"] == 303
    assert "labels_per_gpu_s" not in summarize([dict(r, capture=True) for r in rows])
    with pytest.raises(ValueError, match="Missing rank"):
        summarize(rows[:-1])
    with pytest.raises(ValueError, match="Duplicate"):
        summarize(rows + [rows[0]])
    rows[-1]["batches"] = [[10, 6, 4]]
    with pytest.raises(ValueError, match="disagree"):
        summarize(rows)


def test_alignment_checks_each_prefetched_lane_and_input_protocol():
    from scripts.analysis.summarize_sft_profile import compare_alignment, summarize

    def sample(rank, aligned):
        dp = rank // 2
        batches = [[10, 6, 5], [20, 12, 11]] if dp == 0 else [[20, 12, 11], [10, 6, 5]]
        return dict(rank=rank, dp=dp, world=4, sp=2, step=1, warmup=0, steps=1, capture=False,
                    fetch=.5, wall=1.5 if aligned else 2, peak_bytes=300, align=aligned, protocol="same",
                    original=[b[0] for b in batches], batches=sorted(batches, reverse=True) if aligned else batches)

    control = summarize(sample(rank, False) for rank in range(4))
    records = [sample(rank, True) for rank in range(4)]
    aligned = summarize(records)
    assert (control["sum_microbatch_max_tokens"], aligned["sum_microbatch_max_tokens"]) == (40, 30)
    assert compare_alignment(control, aligned)["wall_reduction"] == .25
    for changed in (dict(protocol="other"), dict(capture=True), dict(align=False)):
        with pytest.raises(ValueError, match="same SP2"):
            compare_alignment(control, dict(aligned, **changed))
    with pytest.raises(ValueError, match="same SP2"):
        compare_alignment(control, summarize(dict(r, original=r["original"][::-1]) for r in records))
    with pytest.raises(ValueError, match="microbatch order"):
        summarize(dict(r, batches=r["batches"][::-1]) for r in records)


def test_paired_waves_require_matching_content_and_loss_denominators():
    from scripts.analysis.summarize_sft_profile import compare_alignment, summarize

    def record(rank, waves=False):
        dp = rank // 2
        short, long = [8, 5, 5], [20, 12, 12]
        local = [short, long] if waves else ([short, short] if dp else [long, long])
        return dict(rank=rank, dp=dp, world=4, sp=2, step=1, warmup=0, steps=1, capture=False,
                    fetch=.1, wall=1.6 if waves else 2, peak_bytes=3, align=False, protocol="same",
                    updates="exact", denominator=68, layout="waves" if waves else "control", batches=local)

    control = summarize(record(i) for i in range(4))
    treatment = summarize(record(i, True) for i in range(4))
    assert compare_alignment(control, treatment, waves=True)["throughput_ratio"] == 1.25
    for change in (dict(updates="other"), dict(align=True), dict(layout="control"), dict(protocol="other")):
        with pytest.raises(ValueError, match="same SP2"):
            compare_alignment(control, dict(treatment, **change), waves=True)
    with pytest.raises(ValueError, match="denominator"):
        summarize(dict(record(i), denominator=34) for i in range(4))


def test_topology_profiles_verify_warmup_and_separate_alignment_from_sp_change():
    from scripts.analysis.summarize_sft_profile import compare_alignment, compare_topology, summarize
    from scripts.sft.audit_swift_schedule import topology_proof

    ids = list(range(64))
    ref = dict(order=[[ids]], sp=4, dp=1, accum=32, seed=42, sha256="rows", sampler_sha256="sampler",
               lengths=list(range(10, 74)), labels=[5] * 64, dropped=[])
    updates, expected = topology_proof(ref, "rows", "sampler", [ids], 4, 2)

    def records(sp, align=False):
        for step in (1, 2):
            lengths = ref["lengths"][(step - 1) * 32:step * 32]
            for rank in range(4):
                lane = rank // sp
                raw = lengths[lane::4 // sp]
                yield dict(rank=rank, dp=lane, world=4, sp=sp, step=step, warmup=1, steps=2, capture=False,
                           fetch=.1, wall=sp, peak_bytes=100 - sp, align=align, protocol="same",
                           updates=updates, denominator=sp * 32 * 5, layout="topology", expected=expected,
                           original=raw, batches=[[v, 5, 5.] for v in (raw[::-1] if align else raw)])

    control, trial, aligned = summarize(records(4)), summarize(records(2)), summarize(records(2, True))
    assert control["labels"] == trial["labels"] == 160
    comparison = compare_topology(control, trial)
    assert comparison["throughput_ratio"] == 2 and comparison["peak_byte_change"] == 2
    assert compare_alignment(trial, aligned)["wall_reduction"] == 0
    for bad in (aligned, control, dict(trial, updates="other"), dict(trial, expected=None),
                dict(trial, protocol="other"), dict(trial, capture=True), dict(trial, warmup=0)):
        with pytest.raises(ValueError, match="matched"):
            compare_topology(control, bad)
    for mismatch in (dict(expected=None), dict(capture=True), dict(protocol=None), dict(sp=0)):
        with pytest.raises(ValueError):
            summarize(dict(r, **mismatch) for r in records(2))
    with pytest.raises(ValueError, match="topology"):
        summarize(records(4, True))
    with pytest.raises(ValueError, match="reference"):
        summarize(dict(r, original=r["original"][::-1], batches=r["batches"][::-1])
                  if r["step"] == 1 else r for r in records(2))
    with pytest.raises(ValueError, match="denominator"):
        summarize(dict(r, denominator=160) for r in records(4))
    with pytest.raises(ValueError, match="loss weights"):
        summarize(dict(r, batches=[[v, n, 4.] for v, n, _ in r["batches"]]) for r in records(2))


def test_reasoning_launch_does_not_silently_fall_back_to_unweighted_denominator(tmp_path):
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    (bin_dir / "python").symlink_to(sys.executable)
    for name in ("module", "swift"):
        stub = bin_dir / name
        stub.write_text("#!/bin/sh\nexit 0\n")
        stub.chmod(0o755)
    (tmp_path / "config.json").write_text("{}")
    arm = tmp_path / "half"
    arm.mkdir()
    data = arm / "weighted.jsonl"
    data.write_text("{}\n" * 4)
    data.with_suffix(".jsonl.weights.json").write_text(json.dumps({
        "sha256": hashlib.sha256(data.read_bytes()).hexdigest()}))
    proof = tmp_path / "pair.json"
    proof.write_text("{}")
    env = dict(PATH=f"{bin_dir}:{os.defpath}", USER="tester", DRY_RUN="1", MODEL_PATH=str(tmp_path),
               PROJECT_DIR=str(tmp_path), SFT_PREFIX=str(tmp_path), CONDA_PREFIX=str(tmp_path),
               NGPUS_PER_NODE="4", NUM_TRAIN_EPOCHS="1", NUMERIC_LOSS_SCALE="1")
    cmd = ["bash", str(LAUNCHER), str(data)]
    proc = subprocess.run(cmd, env=env, capture_output=True, text=True)
    assert proc.returncode and "Set REASONING_PAIR" in proc.stderr
    for change in (dict(PROFILE_STEPS="40"), dict(NUM_TRAIN_EPOCHS="2"), dict(NGPUS_PER_NODE="8"),
                   dict(WARMUP_RATIO=".2"), dict(SEQUENCE_PARALLEL_SIZE="4")):
        proc = subprocess.run(cmd, env={**env, **change, "REASONING_PAIR": str(proof)},
                              capture_output=True, text=True)
        assert proc.returncode and "REASONING_PAIR requires" in proc.stderr


def test_paired_launch_rejects_wrong_epochs_world_and_stale_manifest(tmp_path):
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    (bin_dir / "python").symlink_to(sys.executable)
    for name in ("module", "swift"):
        stub = bin_dir / name
        stub.write_text("#!/bin/sh\nexit 0\n")
        stub.chmod(0o755)
    (tmp_path / "config.json").write_text("{}")
    dataset = tmp_path / "paired_equal.jsonl"
    dataset.write_text("{}\n" * 4)
    (tmp_path / "summary.json").write_text(json.dumps({
        "epochs": 1, "world_size": 4, "arms": {"paired_equal": {"rows": 4}},
        "sha256": {dataset.name: hashlib.sha256(dataset.read_bytes()).hexdigest()},
    }))
    env = {
        "PATH": f"{bin_dir}:{os.defpath}", "USER": "tester", "DRY_RUN": "1",
        "SFT_PREFIX": str(tmp_path), "CONDA_PREFIX": str(tmp_path),
        "MODEL_PATH": str(tmp_path), "PROJECT_DIR": str(tmp_path),
        "NGPUS_PER_NODE": "4", "NUM_TRAIN_EPOCHS": "1",
    }
    cmd = ["bash", str(LAUNCHER), str(dataset)]
    assert subprocess.run(cmd, env=env).returncode == 0
    profile = dict(env, PROFILE_ALIGN="1", PROFILE_STEPS="40")
    assert subprocess.run(cmd, env=profile).returncode == 0
    for change in ({"PROFILE_STEPS": ""}, {"MODEL_SIZE": "9"}, {"PROFILE_CAPTURE": "1"}, {"PROFILE_ALIGN": "x"}):
        proc = subprocess.run(cmd, env={**profile, **change}, text=True, capture_output=True)
        assert proc.returncode and "PROFILE_ALIGN" in proc.stderr
    for key, value in (("NGPUS_PER_NODE", "8"), ("NUM_TRAIN_EPOCHS", "3"), ("MAX_LENGTH", "4096")):
        assert subprocess.run(cmd, env={**env, key: value}).returncode != 0
    summary = tmp_path / "summary.json"
    receipt = json.loads(summary.read_text())
    holds = tmp_path / "source_holds.jsonl"
    receipt["review"] = {"supervision": {"source_only": 0}}
    receipt["sha256"][holds.name] = hashlib.sha256(b"").hexdigest()
    summary.write_text(json.dumps(receipt))
    for content in (None, "{}\n"):
        if content is not None:
            holds.write_text(content)
        proc = subprocess.run(cmd, env=env, capture_output=True, text=True)
        assert proc.returncode and "source holds" in proc.stderr
    holds.write_text("")
    proc = subprocess.run(cmd[:-1] + [str(holds)], env=env, capture_output=True, text=True)
    assert proc.returncode and "Unverified dataset" in proc.stderr
    receipt.update(seed=42, update_schedule=dict(seed=42, dp=2, sp=2))
    summary.write_text(json.dumps(receipt))
    updated = shlex.split(subprocess.check_output(cmd, env=env, text=True))
    assert all(updated[updated.index(flag) + 1] == "42" for flag in ("--seed", "--data_seed"))
    for key, value in (("MODEL_SIZE", "9"), ("WARMUP_RATIO", ".1"), ("SEQUENCE_PARALLEL_SIZE", "4")):
        assert subprocess.run(cmd, env={**env, key: value}).returncode != 0
    summary.write_text(json.dumps(dict(receipt, wave_schedule={})))
    assert not subprocess.run(cmd, env=dict(env, PROFILE_STEPS="1", PROFILE_WARMUP="0")).returncode
    for change in ({}, dict(PROFILE_STEPS="2"), dict(PROFILE_STEPS="1", PROFILE_ALIGN="1"),
                   dict(PROFILE_STEPS="1", PROFILE_CAPTURE="1")):
        assert subprocess.run(cmd, env={**env, "PROFILE_WARMUP": "0", **change}).returncode
    summary.write_text(json.dumps(receipt))
    dataset.write_text('{"changed":true}\n' * 4)
    assert subprocess.run(cmd, env=env).returncode != 0
