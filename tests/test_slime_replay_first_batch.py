"""Cold first-batch replay preserves the selected data and advanced live cursor."""

import copy
import hashlib
import json
import sys
from pathlib import Path
from types import ModuleType, SimpleNamespace

import pytest

torch = pytest.importorskip("torch")

from src.rollout.slime import replay_first_batch as replay


@pytest.fixture
def archive(tmp_path, monkeypatch):
    dataset = tmp_path / "dataset.jsonl"
    dataset.write_text('{"prompt":"unchanged"}\n')
    root = tmp_path / "archive"
    (root / ".slime-recovery").mkdir(parents=True)
    args = SimpleNamespace(
        first_batch_replay_dir=str(root), prompt_data=str(dataset),
        hf_checkpoint="base-hf", ref_load="base-dist", load="base-dist",
        start_rollout_id=0, rollout_batch_size=32, n_samples_per_prompt=8,
        global_batch_size=256, rollout_max_context_len=98304,
        custom_reward_post_process_path="replay_test_rewards.post_process",
        rewards_normalization=True, advantage_estimator="grpo", reward_key="score",
    )
    samples = [dict(index=i, group_index=i // 8, rollout_id=None,
                    weight_versions=["1", "1"], tokens=[3, 4, i + 10],
                    loss_mask=[1, 0], response_length=2, remove_sample=False,
                    reward={"score": (i % 8) / 7}) for i in range(256)]
    source_state = dict(sample_offset=80, epoch_id=0, sample_group_index=80,
                        sample_index=640, metadata={"oversampled": True},
                        buffer=[], consumers={})
    journal = dict(configuration={k: v for k, v in vars(args).items()
                                  if k in replay._FROZEN},
                   checkpoint_step=None, resume_configuration={"load": "base-dist", "ckpt_step": None},
                   source_state=source_state)
    torch.save(journal, root / ".slime-recovery/state.pt")
    torch.save({"rollout_id": 0, "samples": samples}, root / "0.pt")
    torch.save({"samples": [{"baseline": True}]}, root / "eval_0.pt")
    launch = {"dataset_sha256": hashlib.sha256(dataset.read_bytes()).hexdigest()}
    (root / "original_launch.json").write_text(json.dumps(launch))
    converted = {
        "sample_indices": [s["index"] for s in samples],
        "tokens": [torch.tensor(s["tokens"]) for s in samples],
        "loss_masks": [torch.tensor(s["loss_mask"]) for s in samples],
        "raw_reward": [s["reward"]["score"] for s in samples],
        "rewards": [s["reward"]["score"] - .5 for s in samples],
    }
    torch.save(converted, root / "0.pt.train-recovery.pt")

    def rehash():
        entries = {str(p.relative_to(root)): hashlib.sha256(p.read_bytes()).hexdigest()
                   for p in root.rglob("*") if p.is_file() and p.name != "sha256.json"}
        (root / "sha256.json").write_text(json.dumps(entries))

    rehash()
    loader = ModuleType("slime.observability.rollout_data_utils")
    loader.load_debug_rollout_data = lambda template, rollout_id: [
        SimpleNamespace(**s) for s in torch.load(template.format(rollout_id=rollout_id), weights_only=False)["samples"]]
    output = ModuleType("slime.rollout.base_types")
    output.RolloutFnTrainOutput = SimpleNamespace
    hooks = ModuleType("replay_test_rewards")
    hooks.post_process = lambda args, ss: ([s.reward["score"] for s in ss],
                                          [s.reward["score"] - .5 for s in ss])
    live = ModuleType("slime.rollout.sglang_rollout")
    calls = []

    def generate(args, rollout_id, data_source, evaluation=False):
        calls.append((rollout_id, copy.deepcopy(data_source.state), evaluation))
        # A live source reads after every borrowed/discarded prompt, not just
        # after the 32 selected groups or their maximum sample index.
        data_source.state["sample_index"] += 8
        return SimpleNamespace(live=True, rollout_id=rollout_id)

    live.generate_rollout = generate
    for name, module in ((loader.__name__, loader), (output.__name__, output),
                         (hooks.__name__, hooks), (live.__name__, live)):
        monkeypatch.setitem(sys.modules, name, module)

    class Source:
        def __init__(self):
            self.state = {"sample_index": 0}
            self.restores = 0

        def load_state_dict(self, state):
            self.state = copy.deepcopy(state)
            self.restores += 1

    return SimpleNamespace(root=root, args=args, samples=samples, journal=journal,
                           converted=converted, source=Source(), calls=calls, rehash=rehash,
                           dataset=dataset)


def test_first_batch_preserves_provenance_then_every_later_batch_is_live(archive):
    a = archive
    result = replay.generate_rollout(a.args, 0, a.source)
    assert [vars(s) for s in result.samples] == a.samples
    assert a.source.state == a.journal["source_state"]
    assert a.source.restores == 1 and a.calls == []
    assert replay.generate_rollout(a.args, 1, a.source).live
    assert replay.generate_rollout(a.args, 2, a.source).live
    assert [call[0] for call in a.calls] == [1, 2]
    assert [call[1]["sample_index"] for call in a.calls] == [640, 648]
    assert a.source.restores == 1
    with pytest.raises(RuntimeError, match="already replayed"):
        replay.generate_rollout(a.args, 0, a.source)


def test_eval_never_uses_training_replay_or_live_delegate(archive):
    with pytest.raises(ValueError, match="real evaluation"):
        replay.generate_rollout(archive.args, 0, archive.source, evaluation=True)
    assert archive.source.restores == 0 and archive.calls == []


@pytest.mark.parametrize("name", ["0.pt", "0.pt.train-recovery.pt", "eval_0.pt", "original_launch.json",
                                  ".slime-recovery/state.pt"])
def test_every_archived_file_is_hash_checked_before_loading(archive, name):
    with (archive.root / name).open("ab") as stream:
        stream.write(b"changed")
    with pytest.raises(ValueError, match="SHA256 mismatch"):
        replay.generate_rollout(archive.args, 0, archive.source)
    assert archive.source.restores == 0


@pytest.mark.parametrize("field,value,match", [
    ("rollout_max_context_len", 65536, "configuration differs"),
    ("n_samples_per_prompt", 4, "configuration differs"),
    ("load", "trained-policy", "initialization checkpoint"),
    ("start_rollout_id", 1, "start at rollout 0"),
])
def test_changed_training_identity_fails_before_source_restore(archive, field, value, match):
    setattr(archive.args, field, value)
    with pytest.raises(ValueError, match=match):
        replay.generate_rollout(archive.args, 0, archive.source)
    assert archive.source.restores == 0


@pytest.mark.parametrize("field,old,current", [
    ("calculate_per_token_loss", True, False),
    ("lr", 5e-6, 2e-6),
    ("lr_warmup_iters", 10, 5),
    ("rollout_top_p", 1., .95),
    ("rollout_top_k", -1, 20),
    ("over_sampling_batch_size", 80, 64),
    ("reward_preserve_truncated_partial", True, False),
])
def test_legacy_grpo_batch_cannot_cross_recipe_change(archive, field, old, current):
    archive.journal["configuration"][field] = old
    torch.save(archive.journal, archive.root / ".slime-recovery/state.pt")
    archive.rehash()
    setattr(archive.args, field, current)
    with pytest.raises(ValueError, match=field):
        replay.generate_rollout(archive.args, 0, archive.source)
    assert archive.source.restores == 0


def test_dataset_bytes_must_match_but_its_location_may_change(archive, tmp_path):
    moved = tmp_path / "same-dataset.jsonl"
    moved.write_bytes(archive.dataset.read_bytes())
    archive.args.prompt_data = str(moved)
    replay.generate_rollout(archive.args, 0, archive.source)
    moved.write_text("changed")
    archive.source._first_batch_replayed = False
    with pytest.raises(ValueError, match="dataset SHA256"):
        replay.generate_rollout(archive.args, 0, archive.source)


@pytest.mark.parametrize("key", ["rewards", "raw_reward", "tokens", "loss_masks", "sample_indices"])
def test_saved_conversion_must_match_recomputed_batch(archive, key):
    if key in ("tokens", "loss_masks"):
        archive.converted[key][0][0] += 1
    else:
        archive.converted[key][0] += 1
    torch.save(archive.converted, archive.root / "0.pt.train-recovery.pt")
    archive.rehash()
    with pytest.raises(ValueError, match="converted"):
        replay.generate_rollout(archive.args, 0, archive.source)
    assert archive.source.restores == 0


def test_cursor_must_include_all_originally_borrowed_samples(archive):
    archive.journal["source_state"]["sample_index"] = 255
    torch.save(archive.journal, archive.root / ".slime-recovery/state.pt")
    archive.rehash()
    with pytest.raises(ValueError, match="advanced source cursor"):
        replay.generate_rollout(archive.args, 0, archive.source)
    assert archive.source.restores == 0


def test_archive_cannot_reference_files_outside_itself(archive):
    manifest = json.loads((archive.root / "sha256.json").read_text())
    manifest["../dataset.jsonl"] = hashlib.sha256(archive.dataset.read_bytes()).hexdigest()
    (archive.root / "sha256.json").write_text(json.dumps(manifest))
    with pytest.raises(ValueError, match="escapes"):
        replay.generate_rollout(archive.args, 0, archive.source)


def test_restoration_is_required(archive):
    with pytest.raises(ValueError, match="restorable data source"):
        replay.generate_rollout(archive.args, 0, object())


def test_old_archives_cannot_silently_opt_into_step_credit(archive):
    archive.args.reward_step_mode = "apply"
    with pytest.raises(ValueError, match="reward_step_mode"):
        replay.generate_rollout(archive.args, 0, archive.source)
    assert archive.source.restores == 0


def test_old_step_archives_cannot_silently_opt_into_prerequisites(archive):
    archive.args.reward_step_mode = "shadow"
    archive.args.reward_step_prerequisite_share = .10
    with pytest.raises(ValueError, match="reward_step_prerequisite_share"):
        replay.generate_rollout(archive.args, 0, archive.source)
    assert archive.source.restores == 0


def test_old_archives_cannot_change_to_group_reward(archive):
    archive.args.group_rm = True
    with pytest.raises(ValueError, match="group_rm"):
        replay.generate_rollout(archive.args, 0, archive.source)
    assert archive.source.restores == 0


def test_step_spans_must_survive_batch_conversion(archive):
    archive.args.reward_step_mode = "apply"
    samples = [SimpleNamespace(**s, train_metadata={"step_credit_spans": [(0, 1, .2)]})
               for s in archive.samples]
    archive.converted["metadata"] = [dict(s.train_metadata) for s in samples]
    replay._validate_conversion(archive.args, samples, archive.converted)
    archive.converted["metadata"][5]["step_credit_spans"] = []
    with pytest.raises(ValueError, match="step metadata"):
        replay._validate_conversion(archive.args, samples, archive.converted)
