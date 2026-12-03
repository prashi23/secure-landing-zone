"""Find services whose cost yesterday is far above their recent normal.

Deliberately simple and explainable: a service is anomalous when yesterday's cost is more
than `z` standard deviations above its trailing mean AND the dollar increase is big enough
to care about. A $0.02 -> $0.30 jump is a huge z-score but not worth a page.
"""

from __future__ import annotations

import statistics
from dataclasses import dataclass


@dataclass(frozen=True)
class Anomaly:
    service: str
    yesterday: float
    baseline_mean: float
    baseline_std: float
    delta: float
    z: float | None  # None when the baseline was flat zero (brand-new spend)

    @property
    def pct_increase(self) -> float | None:
        if self.baseline_mean == 0:
            return None
        return (self.yesterday / self.baseline_mean - 1) * 100


def parse_cost_explorer(results_by_time: list[dict]) -> dict[str, list[float]]:
    """Turn a GetCostAndUsage(GroupBy=SERVICE, DAILY) response into {service: [cost per day]}."""
    days = len(results_by_time)
    series: dict[str, list[float]] = {}
    for i, day in enumerate(results_by_time):
        for group in day.get("Groups", []):
            service = group["Keys"][0]
            amount = float(group["Metrics"]["UnblendedCost"]["Amount"])
            series.setdefault(service, [0.0] * days)[i] = amount
    return series


def detect(
    series: dict[str, list[float]], z_threshold: float = 3.0, min_delta_usd: float = 5.0,
    min_history: int = 7,
) -> list[Anomaly]:
    found = []
    for service, costs in series.items():
        if len(costs) < min_history + 1:
            continue
        *history, yesterday = costs
        mean = statistics.fmean(history)
        std = statistics.pstdev(history)
        delta = yesterday - mean
        if delta < min_delta_usd:
            continue
        if std == 0:
            z = None if mean == 0 else float("inf")
        else:
            z = delta / std
        if z is None or z >= z_threshold:
            found.append(Anomaly(service, round(yesterday, 2), round(mean, 2), round(std, 2),
                                 round(delta, 2), None if z is None else round(z, 1)))
    return sorted(found, key=lambda a: a.delta, reverse=True)
