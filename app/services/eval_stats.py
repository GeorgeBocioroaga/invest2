"""Statistics for the score evaluation (WP-03, SCR-06), pure functions without the database:

- newey_west_t(): the t-statistic of a mean with Newey-West (HAC) standard errors, Bartlett kernel. Daily captures
  with a 30-day horizon overlap, so consecutive per-date ICs are correlated and the plain t overstates certainty;
  HAC keeps every date instead of throwing away the overlapping ones.
- block_bootstrap_ci(): a 95% interval for a mean by the moving-block bootstrap (blocks as long as the horizon keep
  the overlap inside a block), 1,000 resamples with a fixed seed, so the page shows the same interval every time.
- sector_neutral_ic(): the IC once each sector's average score and average return are taken out (sectors with at
  least 3 stocks): does the score pick better stocks inside a sector, or only bet on a sector?
"""

from __future__ import annotations

import math
import random
from collections import defaultdict
from typing import Callable

MIN_N = 5
RESAMPLES = 1000
SEED = 20261127
MIN_SECTOR = 3


def newey_west_t(values: list[float], lag: int, min_n: int = MIN_N) -> float | None:
    """mean / sqrt(S / n), S = γ0 + 2 Σ_{j=1..lag} (1 − j / (lag + 1)) γj, γj = Σ e_t e_{t−j} / n.
    None below 3 × (lag + 1) values: with barely more values than lags the long-run variance is noise (on the live
    data, 6 dates at lag 4 gave t = −4.9 where the plain t was −2.9)."""
    n = len(values)
    lag = max(0, int(lag))
    if n < max(min_n, 3 * (lag + 1)):
        return None
    mean = sum(values) / n
    errors = [v - mean for v in values]
    long_run = sum(e * e for e in errors) / n
    for j in range(1, lag + 1):
        gamma = sum(errors[t] * errors[t - j] for t in range(j, n)) / n
        long_run += 2 * (1 - j / (lag + 1)) * gamma
    if long_run <= 0:
        return None
    return round(mean / math.sqrt(long_run / n), 2)


def block_bootstrap_ci(values: list[float], block: int, resamples: int = RESAMPLES, level: float = 0.95,
                       seed: int = SEED, min_n: int = MIN_N) -> tuple[float, float] | None:
    """(low, high) of the mean; None with fewer than two whole blocks. Deterministic for a given seed."""
    n = len(values)
    block = max(1, int(block))
    if n < max(min_n, 2 * block):
        return None
    prefix = [0.0]
    for value in values:
        prefix.append(prefix[-1] + value)
    starts = n - block + 1
    full, rest = divmod(n, block)
    rng = random.Random(seed)
    means = []
    for _ in range(resamples):
        total = 0.0
        for _ in range(full):
            start = rng.randrange(starts)
            total += prefix[start + block] - prefix[start]
        if rest:
            start = rng.randrange(starts)
            total += prefix[start + rest] - prefix[start]
        means.append(total / n)
    means.sort()
    tail = (1 - level) / 2
    low = means[int(tail * resamples)]
    high = means[min(resamples - 1, int((1 - tail) * resamples) - 1)]
    return round(low, 3), round(high, 3)


def sector_neutral_ic(rows: list[tuple[float, float, str | None]],
                      correlation: Callable[[list[float], list[float]], float | None],
                      min_sector: int = MIN_SECTOR) -> float | None:
    """`rows`: (score, return, sector) of one date. Each sector with at least `min_sector` stocks is demeaned (score
    and return); stocks of smaller or unknown sectors are left out. The correlation of what is left."""
    groups: dict[str, list[tuple[float, float]]] = defaultdict(list)
    for score, ret, sector in rows:
        if sector:
            groups[sector].append((score, ret))
    xs: list[float] = []
    ys: list[float] = []
    for members in groups.values():
        if len(members) < min_sector:
            continue
        mean_x = sum(x for x, _ in members) / len(members)
        mean_y = sum(y for _, y in members) / len(members)
        xs.extend(x - mean_x for x, _ in members)
        ys.extend(y - mean_y for _, y in members)
    return correlation(xs, ys) if len(xs) >= 3 else None
