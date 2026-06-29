"""Environment sampling strategies for QueryGen.

A strategy picks a subset of environments to compose a single scenario over. The set of
strategies is intentionally extensible: register a new ``(items, min_n, max_n, rng) -> list``
callable in ``SAMPLERS`` and select it by name. The default ``naive`` strategy uniformly picks
a count ``k`` in ``[min_n, max_n]`` and samples ``k`` distinct items.
"""

import random
from typing import Callable, Dict, List, Optional, Sequence


def naive_sample(
    items: Sequence,
    min_n: int,
    max_n: int,
    rng: Optional[random.Random] = None,
) -> List:
    """Uniformly choose a count ``k`` in ``[min_n, max_n]`` then sample ``k`` distinct items.

    Args:
        items: The pool to sample from.
        min_n: Minimum number of items to pick (clamped to ``[1, len(items)]``).
        max_n: Maximum number of items to pick (clamped to ``len(items)``).
        rng: Random source; falls back to the global ``random`` module.

    Returns:
        A list of ``k`` distinct items, or an empty list when ``items`` is empty.
    """
    rng = rng or random
    items = list(items)
    if not items:
        return []
    hi = min(max_n, len(items))
    lo = max(1, min(min_n, hi))
    k = rng.randint(lo, hi)
    return rng.sample(items, k)


# Registry of sampling strategies; extend by adding a new named callable.
SAMPLERS: Dict[str, Callable[..., List]] = {
    "naive": naive_sample,
}


def sample_environments(
    items: Sequence,
    min_n: int,
    max_n: int,
    strategy: str = "naive",
    rng: Optional[random.Random] = None,
) -> List:
    """Sample a subset of environments using the named strategy.

    Args:
        items: The pool of environment names to sample from.
        min_n: Minimum number of environments to pick.
        max_n: Maximum number of environments to pick.
        strategy: Name of a registered strategy in ``SAMPLERS``.
        rng: Random source for reproducibility.

    Returns:
        The sampled list of environment names.

    Raises:
        ValueError: If ``strategy`` is not registered.
    """
    if strategy not in SAMPLERS:
        raise ValueError(f"Unknown sampling strategy '{strategy}'. Available: {list(SAMPLERS)}.")
    return SAMPLERS[strategy](items, min_n, max_n, rng=rng)
