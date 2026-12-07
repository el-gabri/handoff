"""System 4 + unmatched System 7: the zero-training hybrid quoted in the slides and REPORT_SHORT.md.

System 4 and System 7 run in parallel. The merge keeps every System 4 row and appends the System 7 window
rows that match none of them, using the evaluator's own association (takeoff_eval.pipeline.merge_runs with
attr_penalty 0.1 and unmatched_cost 1.0; the scoring default 0.5 gives the same result on this data).
Each System 4 call is merged with both System 7 calls of its plan (40 merges). For comparison, each System 4
call is also merged with the other System 4 call (4 + 4, both orders: 20 merges; one order of it is
results/merged_runs.csv). Merged runs are scored with the default configuration and costed with the
evaluator's ReviewCosts. Costs, latencies and run-to-run variation are simulated, so this is a cross-run
simulation, not a measured ensemble.

    python analysis/hybrid_4_7.py
"""
from __future__ import annotations

import sys
from collections import defaultdict
from dataclasses import replace
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from takeoff_eval.aggregate import percentile  # noqa: E402
from takeoff_eval.config import EvalConfig  # noqa: E402
from takeoff_eval.data import load_cases, load_models  # noqa: E402
from takeoff_eval.decision import ReviewCosts, review_minutes  # noqa: E402
from takeoff_eval.matching import WIDTH_OK  # noqa: E402
from takeoff_eval.pipeline import merge_runs  # noqa: E402
from takeoff_eval.scoring import score_run  # noqa: E402

COLUMNS = ("strict_f1", "f1", "precision", "recall", "takeoffbench", "review_min", "api_usd", "expected_usd")


def evaluate(merges, cases, cfg, costs, persistent):
    """Macro metrics (mean over a plan's merges, then over plans) plus pooled counts for (plan, base, merged)."""
    per_plan = defaultdict(list)
    times, counts = [], defaultdict(int)
    for plan, base, merged in merges:
        s = score_run(merged, cases[plan], cfg)
        minutes = review_minutes(s, costs)
        per_plan[plan].append({"strict_f1": s.strict_f1, "f1": s.f1, "precision": s.precision, "recall": s.recall,
                               "takeoffbench": s.tb_composite, "review_min": minutes, "api_usd": merged.cost_usd,
                               "expected_usd": merged.cost_usd + minutes * costs.labor_usd_per_hour / 60})
        times.append(merged.time_sec)
        added = {id(r) for r in merged.rows[len(base.rows):]}
        found = {id(m.ref): m for m in s.matches}
        counts["merges"] += 1
        counts["perfect"] += s.strict_f1 == 1.0
        counts["rows_added"] += len(added)
        counts["added_wrong_width"] += sum(1 for m in s.matches if id(m.pred) in added and m.width not in WIDTH_OK)
        counts["added_false_pos"] += sum(1 for u in s.false_positives if id(u.row) in added)
        counts["persistent_seen"] += len(persistent[plan])
        counts["persistent_found"] += sum(1 for ref in persistent[plan] if ref in found)
        counts["persistent_strict"] += sum(1 for ref in persistent[plan] if ref in found and found[ref].strict)
    macro = {k: sum(sum(d[k] for d in runs) / len(runs) for runs in per_plan.values()) / len(per_plan)
             for k in COLUMNS}
    macro["p90_s"] = percentile(sorted(times), 0.9)
    return macro, counts


def main() -> None:
    cfg, costs = EvalConfig(), ReviewCosts()
    merge_cfg = replace(cfg, unmatched_cost=1.0)
    cases = load_cases(ROOT / "ground_truth")
    models, _ = load_models(ROOT / "model_outputs", cases)
    s4, s7 = models["4"].runs, models["7"].runs
    r1, r2 = cfg.expected_runs[:2]

    # Reference units System 4 misses in both of its calls on a plan.
    persistent = {}
    for plan, case in cases.items():
        missed = [{id(u.row) for u in score_run(s4[(plan, r)], case, cfg).false_negatives} for r in (r1, r2)]
        persistent[plan] = missed[0] & missed[1]

    variants = {
        "4 (one call)": [(p, s4[(p, i)], s4[(p, i)]) for p in cases for i in (r1, r2)],
        "4 + 4": [(p, s4[(p, i)], merge_runs(s4[(p, i)], s4[(p, j)], cases[p], merge_cfg))
                  for p in cases for i, j in ((r1, r2), (r2, r1))],
        "4 + 7": [(p, s4[(p, i)], merge_runs(s4[(p, i)], s7[(p, j)], cases[p], merge_cfg))
                  for p in cases for i in (r1, r2) for j in (r1, r2)],
    }
    print(f"{'variant':13s}" + "".join(f"{c:>13s}" for c in COLUMNS + ("p90_s",)) + f"{'perfect':>9s}")
    results = {}
    for name, merges in variants.items():
        macro, counts = evaluate(merges, cases, cfg, costs, persistent)
        results[name] = (macro, counts)
        print(f"{name:13s}" + "".join(f"{macro[c]:13.4f}" for c in COLUMNS + ("p90_s",))
              + f"{counts['perfect']:>5d}/{counts['merges']}")

    print("\nRows each merge appends (pooled over its merges):")
    for name in ("4 + 4", "4 + 7"):
        c = results[name][1]
        print(f"  {name}: {c['rows_added']} rows added in {c['merges']} merges, {c['added_wrong_width']} with a "
              f"wrong width, {c['added_false_pos']} false positives; System 4's persistent misses found "
              f"{c['persistent_found']}/{c['persistent_seen']} ({c['persistent_strict']} with every field right)")
    units = sorted((p, r.mark, r.width_in) for p, case in cases.items() for r in case.rows
                   if id(r) in persistent[p])
    print(f"  persistent System 4 misses: {units}")

    default_merges = [(p, base, merge_runs(base, s7[(p, j)], cases[p], cfg))
                      for p, base, _ in variants["4 (one call)"] for j in (r1, r2)]
    same = evaluate(default_merges, cases, cfg, costs, persistent)[0] == results["4 + 7"][0]
    print(f"\n4 + 7 with unmatched_cost 0.5 in the merge gives the same metrics: {'yes' if same else 'no'}")


if __name__ == "__main__":
    main()
