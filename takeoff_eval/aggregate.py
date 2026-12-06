"""From run scores to case-level and system-level results.

Aggregation rules:
* A run is one call on one plan. A case's value is the mean over its runs for per-run rates
  (expected quality of one call); field accuracies and placement pool the matched units of both runs.
* A system's value is the unweighted mean over the ten plans (macro): each source project counts once,
  whatever its number of windows, and repeated runs never count as extra projects.
* Uncertainty comes from a bootstrap over plans (the independent unit), with the same resamples for
  every system so that paired differences are consistent.
"""
from __future__ import annotations

import random
import statistics
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from typing import Callable, Iterable, Sequence

from .config import EvalConfig
from .matching import WIDTH_OK
from .scoring import MatchedPair, RunScore

RUN_MEAN_METRICS = ("strict_f1", "f1", "precision", "recall", "strict_precision", "strict_recall", "order_f1",
                    "tb_composite", "tb_coverage", "tb_p25", "count_error", "abs_count_error_rel", "time_sec",
                    "cost_usd")
POOLED_METRICS = ("mark_acc", "width_acc", "width_exact_acc", "room_acc", "tight_rate", "loc_err_rel")
CI_METRICS = ("strict_f1", "f1", "precision", "recall", "order_f1", "tb_composite", "mark_acc", "width_acc", "room_acc")


def _mean(values: Iterable[float | None]) -> float | None:
    vals = [v for v in values if v is not None]
    return sum(vals) / len(vals) if vals else None


def run_metrics(s: RunScore) -> dict[str, float | None]:
    return {
        "strict_f1": s.strict_f1, "f1": s.f1, "precision": s.precision, "recall": s.recall,
        "strict_precision": s.strict_precision, "strict_recall": s.strict_recall, "order_f1": s.order_f1,
        "tb_composite": s.tb_composite, "tb_coverage": s.tb_coverage, "tb_p25": s.tb_p25,
        "count_error": float(s.count_error), "abs_count_error_rel": s.abs_count_error_rel,
        "mark_acc": s.mark_acc, "width_acc": s.width_acc, "width_exact_acc": s.width_exact_acc,
        "room_acc": s.room_acc, "tight_rate": s.tight_rate, "loc_err_rel": s.loc_err_median_rel,
        "loc_err_px": s.loc_err_median_px, "time_sec": s.time_sec, "cost_usd": s.cost_usd,
        "tp": s.tp, "spatial_tp": s.spatial_tp, "fp": s.fp, "fn": s.fn, "strict_tp": s.strict_tp, "n_pred": s.n_pred, "n_ref": s.n_ref,
    }


def case_metrics(runs: Sequence[RunScore]) -> dict[str, float | None]:
    out: dict[str, float | None] = {k: _mean(run_metrics(s)[k] for s in runs) for k in RUN_MEAN_METRICS}
    pairs = [(m, s) for s in runs for m in s.matches]

    def share(pred: Callable[[MatchedPair, RunScore], bool]) -> float | None:
        return sum(1 for m, s in pairs if pred(m, s)) / len(pairs) if pairs else None

    out["mark_acc"] = share(lambda m, s: m.mark == "ok")
    out["width_acc"] = share(lambda m, s: m.width in WIDTH_OK)
    out["width_exact_acc"] = share(lambda m, s: m.width == "exact")
    out["room_acc"] = share(lambda m, s: m.room == "ok")
    out["tight_rate"] = share(lambda m, s: m.distance <= s.tight_radius)
    out["loc_err_rel"] = statistics.median(m.distance / s.diagonal for m, s in pairs) if pairs else None
    f1s = [s.strict_f1 for s in runs]
    out["strict_f1_worst_run"] = min(f1s) if f1s else None
    out["strict_f1_run_spread"] = (max(f1s) - min(f1s)) if f1s else None
    return out


def bootstrap_indices(n_items: int, samples: int, seed: int) -> list[list[int]]:
    rng = random.Random(seed)
    return [[rng.randrange(n_items) for _ in range(n_items)] for _ in range(samples)]


def percentile(sorted_values: Sequence[float], q: float) -> float:
    if not sorted_values:
        return float("nan")
    pos = (len(sorted_values) - 1) * q
    lo, hi = int(pos), min(int(pos) + 1, len(sorted_values) - 1)
    return sorted_values[lo] + (sorted_values[hi] - sorted_values[lo]) * (pos - lo)


def bootstrap_ci(values: Sequence[float], resamples: list[list[int]], level: float = 0.95
                 ) -> tuple[float, float]:
    means = sorted(sum(values[i] for i in idx) / len(idx) for idx in resamples)
    alpha = (1 - level) / 2
    return percentile(means, alpha), percentile(means, 1 - alpha)


@dataclass
class ModelSummary:
    model: str
    metrics: dict[str, float | None]
    ci: dict[str, tuple[float, float]]
    micro: dict[str, float]
    ops: dict[str, float | None]
    errors: dict[str, Counter]
    n_runs: int
    n_missing: int
    n_invalid_runs: int
    n_invalid_rows: int
    n_nonwindow_rows: int
    poor_run_rate: float
    by_case: dict[str, dict[str, float | None]] = field(default_factory=dict)


def error_counts(scores: Iterable[RunScore]) -> dict[str, Counter]:
    counts = {"fn": Counter(), "fp": Counter(), "mark": Counter(), "width": Counter(), "room": Counter()}
    for s in scores:
        counts["fn"].update(u.reason for u in s.false_negatives)
        counts["fp"].update(u.reason for u in s.false_positives)
        if s.n_invalid:
            counts["fp"]["invalid_row"] += s.n_invalid
        for m in s.matches:
            counts["mark"][m.mark] += 1
            counts["width"][m.width] += 1
            counts["room"][m.room] += 1
    return counts


def _p90(values: list[float]) -> float | None:
    return percentile(sorted(values), 0.9) if values else None


def summarize(scores: Sequence[RunScore], case_names: Sequence[str], cfg: EvalConfig) -> dict[str, ModelSummary]:
    by_model: dict[str, list[RunScore]] = defaultdict(list)
    for s in scores:
        by_model[s.model].append(s)
    resamples = bootstrap_indices(len(case_names), cfg.bootstrap_samples, cfg.bootstrap_seed)
    summaries: dict[str, ModelSummary] = {}
    for model, runs in by_model.items():
        by_case = {c: case_metrics([s for s in runs if s.case == c]) for c in case_names}
        keys = sorted({k for v in by_case.values() for k in v})
        metrics = {k: _mean(by_case[c][k] for c in case_names) for k in keys}
        ci = {}
        for k in CI_METRICS:
            values = [by_case[c][k] for c in case_names]
            if all(v is not None for v in values):
                ci[k] = bootstrap_ci(values, resamples)
        tp = sum(s.spatial_tp for s in runs)
        stp = sum(s.strict_tp for s in runs)
        n_pred = sum(s.n_pred for s in runs)
        n_ref = sum(s.n_ref for s in runs)
        micro = {"strict_f1": 2 * stp / (n_pred + n_ref) if n_pred + n_ref else 1.0,
                 "f1": 2 * tp / (n_pred + n_ref) if n_pred + n_ref else 1.0,
                 "precision": tp / n_pred if n_pred else 0.0, "recall": tp / n_ref if n_ref else 1.0}
        case_times = [by_case[c]["time_sec"] for c in case_names if by_case[c]["time_sec"] is not None]
        case_costs = [by_case[c]["cost_usd"] for c in case_names if by_case[c]["cost_usd"] is not None]
        times = [s.time_sec for s in runs if s.time_sec is not None]
        costs = [s.cost_usd for s in runs if s.cost_usd is not None]
        ops = {"cost_mean": _mean(case_costs), "cost_max": max(costs) if costs else None,
               "time_mean": _mean(case_times), "time_p50": statistics.median(times) if times else None,
               "time_p90": _p90(times), "time_max": max(times) if times else None,
               "cost_total": sum(costs) if costs else None,
               "cost_per_correct_unit": (sum(costs) / stp) if costs and stp else None,
               "calls_with_cost": len(costs), "calls_with_time": len(times)}
        summaries[model] = ModelSummary(
            model=model, metrics=metrics, ci=ci, micro=micro, ops=ops, errors=error_counts(runs),
            n_runs=len(runs), n_missing=sum(s.status == "missing" for s in runs),
            n_invalid_runs=sum(s.status == "invalid" for s in runs),
            n_invalid_rows=sum(s.n_invalid for s in runs), n_nonwindow_rows=sum(s.n_nonwindow for s in runs),
            poor_run_rate=sum(s.strict_f1 < cfg.poor_run_f1 for s in runs) / len(runs), by_case=by_case)
    return summaries


def paired_comparison(a: ModelSummary, b: ModelSummary, case_names: Sequence[str], cfg: EvalConfig,
                      metric: str = "strict_f1") -> dict[str, float]:
    """Difference a - b in a case-level metric, with a paired bootstrap over plans."""
    diffs = [(a.by_case[c][metric] or 0.0) - (b.by_case[c][metric] or 0.0) for c in case_names]
    resamples = bootstrap_indices(len(case_names), cfg.bootstrap_samples, cfg.bootstrap_seed)
    means = sorted(sum(diffs[i] for i in idx) / len(idx) for idx in resamples)
    lo, hi = percentile(means, 0.025), percentile(means, 0.975)
    return {"diff": sum(diffs) / len(diffs), "lo": lo, "hi": hi,
            "p_better": sum(m > 0 for m in means) / len(means),
            "wins": sum(d > 1e-9 for d in diffs), "ties": sum(abs(d) <= 1e-9 for d in diffs),
            "losses": sum(d < -1e-9 for d in diffs)}


# --- What-if analysis: how much would fixing one error family help? --------------------------
WHAT_IF_FIXES = {
    "assembly_width": "unit widths reported as the assembly's overall width",
    "width_other": "other wrong, missing or invented widths",
    "collapsed_assemblies": "missing units of multi-unit openings (assembly collapsed to fewer rows)",
    "missed_openings": "openings missed entirely",
    "mislocation": "placement outside the gate (paired false positive + miss)",
    "extra_units": "duplicate / over-split units at found openings",
    "unexplained_rows": "rows far from any in-scope window (out of scope or hallucinated)",
    "mark_errors": "wrong, omitted or invented marks",
    "room_errors": "wrong, omitted or invented rooms",
}


def _failing_fields(m: MatchedPair, cfg: EvalConfig) -> set[str]:
    bad = set()
    if "mark" in cfg.strict_fields and m.mark != "ok":
        bad.add("mark")
    if "width" in cfg.strict_fields and m.width not in WIDTH_OK:
        bad.add("width_assembly" if m.width == "assembly" else "width_other")
    if "room" in cfg.strict_fields and m.room != "ok":
        bad.add("room")
    return bad


def what_if_strict_f1(s: RunScore, fix: str, cfg: EvalConfig) -> float:
    """Strict F1 of a run if one error family were fixed and nothing else changed."""
    fixed_fields = {"assembly_width": {"width_assembly"}, "width_other": {"width_other"},
                    "mark_errors": {"mark"}, "room_errors": {"room"}}.get(fix, set())
    strict_tp = sum(1 for m in s.matches if not (_failing_fields(m, cfg) - fixed_fields))
    n_pred = s.n_pred
    fn_reason = {"collapsed_assemblies": "assembly_collapsed", "missed_openings": "missed"}.get(fix)
    if fn_reason:
        k = sum(u.reason == fn_reason for u in s.false_negatives)
        strict_tp, n_pred = strict_tp + k, n_pred + k
    fp_reason = {"extra_units": "extra_unit", "unexplained_rows": "no_nearby_reference"}.get(fix)
    if fp_reason:
        n_pred -= sum(u.reason == fp_reason for u in s.false_positives)
    if fix == "mislocation":
        strict_tp += min(sum(u.reason == "mislocated" for u in s.false_positives),
                         sum(u.reason == "mislocated" for u in s.false_negatives))
    total = n_pred + s.n_ref
    return 2 * strict_tp / total if total else 1.0


def what_if_table(scores: Sequence[RunScore], case_names: Sequence[str], cfg: EvalConfig
                  ) -> dict[str, dict[str, float]]:
    """{model: {fix: macro strict F1 after the fix}} plus the baseline under key 'baseline'."""
    out: dict[str, dict[str, float]] = defaultdict(dict)
    models = sorted({s.model for s in scores})
    for model in models:
        runs = [s for s in scores if s.model == model]
        for fix in ("baseline",) + tuple(WHAT_IF_FIXES):
            per_case = []
            for c in case_names:
                case_runs = [s for s in runs if s.case == c]
                vals = [s.strict_f1 if fix == "baseline" else what_if_strict_f1(s, fix, cfg) for s in case_runs]
                per_case.append(sum(vals) / len(vals))
            out[model][fix] = sum(per_case) / len(per_case)
    return dict(out)


# --- Slice: units that share their opening's anchor with other units ------------------------
def shared_anchor_slice(scores: Sequence[RunScore], cases: dict) -> dict[str, dict[str, float | int | None]]:
    """Recall and strict recall per system, split into units sharing an anchor point and all other units.

    Joined or stacked assemblies are recorded as several rows at one anchor; there the location cannot tell
    the units apart. Pooled over all scored runs (units x runs), so plans with more such units weigh more.
    """
    counts: dict[str, dict[str, list[int]]] = defaultdict(lambda: {"shared": [0, 0, 0], "other": [0, 0, 0]})
    for s in scores:
        anchors = Counter((r.x, r.y) for r in cases[s.case].rows)
        slot = counts[s.model]
        for m in s.matches:
            c = slot["shared" if anchors[(m.ref.x, m.ref.y)] > 1 else "other"]
            c[0] += 1
            c[1] += 1
            c[2] += m.strict
        for u in s.false_negatives:
            slot["shared" if anchors[(u.row.x, u.row.y)] > 1 else "other"][0] += 1
    out = {}
    for model, slot in counts.items():
        row: dict[str, float | int | None] = {}
        for name, (n, found, strict) in slot.items():
            row[f"{name}_units"] = n
            row[f"{name}_recall"] = found / n if n else None
            row[f"{name}_strict_recall"] = strict / n if n else None
        out[model] = row
    return out
