"""Data source for the batch-by-batch self-refine rollout (``enable_refine: true``).

Identical to slime's default ``RolloutDataSourceWithBuffer`` (the default ``--data-source-path``)
except that it registers itself in a module global so the rollout log hook -- which runs in the
same RolloutManager process but has no data-source argument -- can requeue the just-trained
groups as refine "echoes". The echoes land in the inherited FIFO buffer, which ``get_samples``
drains before drawing fresh prompts, so the next rollout step re-serves the same batch with the
previous attempt embedded in each sample's metadata.
"""

from __future__ import annotations

from slime.rollout.data_source import RolloutDataSourceWithBuffer

_DATA_SOURCE: RolloutDataSourceWithBuffer | None = None


class RefineDataSource(RolloutDataSourceWithBuffer):
    def __init__(self, args):
        super().__init__(args)
        global _DATA_SOURCE
        _DATA_SOURCE = self


def get_data_source() -> RolloutDataSourceWithBuffer | None:
    """The RolloutManager's data source, or None outside the RolloutManager process."""
    return _DATA_SOURCE
