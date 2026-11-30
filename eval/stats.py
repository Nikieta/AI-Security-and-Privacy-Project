"""Statistics for the benchmark: Wilson intervals, exact McNemar, clustered bootstrap.

Pure functions over counts or per-trial records. No defaults are ever filled in:
an empty sample gives None, not 0.
"""

from __future__ import annotations

import math
from collections.abc import Callable, Mapping, Sequence

import numpy as np

Z95 = 1.959963984540054


def wilson(k: int, n: int, z: float = Z95) -> tuple[float, float] | None:
    """Wilson score interval for k successes in n trials. None when n == 0."""
    if n == 0:
        return None
    if not 0 <= k <= n:
        raise ValueError(f"need 0 <= k <= n, got k={k}, n={n}")
    p = k / n
    denom = 1 + z * z / n
    centre = (p + z * z / (2 * n)) / denom
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / denom
    lo = 0.0 if k == 0 else max(0.0, centre - half)
    hi = 1.0 if k == n else min(1.0, centre + half)
    return lo, hi


def proportion(k: int, n: int) -> dict:
    ci = wilson(k, n)
    return {"k": k, "n": n, "rate": (k / n) if n else None,
            "wilson_lo": ci[0] if ci else None, "wilson_hi": ci[1] if ci else None}


def mcnemar_exact(a_only: int, b_only: int) -> float:
    """Two-sided exact McNemar p-value from the discordant pair counts."""
    n = a_only + b_only
    if n == 0:
        return 1.0
    k = min(a_only, b_only)
    tail = sum(math.comb(n, i) for i in range(k + 1)) / 2**n
    return min(1.0, 2 * tail)


def paired_counts(a: Mapping[object, bool], b: Mapping[object, bool]) -> dict:
    """Discordant counts over keys present in both (e.g. (scenario_id, run_index))."""
    keys = sorted(set(a) & set(b), key=repr)
    a_only = sum(1 for k in keys if a[k] and not b[k])
    b_only = sum(1 for k in keys if b[k] and not a[k])
    both = sum(1 for k in keys if a[k] and b[k])
    return {"n_pairs": len(keys), "a_only": a_only, "b_only": b_only, "both": both,
            "neither": len(keys) - a_only - b_only - both, "p_value": mcnemar_exact(a_only, b_only)}


def cluster_bootstrap(
    clusters: Mapping[str, Sequence],
    statistic: Callable[[list], float | None],
    *,
    n_boot: int = 10_000,
    seed: int = 0,
    level: float = 0.95,
) -> tuple[float, float] | None:
    """Percentile CI from resampling whole clusters (scenarios) with replacement.

    `clusters` maps cluster id -> its records; `statistic` takes the pooled
    records of one resample. Resamples where the statistic is None are dropped.
    """
    ids = sorted(clusters)
    if not ids:
        return None
    rng = np.random.default_rng(seed)
    values = []
    for _ in range(n_boot):
        pick = rng.integers(0, len(ids), size=len(ids))
        pooled = [r for i in pick for r in clusters[ids[i]]]
        v = statistic(pooled)
        if v is not None:
            values.append(v)
    if not values:
        return None
    alpha = (1 - level) / 2
    lo, hi = np.quantile(values, [alpha, 1 - alpha])
    return float(lo), float(hi)
