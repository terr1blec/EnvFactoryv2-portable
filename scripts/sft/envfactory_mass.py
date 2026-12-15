"""Opt-in Swift plugin: a global weighted mean for the audited 1.0 vs 0.5 pair."""
import json
import os
from pathlib import Path

from swift.callbacks import callbacks_map
from swift.callbacks.base import TrainerCallback
from swift.sequence_parallel import sequence_parallel

from scripts.sft.audit_reasoning_pair import ARMS, normalized
from src.utils.hashing import sha256_json


class ReasoningMass(TrainerCallback):
    def on_train_begin(self, args, state, control, **kwargs):
        proof = json.loads(Path(os.environ["REASONING_PAIR"]).read_text())
        arm = os.environ["REASONING_ARM"]
        updates = proof["updates"]
        if (sha256_json(proof, strict=True) != os.environ["REASONING_PROOF_SHA256"]
                or state.global_step or state.max_steps != len(updates) or arm not in ARMS
                or args.world_size != 4 or self.trainer.accelerator.num_processes != 4
                or self.trainer.template.sequence_parallel_size != 2 or args.per_device_train_batch_size != 1
                or args.gradient_accumulation_steps != 16 or not args.average_tokens_across_devices
                or not self.trainer.model_accepts_loss_kwargs or args.use_liger_kernel):
            raise ValueError("Expected a fresh, verified SP2/DP2 reasoning pair")
        dp = sequence_parallel.dp_rank
        self.original = self.trainer.get_batch_samples
        self.index = 0

        def fetch(*a, **kw):
            if self.index >= len(updates):
                raise ValueError("Unexpected extra update in reasoning pair")
            batches, denominator = self.original(*a, **kw)
            value = normalized(batches, denominator, updates[self.index], dp, arm)
            self.index += 1
            return batches, value

        self.trainer.get_batch_samples = fetch

    def on_train_end(self, args, state, control, **kwargs):
        self.trainer.get_batch_samples = self.original
        if state.global_step != state.max_steps or self.index != state.max_steps:
            raise ValueError("Incomplete reasoning pair run")


callbacks_map["envfactory_mass"] = ReasoningMass
