"""Load, score and aggregate every system output with one fixed configuration."""
from __future__ import annotations

from dataclasses import dataclass, field, replace
from pathlib import Path

from .aggregate import ModelSummary, percentile, summarize, what_if_table
from .config import EvalConfig
from .data import Case, Issue, ModelOutputs, RunOutput, load_cases, load_models
from .decision import ReviewCosts, add_review_economics, review_minutes
from .matching import associate
from .scoring import RunScore, score_run


@dataclass
class Evaluation:
    config: EvalConfig
    review_costs: ReviewCosts
    data_root: Path
    cases: dict[str, Case]
    models: dict[str, ModelOutputs]
    issues: list[Issue]
    scores: list[RunScore]
    summaries: dict[str, ModelSummary]
    what_if: dict[str, dict[str, float]] = field(default_factory=dict)

    @property
    def case_names(self) -> list[str]:
        return sorted(self.cases)

    def ranked_models(self, metric: str = "strict_f1") -> list[str]:
        return sorted(self.summaries, key=lambda m: -(self.summaries[m].metrics.get(metric) or 0.0))

    def score(self, model: str, case: str, run_id: int) -> RunScore | None:
        """The score of one run, or None when that system, plan or run is not part of this evaluation."""
        return next((s for s in self.scores if (s.model, s.case, s.run_id) == (model, case, run_id)), None)


def score_all(cases: dict[str, Case], models: dict[str, ModelOutputs], cfg: EvalConfig) -> list[RunScore]:
    scores = []
    for model in sorted(models):
        for (case_name, run_id), run in sorted(models[model].runs.items()):
            scores.append(score_run(run, cases[case_name], cfg))
    return scores


def evaluate(ref_dir: Path, pred_dir: Path, cfg: EvalConfig | None = None,
             review_costs: ReviewCosts | None = None) -> Evaluation:
    cfg = cfg or EvalConfig()
    review_costs = review_costs or ReviewCosts()
    cases = load_cases(Path(ref_dir))
    models, issues = load_models(Path(pred_dir), cases, cfg.expected_runs, cfg.window_kinds)
    scores = score_all(cases, models, cfg)
    names = sorted(cases)
    summaries = summarize(scores, names, cfg)
    add_review_economics(summaries, scores, names, review_costs)
    return Evaluation(config=cfg, review_costs=review_costs, data_root=Path(ref_dir).resolve().parent,
                      cases=cases, models=models, issues=issues, scores=scores, summaries=summaries,
                      what_if=what_if_table(scores, names, cfg))


# --- Sensitivity of the conclusions to evaluator choices ----------------------------------
def _variants(cfg: EvalConfig) -> list[tuple[str, str, EvalConfig]]:
    variants = [("default", "default configuration", cfg)]
    for g in cfg.gate_sweep:
        if abs(g - cfg.gate_frac) > 1e-12:
            variants.append((f"gate_{g:g}", f"location gate {g * 100:g}% of the plan diagonal",
                             replace(cfg, gate_frac=g)))
    variants += [
        ("no_attr_tiebreak", "matching by distance only (attribute penalty 0)", replace(cfg, attr_penalty=0.0)),
        ("max_cardinality", "maximum-cardinality matching inside the gate", replace(cfg, unmatched_cost=100.0)),
        ("exact_widths", "widths must be exact to 1/8 in", replace(cfg, width_abs_tol_in=cfg.width_exact_tol_in,
                                                                     width_rel_tol=0.0)),
        ("loose_widths", "widths within max(3 in, 5%)", replace(cfg, width_abs_tol_in=3.0, width_rel_tol=0.05)),
        ("no_room", "room not required for a correct row", replace(cfg, strict_fields=("mark", "width"))),
        ("location_only", "only location required (maximum-cardinality location matching)",
         replace(cfg, strict_fields=(), attr_penalty=0.0, unmatched_cost=100.0)),
    ]
    return variants


def sensitivity(ev: Evaluation) -> list[dict]:
    """Macro strict F1 and rank of every system under alternative evaluator settings."""
    rows = []
    names = ev.case_names
    for key, description, cfg in _variants(ev.config):
        scores = ev.scores if key == "default" else score_all(ev.cases, ev.models, cfg)
        summaries = summarize(scores, names, replace(cfg, bootstrap_samples=1))
        ranked = sorted(summaries, key=lambda m: -(summaries[m].metrics["strict_f1"] or 0.0))
        row = {"variant": key, "description": description}
        for model, s in summaries.items():
            row[f"{model}"] = s.metrics["strict_f1"]
            row[f"{model}_micro"] = s.micro["strict_f1"]
        row["ranking"] = " > ".join(ranked)
        rows.append(row)
    return rows


# --- What if each plan were run twice and the two outputs merged? -------------------------
def merge_runs(first: RunOutput, second: RunOutput, case: Case, cfg: EvalConfig) -> RunOutput:
    """The first run's rows plus the second run's window rows that match none of them.

    Rows are paired with the scoring association (same gate and attribute penalty), so a unit both runs
    report is kept once. Both runs are paid for; run in parallel, the slower one sets the latency. If
    either run reports no cost (or no time), the merged cost (or latency) is unknown rather than partial.
    A missing or invalid run contributes nothing.
    """
    usable = [r for r in (first, second) if r.status == "ok"]
    if len(usable) < 2:
        return usable[0] if usable else first
    kinds = {k.lower() for k in cfg.window_kinds}
    w1 = [r for r in first.rows if r.kind.lower() in kinds]
    w2 = [r for r in second.rows if r.kind.lower() in kinds]
    matched = {i for i, _ in associate(w2, w1, cfg.gate_frac * case.diagonal, cfg)}
    extra = [r for i, r in enumerate(w2) if i not in matched]
    costs = [r.cost_usd for r in usable]
    times = [r.time_sec for r in usable]
    return replace(first, rows=list(first.rows) + extra,
                   invalid_rows=first.invalid_rows + second.invalid_rows,
                   cost_usd=None if None in costs else sum(costs),
                   time_sec=None if None in times else max(times))


def merged_runs_table(ev: Evaluation) -> list[dict]:
    """Per system: macro metrics of the two-run merge against the single-run averages."""
    if len(ev.config.expected_runs) < 2:
        return []
    r1, r2 = ev.config.expected_runs[:2]
    rows = []
    for model in ev.ranked_models():
        runs = ev.models[model].runs
        per_case = []
        for name in ev.case_names:
            first = runs.get((name, r1)) or RunOutput(model, name, r1, [], status="missing")
            second = runs.get((name, r2)) or RunOutput(model, name, r2, [], status="missing")
            merged = merge_runs(first, second, ev.cases[name], ev.config)
            s = score_run(merged, ev.cases[name], ev.config)
            added = len(merged.rows) - len(first.rows)  # a missing run has no rows
            per_case.append((s, added, merged.cost_usd, merged.time_sec, review_minutes(s, ev.review_costs)))
        n = len(per_case)
        summary = ev.summaries[model]
        minutes = sum(x[4] for x in per_case) / n
        costs = [x[2] for x in per_case if x[2] is not None]
        api = sum(costs) / len(costs) if costs else None  # unknown stays unknown, as for single runs
        times = sorted(x[3] for x in per_case if x[3] is not None)
        rows.append({
            "system": model,
            "strict_f1_single": summary.metrics["strict_f1"],
            "strict_f1_merged": sum(x[0].strict_f1 for x in per_case) / n,
            "precision_merged": sum(x[0].precision for x in per_case) / n,
            "recall_merged": sum(x[0].recall for x in per_case) / n,
            "rows_added_per_plan": sum(x[1] for x in per_case) / n,
            "api_usd_per_plan_merged": api,
            "time_mean_single": summary.ops.get("time_mean"),
            "time_mean_merged": sum(times) / len(times) if times else None,
            "time_p90_single": summary.ops.get("time_p90"),
            "time_p90_merged": percentile(times, 0.9) if times else None,
            "review_minutes_merged": minutes,
            "expected_usd_per_plan_single": summary.ops["expected_total_usd"],
            "expected_usd_per_plan_merged": (None if api is None
                                             else api + minutes * ev.review_costs.labor_usd_per_hour / 60),
        })
    return rows
