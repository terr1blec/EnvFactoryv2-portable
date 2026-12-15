"""Opt-in Swift 4.7 plugin: measure pre-SP labels at the optimizer-step boundary.

Used only by bounded profiling runs. Makes no model/optimizer changes. Keep
throughput and trace runs separate; synchronizing adds measurement overhead.
"""
import json
import os
from pathlib import Path
import time

import torch
from swift.callbacks import callbacks_map
from swift.callbacks.base import TrainerCallback
from swift.sequence_parallel import sequence_parallel


def count_batch(batches):
    # Called on the full microbatches before Swift shards and shifts labels.
    # Keep tensor reductions on-device until the end-of-step sync.
    counts = []
    for batch in batches:
        labels = batch["labels"]
        valid = labels != -100
        scale = batch.get("loss_scale")
        n = valid.sum()
        if scale is not None and scale.shape != labels.shape:
            raise ValueError("Pre-SP scale and label shapes differ")
        weighted = n if scale is None else (valid * scale.float()).sum()
        counts.append((labels.numel(), n, weighted))
    return counts


class ExposureProfile(TrainerCallback):
    def on_train_begin(self, args, state, control, **kwargs):
        if state.global_step:
            raise ValueError("Only profile a fresh, bounded training run")
        sp = self.trainer.template.sequence_parallel_size
        self.info = dict(rank=args.process_index, world=args.world_size, sp=sp,
                         dp=sequence_parallel.dp_rank if sp > 1 else args.process_index,
                         warmup=int(os.environ["PROFILE_WARMUP"]), steps=int(os.environ["PROFILE_STEPS"]),
                         align=os.getenv("PROFILE_ALIGN", "0") == "1", protocol=os.getenv("PROFILE_INPUT_SHA256"),
                         layout=os.getenv("PROFILE_LAYOUT"), updates=os.getenv("PROFILE_UPDATE_SHA256"),
                         expected=os.getenv("PROFILE_EXPECTED_SHA256"),
                         capture=os.getenv("PROFILE_CAPTURE", "0") == "1")
        if self.info["layout"] and (not getattr(args, "average_tokens_across_devices", False)
                                    or self.trainer.accelerator.num_processes != args.world_size):
            raise ValueError("Paired DP profiles require global token normalization")
        if self.info["layout"] == "topology" and (
                not self.info["expected"] or self.info["capture"] or args.world_size != 4 or sp not in (2, 4)
                or args.per_device_train_batch_size != 1 or args.gradient_accumulation_steps != 8 * sp):
            raise ValueError("Topology profiles require 4 ranks, SP2 or SP4, micro 1 and GBS 32")
        if self.info["align"] and (self.info["capture"] or args.world_size != 4 or sp != 2
                                   or args.per_device_train_batch_size != 1 or args.gradient_accumulation_steps != 16):
            raise ValueError("Expected a bounded SP2/DP2 alignment profile")
        self.folder = Path(args.output_dir) / "envfactory_profile"
        self.folder.mkdir(exist_ok=True, parents=True)
        self.path = self.folder / f"rank-{args.process_index}.jsonl"
        self.path.touch(exist_ok=False)
        self.trace = None
        self.pending = None
        self.original = self.trainer.get_batch_samples

        def measure(*a, **kw):
            start = time.perf_counter()
            batches, denominator = self.original(*a, **kw)
            fetch = time.perf_counter() - start
            if self.pending is not None:
                raise RuntimeError("Unexpected multiple prefetches per optimizer update")
            original = [b["labels"].numel() for b in batches]
            if self.info["align"]:
                if not 1 <= len(batches) <= 16:
                    raise ValueError("Expected a single optimizer update")
                # Stable local sort after fetching one update. No cross-rank
                # exchange, padding, resampling or change to loss normalization.
                batches = sorted(batches, key=lambda b: b["labels"].numel(), reverse=True)
            self.pending = fetch, original, count_batch(batches), denominator
            return batches, denominator

        self.trainer.get_batch_samples = measure
        self._boundary()

    def _boundary(self):
        if torch.cuda.is_available():
            torch.cuda.synchronize()
            torch.cuda.reset_peak_memory_stats()
        self.previous = time.perf_counter()

    def on_step_begin(self, args, state, control, **kwargs):
        if self.info["capture"] and not self.info["rank"] and state.global_step == self.info["warmup"]:
            activities = [torch.profiler.ProfilerActivity.CPU]
            if torch.cuda.is_available():
                activities.append(torch.profiler.ProfilerActivity.CUDA)
            self.trace = torch.profiler.profile(activities=activities, record_shapes=False, with_stack=False)
            self.trace.start()

    def _stop_trace(self):
        if self.trace is not None:
            self.trace.stop()
            self.trace.export_chrome_trace(str(self.folder / "first-microbatch.json.gz"))
            self.trace = None

    def on_substep_end(self, args, state, control, **kwargs):
        self._stop_trace()

    def on_step_end(self, args, state, control, **kwargs):
        self._stop_trace()
        if torch.cuda.is_available():
            torch.cuda.synchronize()
        wall = time.perf_counter() - self.previous
        fetch, original, counts, denominator = self.pending
        self.pending = None
        record = dict(**self.info, step=state.global_step, wall=wall, fetch=fetch, original=original,
                      denominator=int(denominator) if self.info["layout"] else None,
                      peak_bytes=torch.cuda.max_memory_allocated() if torch.cuda.is_available() else 0,
                      batches=[[length, int(valid), float(weight)] for length, valid, weight in counts])
        with self.path.open("a") as out:
            out.write(json.dumps(record, allow_nan=False) + "\n")
        self._boundary()

    def on_train_end(self, args, state, control, **kwargs):
        self._stop_trace()
        self.trainer.get_batch_samples = self.original


callbacks_map["envfactory_profile"] = ExposureProfile
