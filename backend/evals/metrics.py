"""Retrieval metrics over relevance units.

A relevance unit is a handbook section, ``doc_id#section``. Retrieved chunks are
mapped to their unit (a long section can be split into several chunks), and
duplicates keep their first rank, so splitting a section never inflates scores.
"""

from __future__ import annotations

import math
import statistics
from collections.abc import Iterable, Sequence


def to_units(chunk_ids: Iterable[str]) -> list[str]:
    seen: list[str] = []
    for chunk_id in chunk_ids:
        unit = chunk_id.split(":", 1)[0]
        if unit not in seen:
            seen.append(unit)
    return seen


def recall_at_k(retrieved: Sequence[str], relevant: set[str], k: int) -> float:
    if not relevant:
        return 0.0
    return len(set(retrieved[:k]) & relevant) / len(relevant)


def reciprocal_rank(retrieved: Sequence[str], relevant: set[str], k: int | None = None) -> float:
    for rank, unit in enumerate(retrieved[:k] if k else retrieved, start=1):
        if unit in relevant:
            return 1.0 / rank
    return 0.0


def hit_at_k(retrieved: Sequence[str], relevant: set[str], k: int) -> float:
    return 1.0 if set(retrieved[:k]) & relevant else 0.0


def ndcg_at_k(retrieved: Sequence[str], relevant: set[str], k: int) -> float:
    dcg = sum(1.0 / math.log2(rank + 1) for rank, unit in enumerate(retrieved[:k], start=1) if unit in relevant)
    ideal = sum(1.0 / math.log2(rank + 1) for rank in range(1, min(len(relevant), k) + 1))
    return dcg / ideal if ideal else 0.0


def mean(values: Iterable[float]) -> float:
    values = list(values)
    return round(statistics.fmean(values), 4) if values else 0.0


def percentile(values: Sequence[float], q: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    index = min(len(ordered) - 1, max(0, math.ceil(q / 100 * len(ordered)) - 1))
    return round(ordered[index], 1)


def cohen_kappa(a: Sequence[str], b: Sequence[str]) -> float:
    """Agreement between two raters beyond chance (judge vs. human labels)."""
    n = len(a)
    if n == 0:
        return 0.0
    labels = set(a) | set(b)
    observed = sum(x == y for x, y in zip(a, b, strict=True)) / n
    expected = sum((a.count(lbl) / n) * (b.count(lbl) / n) for lbl in labels)
    return round((observed - expected) / (1 - expected), 4) if expected < 1 else 1.0
