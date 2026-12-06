"""Result files: machine-readable tables plus a generated Markdown summary."""
from __future__ import annotations

import csv
from collections import Counter
import json
import os
import platform
from pathlib import Path
from typing import Iterable

from . import __version__
from .aggregate import WHAT_IF_FIXES, paired_comparison, run_metrics, shared_anchor_slice
from .decision import PRIMARY, SCENARIOS, breakeven_labor_rates, decision_map, select
from .matching import MARK_CATEGORIES, ROOM_CATEGORIES, WIDTH_CATEGORIES
from .pipeline import Evaluation, merged_runs_table, sensitivity
from .scoring import FN_REASONS, FP_REASONS
from .viz import viewer_link, write_viewer


def fmt(value, digits: int = 3) -> str:
    if value is None:
        return "–"
    if isinstance(value, float):
        return f"{value:.{digits}f}"
    return str(value)


def pct(value, digits: int = 1) -> str:
    return "–" if value is None else f"{100 * value:.{digits}f}%"


def _table(headers: list[str], rows: Iterable[list]) -> str:
    lines = ["| " + " | ".join(headers) + " |", "|" + "|".join("---" for _ in headers) + "|"]
    lines += ["| " + " | ".join(str(c) for c in r) + " |" for r in rows]
    return "\n".join(lines)


def _write_csv(path: Path, rows: list[dict]) -> None:
    keys: list[str] = []
    for r in rows:
        keys += [k for k in r if k not in keys]
    with path.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=keys)
        writer.writeheader()
        for r in rows:
            writer.writerow({k: (round(v, 6) if isinstance(v, float) else v) for k, v in r.items()})


# --- tables ---------------------------------------------------------------------------------
def per_run_rows(ev: Evaluation) -> list[dict]:
    rows = []
    for s in ev.scores:
        r = {"model": s.model, "case": s.case, "run_id": s.run_id, "status": s.status}
        r.update(run_metrics(s))
        r["n_nonwindow"], r["n_invalid"] = s.n_nonwindow, s.n_invalid
        for reason in FN_REASONS:
            r[f"fn_{reason}"] = sum(u.reason == reason for u in s.false_negatives)
        for reason in FP_REASONS:
            r[f"fp_{reason}"] = (s.n_invalid if reason == "invalid_row"
                                 else sum(u.reason == reason for u in s.false_positives))
        rows.append(r)
    return rows


def per_case_rows(ev: Evaluation) -> list[dict]:
    rows = []
    for model in ev.ranked_models():
        for case, metrics in ev.summaries[model].by_case.items():
            rows.append({"model": model, "case": case, "project_group": ev.cases[case].project_group, **metrics})
    return rows


def leaderboard_rows(ev: Evaluation) -> list[dict]:
    rows = []
    for model in ev.ranked_models():
        s = ev.summaries[model]
        r = {"model": model, "runs": s.n_runs, "missing_runs": s.n_missing, "invalid_runs": s.n_invalid_runs,
             "invalid_rows": s.n_invalid_rows, "nonwindow_rows": s.n_nonwindow_rows, "poor_run_rate": s.poor_run_rate}
        r.update({k: v for k, v in s.metrics.items()})
        for k, (lo, hi) in s.ci.items():
            r[f"{k}_ci_lo"], r[f"{k}_ci_hi"] = lo, hi
        r.update({f"micro_{k}": v for k, v in s.micro.items()})
        r.update(s.ops)
        rows.append(r)
    return rows


def association_rows(ev: Evaluation, errors_only: bool) -> list[dict]:
    rows = []
    for s in ev.scores:
        base = {"model": s.model, "case": s.case, "run_id": s.run_id}
        for m in s.matches:
            if errors_only and m.strict:
                continue
            rows.append({**base, "outcome": "matched" if m.strict else "field_error", "reason": ";".join(
                f"{f}:{c}" for f, c in (("mark", m.mark), ("width", m.width), ("room", m.room))
                if c not in ("ok", "exact", "close")), "x": m.pred.x, "y": m.pred.y, "distance_px": m.distance,
                "pred_mark": m.pred.mark, "pred_width_in": m.pred.width_in, "pred_room": m.pred.room,
                "ref_x": m.ref.x, "ref_y": m.ref.y, "ref_mark": m.ref.mark, "ref_width_in": m.ref.width_in,
                "ref_room": m.ref.room, "detail": ""})
        for kind, items in (("false_positive", s.false_positives), ("false_negative", s.false_negatives)):
            for u in items:
                is_pred = kind == "false_positive"
                rows.append({**base, "outcome": kind, "reason": u.reason, "x": u.row.x, "y": u.row.y,
                             "distance_px": None,
                             "pred_mark": u.row.mark if is_pred else None,
                             "pred_width_in": u.row.width_in if is_pred else None,
                             "pred_room": u.row.room if is_pred else None,
                             "ref_x": None if is_pred else u.row.x, "ref_y": None if is_pred else u.row.y,
                             "ref_mark": None if is_pred else u.row.mark,
                             "ref_width_in": None if is_pred else u.row.width_in,
                             "ref_room": None if is_pred else u.row.room, "detail": u.detail})
    return rows


# --- Markdown summary -------------------------------------------------------------------------
def summary_markdown(ev: Evaluation, sens: list[dict], merged: list[dict] | None = None) -> str:
    cfg, ranked = ev.config, ev.ranked_models()
    S = ev.summaries
    n_units = sum(len(c.rows) for c in ev.cases.values())
    out = ["# Window takeoff evaluation: generated results", "",
           f"Evaluator {__version__}, Python {platform.python_version()}. {len(ev.cases)} plans, {n_units} reference "
           f"units, {len(S)} systems, {len(ev.scores)} scored runs. Every number below is regenerated by "
           "`python -m takeoff_eval`; parameters are in `config.json`.", ""]

    errors = [i for i in ev.issues if i.severity == "error"]
    warnings = [i for i in ev.issues if i.severity == "warning"]
    out += ["## Input validation", "",
            f"{len(errors)} errors and {len(warnings)} warnings (details in `issues.csv`). Missing or invalid "
            "outputs are scored as empty takeoffs and listed here; unusable rows count as false positives.", ""]
    out.append(_table(["System", "File", "Runs scored", "Missing runs", "Invalid runs", "Invalid rows",
                       "Rows of other kinds (ignored)"],
                      [[m, Path(ev.models[m].path).name, S[m].n_runs, S[m].n_missing, S[m].n_invalid_runs,
                        S[m].n_invalid_rows, S[m].n_nonwindow_rows] for m in ranked]))
    for i in errors[:20]:
        out.append(f"- **{i.source}** {i.model or ''} {i.case or ''} {i.run_id or ''}: {i.message}")
    out.append("")

    out += ["## Leaderboard", "",
            f"Macro average over the {len(ev.cases)} plans (each plan's value is the mean of its runs); 95% "
            f"bootstrap interval over plans ({cfg.bootstrap_samples} resamples). **Strict F1** counts a row as correct "
            f"only if it is placed at a reference unit (gate {cfg.gate_frac * 100:g}% of the plan diagonal) and its "
            f"{', '.join(cfg.strict_fields)} are correct. Expected cost = API cost + estimator review time "
            f"at ${ev.review_costs.labor_usd_per_hour:.0f}/h.", ""]
    def _ci_str(summary, key: str) -> str:
        ci = summary.ci.get(key)
        return f"[{fmt(ci[0])}, {fmt(ci[1])}]" if ci else "–"

    out.append(_table(
        ["System", "Strict F1 [95% CI]", "Detection F1", "Precision", "Recall", "Order F1", "TakeoffBench",
         "Count error", "Poor runs", "API $/plan", "Latency mean / p90 (s)", "Review min/plan", "Expected $/plan"],
        [[f"**{m}**", f"**{fmt(S[m].metrics['strict_f1'])}** {_ci_str(S[m], 'strict_f1')}",
          fmt(S[m].metrics["f1"]), fmt(S[m].metrics["precision"]),
          fmt(S[m].metrics["recall"]), fmt(S[m].metrics["order_f1"]), fmt(S[m].metrics["tb_composite"]),
          pct(S[m].metrics["abs_count_error_rel"]),
          pct(S[m].poor_run_rate, 0), fmt(S[m].ops["cost_mean"], 3),
          f"{fmt(S[m].ops['time_mean'], 0)} / {fmt(S[m].ops['time_p90'], 0)}", fmt(S[m].ops["review_minutes"], 1),
          fmt(S[m].ops["expected_total_usd"], 2)] for m in ranked]))
    out += ["", "*Detection F1*, *Precision* and *Recall* count a unit as found when it has an attribute-aware pair, "
            f"or when a leftover row inside the {cfg.gate_frac * 100:g}% location gate was rejected only for its fields "
            "(error class *mislocated*, paired one-to-one); duplicates at found units never count. *Order F1* ignores location: "
            "it compares the (mark, width) quantities a purchase order would contain. *TakeoffBench* (`Coverage^0.4 * P@.25^0.6`; "
            "`tb_coverage` and `tb_p25` in the CSVs) is a deterministic (mark, width) spec-rollup analogue of TakeoffBench-v1 "
            "(Chicelli et al., 2026): share of reference specs found combined with the share of found specs within 25% of reference "
            "quantity. *Count error* is the mean "
            "absolute count difference relative to the reference count. *Poor runs* is the share of runs with strict "
            f"F1 below {cfg.poor_run_f1}.", ""]

    out += ["## Field accuracy on found units", ""]
    out.append(_table(
        ["System", "Mark", "Width (tolerant)", "Width (exact)", "Room", "Tight placement", "Median placement error",
         "Micro strict F1"],
        [[m, pct(S[m].metrics["mark_acc"]), pct(S[m].metrics["width_acc"]), pct(S[m].metrics["width_exact_acc"]),
          pct(S[m].metrics["room_acc"]), pct(S[m].metrics["tight_rate"]),
          f"{pct(S[m].metrics['loc_err_rel'], 2)} of diag", fmt(S[m].micro["strict_f1"])] for m in ranked]))
    out += ["", f"Width tolerant = within max({cfg.width_abs_tol_in:g} in, {cfg.width_rel_tol * 100:g}%); exact = "
            f"within {cfg.width_exact_tol_in} in. Tight placement = within {cfg.tight_frac * 100:g}% of the diagonal.", ""]

    out += ["## Paired comparisons (strict F1)", "",
            "Difference between systems on the same plans; interval and P(better) from the paired bootstrap.", ""]
    rows = []
    for i, a in enumerate(ranked):
        for b in ranked[i + 1:]:
            p = paired_comparison(S[a], S[b], ev.case_names, cfg)
            rows.append([f"{a} vs {b}", f"{p['diff']:+.3f}", f"[{p['lo']:+.3f}, {p['hi']:+.3f}]", f"{p['p_better']:.2f}",
                         f"{p['wins']}/{p['ties']}/{p['losses']}"])
    out.append(_table(["Pair", "Mean difference", "95% CI", "P(first better)", "Plans won/tied/lost"], rows))
    out.append("")

    out += ["## Deployment decision", ""]
    rows = []
    for sc in SCENARIOS:
        res = select(S, sc)
        rows.append([("**" + sc.name + "**") if sc.key == PRIMARY else sc.name, sc.rationale,
                     f"**{res['winner']}**" if res["winner"] else "none",
                     " > ".join(res["ranking"]) or "–",
                     "; ".join(f"{m}: {why}" for m, why in sorted(res["excluded"].items())) or "–"])
    out.append(_table(["Objective", "Assumption", "Choice", "Eligible ranking", "Excluded"], rows))
    for constraint, label, unit in (("time_p90", "p90 latency cap", "s"), ("cost_mean", "API cost cap", "$/plan")):
        intervals = decision_map(S, constraint)
        text = "; ".join(f"from {iv['from']:.3f} {unit}: **{iv['winner']}**" if unit == "$/plan"
                         else f"from {iv['from']:.0f} {unit}: **{iv['winner']}**" for iv in intervals)
        out += ["", f"Winner on expected cost as the {label} is relaxed: {text}."]
    out += ["", "Break-even estimator rate: the labor cost per hour above which the pricier system's saved review "
            "time pays for its extra API cost.", ""]
    out.append(_table(["Pricier", "Cheaper", "Extra API $/plan", "Review min saved/plan", "Break-even $/h"],
                      [[r["pricier"], r["cheaper"], f"{r['extra_api_usd']:.3f}", f"{r['minutes_saved']:.1f}",
                        f"{r['breakeven_usd_per_hour']:.2f}"] for r in breakeven_labor_rates(S)]))
    rc = ev.review_costs
    out += ["", f"Review-time assumptions: missed unit {rc.minutes_missed_unit:g} min, spurious row "
            f"{rc.minutes_spurious_unit:g} min, width fix {rc.minutes_width_fix:g} min, mark fix {rc.minutes_mark_fix:g} "
            f"min, room fix {rc.minutes_room_fix:g} min.", ""]

    out += ["## Error taxonomy (counts over all runs)", ""]
    out.append(_table(["System"] + [f"FN {r}" for r in FN_REASONS] + [f"FP {r}" for r in FP_REASONS],
                      [[m] + [S[m].errors["fn"].get(r, 0) for r in FN_REASONS]
                       + [S[m].errors["fp"].get(r, 0) for r in FP_REASONS] for m in ranked]))
    out.append("")
    out.append(_table(["System"] + [f"width {c}" for c in WIDTH_CATEGORIES] + [f"mark {c}" for c in MARK_CATEGORIES[1:]]
                      + [f"room {c}" for c in ROOM_CATEGORIES[1:]],
                      [[m] + [S[m].errors["width"].get(c, 0) for c in WIDTH_CATEGORIES]
                       + [S[m].errors["mark"].get(c, 0) for c in MARK_CATEGORIES[1:]]
                       + [S[m].errors["room"].get(c, 0) for c in ROOM_CATEGORIES[1:]] for m in ranked]))
    out.append("")

    sl = shared_anchor_slice(ev.scores, ev.cases)
    n_shared = sum(n for c in ev.cases.values() for n in Counter((r.x, r.y) for r in c.rows).values() if n > 1)
    out += ["## Units sharing an opening anchor (joined or stacked assemblies)", "",
            f"{n_shared} of {n_units} reference units share their anchor point with another unit. Recall pooled "
            "over all runs; strict recall also requires mark, width and room.", ""]
    if n_shared:
        out.append(_table(["System", "Recall, shared anchor", "Strict recall, shared anchor", "Recall, other units",
                           "Strict recall, other units"],
                          [[m, fmt(sl[m]["shared_recall"]), fmt(sl[m]["shared_strict_recall"]),
                            fmt(sl[m]["other_recall"]), fmt(sl[m]["other_strict_recall"])] for m in ranked]))
        out.append("")

    out += ["## What if one error family were fixed? (macro strict F1)", ""]
    fixes = list(WHAT_IF_FIXES)
    out.append(_table(["Fix"] + ranked, [[f"baseline", *[fmt(ev.what_if[m]["baseline"]) for m in ranked]]] +
                      [[WHAT_IF_FIXES[f], *[f"{fmt(ev.what_if[m][f])} ({ev.what_if[m][f] - ev.what_if[m]['baseline']:+.3f})"
                                            for m in ranked]] for f in fixes]))
    out.append("")

    if merged:
        out += ["## What if each plan were run twice and the outputs merged?", "",
                "Merged takeoff = run 1 plus the run-2 rows that match no run-1 row (the scoring association pairs "
                "them). API cost doubles; run in parallel, wall-clock latency is the slower of the two calls "
                "(max of the pair), raising mean and p90 latency slightly.", ""]
        out.append(_table(["System", "Strict F1, one run", "Strict F1, merged", "Precision, merged", "Recall, merged",
                           "Rows added/plan", "API $/plan, merged", "Latency mean / p90 (s), merged",
                           "Review min/plan, merged", "Expected $/plan, one run -> merged"],
                          [[r["system"], fmt(r["strict_f1_single"]), fmt(r["strict_f1_merged"]),
                            fmt(r["precision_merged"]), fmt(r["recall_merged"]), fmt(r["rows_added_per_plan"], 1),
                            fmt(r["api_usd_per_plan_merged"]),
                            f"{fmt(r['time_mean_merged'], 0)} / {fmt(r['time_p90_merged'], 0)}",
                            fmt(r["review_minutes_merged"], 1),
                            f"{fmt(r['expected_usd_per_plan_single'], 2)} -> {fmt(r['expected_usd_per_plan_merged'], 2)}"]
                           for r in merged]))
        out.append("")

    out += ["## Per-plan strict F1 (detection F1 in parentheses)", ""]
    out.append(_table(["Plan", "Units"] + ranked,
                      [[c, len(ev.cases[c].rows)] + [f"{fmt(S[m].by_case[c]['strict_f1'], 2)} "
                                                     f"({fmt(S[m].by_case[c]['f1'], 2)})" for m in ranked]
                       for c in ev.case_names]))
    out.append("")

    out += ["## Run-to-run stability", ""]
    out.append(_table(["System", "Mean run-to-run strict F1 gap", "Worst run strict F1", "Worst plan (mean of runs)"],
                      [[m, fmt(S[m].metrics["strict_f1_run_spread"]),
                        fmt(min((s.strict_f1 for s in ev.scores if s.model == m), default=None)),
                        min(ev.case_names, key=lambda c: S[m].by_case[c]["strict_f1"] or 0.0)] for m in ranked]))
    out.append("")

    out += ["## Sensitivity of the ranking to evaluator choices (macro strict F1)", ""]
    out.append(_table(["Variant"] + ranked + ["Ranking"],
                      [[r["description"]] + [fmt(r[m]) for m in ranked] + [r["ranking"]] for r in sens]))
    if ranked and ev.case_names:
        out += ["", "Open `viewer.html` (from this folder, inside the repository) to inspect any run on its plan, e.g. "
                f"[{ranked[0]} on {ev.case_names[0]}]({viewer_link(ranked[0], ev.case_names[0], 1)}).", ""]
    return "\n".join(out)


def write_outputs(ev: Evaluation, out_dir: Path, figures: bool = False) -> list[Path]:
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    written = []

    def save_csv(name: str, rows: list[dict]) -> None:
        _write_csv(out_dir / name, rows)
        written.append(out_dir / name)

    figure_paths: list[Path] = []
    if figures:  # first, so that a skipped figure is listed in issues.csv and counted in the summary
        from .figures import render_figures
        figure_paths = render_figures(ev, out_dir / "figures")

    save_csv("leaderboard.csv", leaderboard_rows(ev))
    save_csv("per_run.csv", per_run_rows(ev))
    save_csv("per_case.csv", per_case_rows(ev))
    save_csv("errors.csv", association_rows(ev, errors_only=True))
    save_csv("associations.csv", association_rows(ev, errors_only=False))
    save_csv("issues.csv", [vars(i) for i in ev.issues] or [{"severity": "", "source": "", "message": "no issues"}])
    sens = sensitivity(ev)
    save_csv("sensitivity.csv", sens)
    what_if = [{"system": m, **v} for m, v in ev.what_if.items()]
    save_csv("what_if.csv", what_if)
    save_csv("shared_anchor_slice.csv", [{"system": m, **v} for m, v in shared_anchor_slice(ev.scores, ev.cases).items()])
    merged = merged_runs_table(ev)
    if merged:
        save_csv("merged_runs.csv", merged)

    def _rel_system_path(raw: str) -> str:
        try:
            return os.path.relpath(Path(raw).resolve(), ev.data_root).replace("\\", "/")
        except ValueError:
            return Path(raw).name

    config = {"evaluator_version": __version__, "python": platform.python_version(),
              "eval_config": ev.config.to_dict(), "review_costs": ev.review_costs.to_dict(),
              "scenarios": [vars(s) for s in SCENARIOS],
              "systems": {m: _rel_system_path(o.path) for m, o in ev.models.items()},
              "cases": {c: {"plan": v.plan_path, "plan_size": v.plan_size, "units": len(v.rows)}
                        for c, v in ev.cases.items()}}
    (out_dir / "config.json").write_text(json.dumps(config, indent=2, default=str), encoding="utf-8")
    written.append(out_dir / "config.json")
    (out_dir / "summary.md").write_text(summary_markdown(ev, sens, merged), encoding="utf-8")
    written.append(out_dir / "summary.md")
    written.append(write_viewer(ev, out_dir))
    return written + figure_paths
