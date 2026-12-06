"""Command line: python -m takeoff_eval [options]

Scores every model file in --preds against every reference in --refs and writes the results to --out.
"""
from __future__ import annotations

import argparse
import sys
from dataclasses import replace
from pathlib import Path

from .config import EvalConfig
from .decision import PRIMARY, SCENARIOS, ReviewCosts, select
from .pipeline import evaluate
from .report import fmt, write_outputs

ROOT = Path(__file__).resolve().parent.parent


def parse_args(argv=None) -> argparse.Namespace:
    d = EvalConfig()
    p = argparse.ArgumentParser(prog="python -m takeoff_eval", description=__doc__,
                                formatter_class=argparse.ArgumentDefaultsHelpFormatter)
    p.add_argument("--refs", type=Path, default=ROOT / "ground_truth", help="reference JSON folder")
    p.add_argument("--preds", type=Path, default=ROOT / "model_outputs", help="folder of model files (*.json)")
    p.add_argument("--out", type=Path, default=ROOT / "results", help="output folder")
    p.add_argument("--gate-frac", type=float, default=d.gate_frac, help="location gate, fraction of plan diagonal")
    p.add_argument("--attr-penalty", type=float, default=d.attr_penalty, help="match cost per disagreeing field")
    p.add_argument("--unmatched-cost", type=float, default=d.unmatched_cost, help="cost of one unmatched row")
    p.add_argument("--width-abs-tol", type=float, default=d.width_abs_tol_in, help="width tolerance, inches")
    p.add_argument("--width-rel-tol", type=float, default=d.width_rel_tol, help="width tolerance, fraction")
    p.add_argument("--strict-fields", default=",".join(d.strict_fields),
                   help="fields required for a fully correct row (comma list of mark,width,room)")
    p.add_argument("--runs", default=",".join(map(str, d.expected_runs)), help="run ids expected per plan")
    p.add_argument("--bootstrap", type=int, default=d.bootstrap_samples, help="bootstrap resamples")
    p.add_argument("--seed", type=int, default=d.bootstrap_seed, help="bootstrap seed")
    p.add_argument("--labor-rate", type=float, default=ReviewCosts().labor_usd_per_hour,
                   help="estimator cost, USD per hour")
    p.add_argument("--figures", action="store_true", help="also render the report figures (needs Pillow)")
    return p.parse_args(argv)


def main(argv=None) -> int:
    a = parse_args(argv)
    fields = tuple(f.strip() for f in a.strict_fields.split(",") if f.strip())
    unknown = set(fields) - {"mark", "width", "room"}
    if unknown:
        sys.exit(f"unknown strict field(s): {', '.join(sorted(unknown))}")
    cfg = replace(EvalConfig(), gate_frac=a.gate_frac, attr_penalty=a.attr_penalty, unmatched_cost=a.unmatched_cost,
                  width_abs_tol_in=a.width_abs_tol, width_rel_tol=a.width_rel_tol, strict_fields=fields,
                  expected_runs=tuple(int(r) for r in a.runs.split(",") if r.strip()),
                  bootstrap_samples=a.bootstrap, bootstrap_seed=a.seed)
    ev = evaluate(a.refs, a.preds, cfg, ReviewCosts(labor_usd_per_hour=a.labor_rate))
    written = write_outputs(ev, a.out, figures=a.figures)

    errors = sum(i.severity == "error" for i in ev.issues)
    print(f"{len(ev.cases)} plans, {len(ev.models)} systems, {len(ev.scores)} runs scored; "
          f"{errors} input errors, {len(ev.issues) - errors} warnings (see issues.csv)")
    print(f"{'system':>8} {'strict F1':>10} {'95% CI':>15} {'det. F1':>8} {'recall':>7} {'API $':>7} "
          f"{'p90 s':>6} {'review min':>10}")
    for m in ev.ranked_models():
        s = ev.summaries[m]
        ci = s.ci.get("strict_f1")
        ci_str = f"[{ci[0]:.3f}, {ci[1]:.3f}]" if ci else "-"
        print(f"{m:>8} {fmt(s.metrics['strict_f1']):>10} {ci_str:>15} {fmt(s.metrics['f1']):>8} "
              f"{fmt(s.metrics['recall']):>7} {fmt(s.ops['cost_mean'], 3):>7} {fmt(s.ops['time_p90'], 0):>6} "
              f"{fmt(s.ops['review_minutes'], 1):>10}")
    primary = next(sc for sc in SCENARIOS if sc.key == PRIMARY)
    print(f"Choice under the primary objective ({primary.name}): {select(ev.summaries, primary)['winner']}")
    print(f"Wrote {len(written)} files to {a.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
