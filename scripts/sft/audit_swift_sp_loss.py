"""CPU torchrun smoke check of installed Swift's numeric SP loss on real masks.

Use --nproc-per-node=2 or 4, one host and no accelerators. Tests the loss,
not a model: compress supervised token IDs into a tiny vocabulary and compare
Swift split/shift, chunked CE, gather and backward to a dense PyTorch reference.
"""
from __future__ import annotations

import argparse
from copy import deepcopy
from datetime import timedelta
import json
from pathlib import Path
from types import SimpleNamespace as NS


def check(encoded, rank, size, dtype):
    import torch
    import torch.nn.functional as F
    from swift.sequence_parallel import sequence_parallel as sp
    from swift.trainers.seq2seq_trainer import Seq2SeqTrainer

    vocab = 17
    y = torch.tensor([encoded["labels"]])
    y = torch.where(y == -100, y, y % vocab)
    scales = torch.tensor([encoded["loss_scale"]], dtype=torch.float32)
    if (set(scales.flatten().tolist()) != {0., .5, 1.}
            or not torch.equal(scales == 0, y == -100) or y[0, 0] != -100):
        raise ValueError("Expected a half-weight reasoning example with hard masks")
    n = int((y != -100).sum())
    length = y.shape[1]
    padded = ((length + size - 1) // size) * size
    full = torch.randn((1, padded, vocab), generator=torch.Generator().manual_seed(42)).to(dtype)
    full.requires_grad_()
    logits = full.detach().chunk(size, dim=1)[rank].clone().requires_grad_()
    batch = dict(input_ids=torch.tensor([encoded["input_ids"]]), labels=y.clone(),
                 loss_scale=scales.clone(), position_ids=torch.arange(length)[None])
    sp.prepare_inputs(batch)
    model = torch.nn.Identity()
    model.model_info = NS(is_moe_model=False)
    template = NS(sequence_parallel_size=size, padding_free=True,
                  compute_sft_loss=lambda *args, **kwargs: NS(logits=logits))
    trainer = NS(model=model, template=template, label_smoother=None,
                 accelerator=NS(unwrap_model=lambda m: m), _compute_acc=lambda *a, **kw: None,
                 args=NS(enable_dft_loss=False, enable_channel_loss=False, use_liger_kernel=False,
                         tuner_backend="native", acc_strategy="token"))
    with torch.autocast("cpu", enabled=dtype == torch.bfloat16):
        actual = Seq2SeqTrainer.compute_loss(trainer, model, batch, num_items_in_batch=n)
        raw = F.cross_entropy(full[:, :length].flatten(0, 1), y.roll(-1, 1).flatten(), reduction="none")
        expected = (raw * scales.roll(-1, 1).flatten()).sum() / n
    torch.testing.assert_close(actual, expected)
    actual.backward()
    expected.backward()
    # GatherLoss.backward multiplies by SP size before the trainer's gradient average.
    dx = full.grad.chunk(size, dim=1)[rank]
    torch.testing.assert_close(logits.grad / size, dx)
    if not torch.equal(logits.grad.abs().sum(-1) == 0, dx.abs().sum(-1) == 0):
        raise ValueError("A masked position received a gradient")
    if not rank:
        print(dict(sp=size, dtype=str(dtype), tokens=length, labels=n, loss=float(actual.detach())), flush=True)


def main():
    import torch
    import torch.distributed as dist
    from torch.distributed.device_mesh import init_device_mesh
    from swift.sequence_parallel import sequence_parallel as sp
    from scripts.sft.build_teacher_sft import native_swift_template
    from scripts.sft.verify_curriculum_views import digest

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path, help="Output of reweight_reasoning --weight .5")
    parser.add_argument("--model", type=Path, required=True)
    args = parser.parse_args()
    receipt = json.loads(Path(str(args.source) + ".weights.json").read_text())
    if torch.cuda.is_available() or receipt["weight"] != .5 or receipt["sha256"] != digest(args.source):
        raise ValueError("Use CPU only and the original verified .5 data")
    dist.init_process_group("gloo", timeout=timedelta(minutes=3))
    try:
        rank, size = dist.get_rank(), dist.get_world_size()
        if size not in (2, 4):
            raise ValueError("Expected SP2 or SP4")
        sp.world_size = sp.sp_world_size = size
        sp.rp_world_size = sp.dp_world_size = 1
        sp.device_mesh = init_device_mesh("cpu", (1, size), mesh_dim_names=("data", "sequence"))
        template = native_swift_template(args.model, numeric_loss=True)
        residues = set()
        with args.source.open() as data:
            for line in data:
                row = json.loads(line)
                encoded = template.encode({k: deepcopy(row[k]) for k in ("messages", "tools")})
                residue = len(encoded["input_ids"]) % size
                if residue in residues or .5 not in encoded["loss_scale"]:
                    continue
                for dtype in (torch.float32, torch.bfloat16):
                    check(encoded, rank, size, dtype)
                residues.add(residue)
                if len(residues) == size:
                    return
        raise ValueError("Did not cover every padding remainder")
    finally:
        dist.destroy_process_group()


if __name__ == "__main__":
    main()
