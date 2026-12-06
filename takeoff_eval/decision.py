"""Deployment objectives: turning quality, latency and cost into a choice.

The primary objective prices quality in the currency it actually costs in production: an estimator
reviews every takeoff before it is quoted, and each error costs review time to find and fix. The
per-error minutes and the labor rate below are explicit assumptions; the break-even labor rate
reported next to them shows how far they can move before the choice changes.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Sequence

from .aggregate import ModelSummary
from .matching import WIDTH_OK
from .scoring import RunScore


@dataclass(frozen=True)
class ReviewCosts:
    labor_usd_per_hour: float = 60.0
    minutes_missed_unit: float = 3.0     # find the window on the plan, look it up, add the row
    minutes_spurious_unit: float = 1.0   # confirm the row is not a window, delete it
    minutes_width_fix: float = 2.0       # look up the schedule or assembly and correct the width
    minutes_mark_fix: float = 1.0
    minutes_room_fix: float = 0.5

    def to_dict(self) -> dict:
        return asdict(self)


def review_minutes(s: RunScore, costs: ReviewCosts) -> float:
    minutes = s.fn * costs.minutes_missed_unit + s.fp * costs.minutes_spurious_unit
    for m in s.matches:
        minutes += costs.minutes_width_fix * (m.width not in WIDTH_OK)
        minutes += costs.minutes_mark_fix * (m.mark != "ok")
        minutes += costs.minutes_room_fix * (m.room != "ok")
    return minutes


def add_review_economics(summaries: dict[str, ModelSummary], scores: Sequence[RunScore],
                         case_names: Sequence[str], costs: ReviewCosts) -> None:
    """Adds expected review minutes and total cost per plan (macro over plans) to each summary."""
    for model, summary in summaries.items():
        per_case = []
        for c in case_names:
            runs = [s for s in scores if s.model == model and s.case == c]
            per_case.append(sum(review_minutes(s, costs) for s in runs) / len(runs))
        minutes = sum(per_case) / len(per_case)
        api = summary.ops.get("cost_mean")
        summary.ops["review_minutes"] = minutes
        summary.ops["review_usd"] = minutes * costs.labor_usd_per_hour / 60
        # No API cost on any run leaves the total unknown: a missing price is not a free API.
        summary.ops["expected_total_usd"] = None if api is None else api + summary.ops["review_usd"]


@dataclass(frozen=True)
class Scenario:
    key: str
    name: str
    rationale: str
    max_p90_latency_s: float | None = None
    max_mean_cost_usd: float | None = None
    rank_by: str = "expected_total_usd"  # or any summary metric, e.g. "strict_f1" or "strict_recall"

    @property
    def higher_is_better(self) -> bool:
        return self.rank_by not in ("expected_total_usd", "review_minutes")


PRIMARY = "async_review"
SCENARIOS = (
    Scenario(PRIMARY, "Asynchronous takeoff, estimator reviews before quoting (primary objective)",
             "Takeoffs are queued jobs returned within minutes; the cost that matters is API cost plus the "
             "estimator time spent correcting errors.", max_p90_latency_s=300, max_mean_cost_usd=1.00),
    Scenario("interactive", "Interactive takeoff while the estimator waits",
             "The result must come back while the user stays on the page (p90 <= 2 min).",
             max_p90_latency_s=120),
    Scenario("instant", "Instant preview",
             "A first-pass count shown within about 45 s (p90).", max_p90_latency_s=45),
    Scenario("budget", "High-volume screening at <= $0.03 per plan",
             "Thousands of bid-invitation plans screened at a hard API budget.", max_mean_cost_usd=0.03),
    Scenario("unreviewed", "Unreviewed output, quality only",
             "No human review downstream: only the end-to-end takeoff quality counts.", rank_by="strict_f1"),
)


def metric_value(summary: ModelSummary, key: str) -> float | None:
    if key in summary.ops:
        return summary.ops[key]
    return summary.metrics.get(key)


def _sort_key(summary: ModelSummary, key: str, higher_is_better: bool) -> tuple[bool, float]:
    val = metric_value(summary, key)
    if val is None:
        return (True, 0.0)
    return (False, -val if higher_is_better else val)


def select(summaries: dict[str, ModelSummary], scenario: Scenario) -> dict:
    excluded: dict[str, str] = {}
    eligible = []
    for model, s in summaries.items():
        p90, cost = s.ops.get("time_p90"), s.ops.get("cost_mean")
        if scenario.max_p90_latency_s is not None and (p90 is None or p90 > scenario.max_p90_latency_s):
            excluded[model] = f"p90 latency {p90:.0f} s > {scenario.max_p90_latency_s:.0f} s" if p90 is not None else "no latency"
        elif scenario.max_mean_cost_usd is not None and (cost is None or cost > scenario.max_mean_cost_usd):
            excluded[model] = f"cost ${cost:.3f} > ${scenario.max_mean_cost_usd:.2f}" if cost is not None else "no cost"
        elif s.n_missing or s.n_invalid_runs:
            excluded[model] = f"{s.n_missing + s.n_invalid_runs} missing/invalid outputs"
        else:
            eligible.append(model)
    ranking = sorted(eligible, key=lambda m: _sort_key(summaries[m], scenario.rank_by, scenario.higher_is_better))
    return {"scenario": scenario, "ranking": ranking, "winner": ranking[0] if ranking else None,
            "excluded": excluded}


def decision_map(summaries: dict[str, ModelSummary], constraint: str, objective: str = "expected_total_usd"
                 ) -> list[dict]:
    """Winner under `objective` as a cap on `constraint` (e.g. p90 latency) is relaxed.

    Returns one interval per change of winner: the cap from which it applies and the winner.
    """
    higher_is_better = objective not in ("expected_total_usd", "review_minutes")
    usable = {m: s for m, s in summaries.items()
              if s.ops.get(constraint) is not None and not (s.n_missing or s.n_invalid_runs)}
    intervals: list[dict] = []
    for cap in sorted({s.ops[constraint] for s in usable.values()}):
        eligible = [m for m, s in usable.items() if s.ops[constraint] <= cap]
        winner = sorted(eligible, key=lambda m: _sort_key(usable[m], objective, higher_is_better))[0]
        if not intervals or intervals[-1]["winner"] != winner:
            intervals.append({"from": cap, "winner": winner})
    return intervals


def breakeven_labor_rates(summaries: dict[str, ModelSummary]) -> list[dict]:
    """For each pair where the pricier system needs less review: labor rate at which both cost the same.

    Pairs with an unknown API cost or review time are left out: no break-even can be stated for them.
    """
    rows = []
    for a, sa in summaries.items():
        for b, sb in summaries.items():
            cost_a, cost_b = sa.ops.get("cost_mean"), sb.ops.get("cost_mean")
            min_a, min_b = sa.ops.get("review_minutes"), sb.ops.get("review_minutes")
            if None in (cost_a, cost_b, min_a, min_b):
                continue
            da, dm = cost_a - cost_b, min_b - min_a
            if da > 0 and dm > 0:
                rows.append({"pricier": a, "cheaper": b, "extra_api_usd": da, "minutes_saved": dm,
                             "breakeven_usd_per_hour": da / dm * 60})
    return sorted(rows, key=lambda r: (r["pricier"], r["cheaper"]))
