# Window Takeoff Evaluation — Concise Report

> Executive summary of [REPORT.md](REPORT.md). All figures and metrics are reproduced offline via `python -m takeoff_eval` (10 plans, 241 reference units, 4 systems × 2 runs = 80 takeoffs). Full generated tables live in [results/summary.md](results/summary.md); per-error drawing audits live in [analysis/manual_review.csv](analysis/manual_review.csv).

---

## Recommendation

**Deploy System 4** for asynchronous window takeoffs that an estimator reviews before quoting (where total cost = API spend + marginal correction time at $60/h).

- **Highest quality by a wide margin:** Strict F1 is **0.974** [95% CI 0.945, 0.994] vs **0.798** for Systems 2 & 7 and **0.530** for System 5. System 4 wins **9/10** paired plans vs System 7 (`+0.176 [+0.081, +0.266]`) and **10/10** vs Systems 2 and 5.
- **Zero false positives and zero field errors:** Precision is **1.000** across all 461 returned rows (no doors, skylights, duplicates, or wrong marks/widths/rooms). Its sole failure mode is **21 missed units** across 20 runs (recall **0.952**; 11/20 takeoffs are 100% complete).
- **Cheapest end-to-end:** Despite the highest API cost ($0.30/plan), it needs only **3.15 review min/plan** — **$3.45/plan** total vs $13.23 (System 7), $16.53 (System 5), and $24.07 (System 2). It stays cheapest for any estimator rate above **$1.29/h**.
- **Operating assumptions:** p90 latency of **192 s** fits queued jobs; $0.30/plan is acceptable; an estimator still checks for omissions, focusing on transoms and multi-unit openings.

### When tighter constraints change the pick

| Constraint | Choice | Why & trade-off |
|---|---|---|
| **p90 ≤ 2 min** (interactive wait) | **System 7** (p90 91 s, $0.08) | $13.23/plan, Strict F1 0.798. Matches System 4 on detection (0.974), but 82 widths are flagged as whole-assembly multiples/sums (hypothetical Strict F1 **0.957** if all 82 were fixed). |
| **p90 65–90 s** or **API $0.051–$0.081** | **System 5** (p90 65 s, $0.05) | Lower expected cost than System 2 ($16.53 vs $24.07) due to higher recall (0.979), but worst field quality (Strict F1 0.530, 100% runs < 0.8) and heavy cleanup. |
| **p90 ≤ 45 s** or **API ≤ $0.03/plan** | **System 2** (p90 32 s, $0.015) | Only eligible system under strict screening caps. Recall 0.713, 24.1% count error, $24.07/plan; 2/20 runs return a type list instead of physical instances. |
| **No human review** | **System 4** | Highest standalone quality, though ~1 missed unit/plan argues against unreviewed quoting today. |

*Alternative, not the recommendation (`4 + unmatched 7` hybrid):* running System 4 and System 7 in parallel gives a fast provisional preview at ~91 s p90 and, when merged (keeping System 4 rows + appending unmatched System 7 rows via attribute-aware dedup), lifts Strict F1 to **0.991** and cuts expected cost to **$1.30/plan** at zero extra latency (**192.5 s** p90, **$0.379** combined API; see below and `analysis/hybrid_4_7.py`). Because it combines two systems and comes from a cross-run simulation, System 4 alone stays the recommendation until a pilot confirms System 7's real precision.

---

## Benchmark Results

Macro-averaged over the 10 distinct projects (two runs averaged per plan first; 95% CIs from 5,000 paired plan-level bootstrap resamples).

| System | Strict F1 [95% CI] | Det. F1 | Order F1 | TakeoffBench | Prec. | Recall | Count err | API $/plan | p90 (s) | Fix min | Expected $/plan |
|---|---|---|---|---|---|---|---|---|---|---|---|
| **4** | **0.974** [0.945, 0.994] | 0.974 | 0.974 | **0.971** | 1.000 | 0.952 | 4.8% | 0.297 | 192 | 3.15 | **3.45** |
| **2** | 0.798 [0.730, 0.858] | 0.798 | 0.804 | 0.804 | 0.938 | 0.713 | 24.1% | 0.015 | 32 | 24.05 | 24.07 |
| **7** | 0.798 [0.716, 0.878] | 0.974 | 0.799 | 0.826 | 1.000 | 0.950 | 5.0% | 0.082 | 91 | 13.15 | 13.23 |
| **5** | 0.530 [0.446, 0.589] | 0.921 | 0.723 | 0.769 | 0.876 | 0.979 | 15.0% | 0.050 | 65 | 16.48 | 16.53 |

- **Metric contrast:** Under the location-free **TakeoffBench** spec-rollup analogue (`Coverage^0.4 × P@.25^0.6`, *TakeoffBench-v1*, Chicelli et al., 2026), System 4 still leads (**0.971**), System 7 edges System 2 (0.826 vs 0.804), and System 5 jumps from 0.530 to **0.769** because spec roll-ups ignore `[x, y]` jitter, `room` errors, and extra unmatched specs — illustrating why **Strict F1** is required for reviewable plan-grounded takeoffs.
- **Sensitivity:** System 4 ranks **#1 across all 12 evaluator variants** (gates 0.25%–5% of plan diagonal, distance-only matching, max-cardinality, exact `1/8 in` or loose widths, no-room, and location-only where it ties System 7 at 0.974). Only operating constraints change the winner.

---

## Evaluation Method (at a glance)

- **One-to-one Hungarian matching per run** inside a resolution-scaled gate `R = 2%` of plan diagonal (50–128 px). Pair cost is `d/R + 0.1 × disagreeing_fields`, with unmatched cost `0.5` per row (rejecting pairs ≥ `1.0`).
- **Ambiguity & tie-breaking:** 53 of 241 units share an anchor (e.g., stacked transoms); dropping field tie-breaks drops System 4 from 0.974 to 0.924. Tiny tie-breaks prefer exact widths (`+0.001` on close widths), then more fully correct rows (`+0.00001` on imperfect pairs), then canonical row content (row-order invariant).
- **Field & scope rules:** Only `kind == "window"` rows are scored (doors are logged and excluded). Marks normalize case/separators; widths pass within `max(1 in, 2%)` (exact `1/8 in` also tracked); rooms normalize case/punctuation. Missing runs score as empty takeoffs and unknown API costs remain `null` (never `$0`).
- **Economic model:** Marginal estimator time = 3 min/missed unit, 2 min/wrong width, 1 min/spurious row or mark, 0.5 min/wrong room at $60/h (fixed baseline inspection cancels out). Verified by **101** stdlib `unittest` checks.

---

## Error Diagnosis & Drawing Audit

| System | Dominant error signature (across 20 runs) |
|---|---|
| **System 4** | **21 misses only** (0 FPs, 0 field errors): 10 TW1/TW2 transoms (`example_08`), 5 angled storefront returns (`example_10`), 3 joined units, 3 single windows. 15/21 recovered in the other run. |
| **System 7** | **91 wrong widths** (82 match the assembly-multiple/sum heuristic; 2 reflect the README schedule-vs-elevation conflict on `example_01` window L) + 27 misses, 0 FPs. |
| **System 2** | **154 misses** (incl. 2 intermittent type-list runs returning 12/31 and 12/41 units) + 19 FPs (18 doors/skylights, 1 duplicate); 100% field accuracy on found units. |
| **System 5** | **188 rows with field errors** (70 widths, 62 marks, 65 rooms) + **68 FPs** (40 duplicates, 27 doors/skylights, 1 mislocated) + coarse placement (21% within 0.5% diag), despite highest recall (0.979). |

![System 4 missed transoms on example_08](results/figures/fig7_transoms_system4.png)
*System 4 (`example_08`, run 2): finds every W5 lower window but drops 4 of 5 stacked TW1 transoms sharing those anchors (`×2`).*

![System 7 assembly widths on example_05](results/figures/fig3_assembly_width_system7.png)
*System 7 (`example_05`, run 1): locates all 20 units but assigns whole-assembly widths (`569 in`, `207 in`) to individual frames.*

**Manual drawing audit (`analysis/manual_review.csv`):** All **66** audited rows (45 far-away FPs from Systems 2 & 5 + all 21 System 4 misses) were confirmed on the plans, schedules, and elevations as genuine model errors (40 doors/non-windows, 5 skylights, 21 in-scope windows; **zero** missing reference windows).

**Key limitations:** Small sample (`N = 10` plans; transom and storefront gaps each hinge on one plan), single uncertified reference per plan (some approximate splits and convention-based anchors), simulated API costs/latencies/run variance, and uncalibrated review-time assumptions (though System 4's $1.29/h break-even leaves huge margin).

---

## First Improvement to Investigate

**Target multi-unit opening decomposition:** **13 of 21** System 4 misses occur at stacked/joined openings, where its recall drops nearly 4× in error rate (**0.896** on the 53 shared-anchor units vs **0.973** on the 188 other units). Solving opening decomposition also unlocks System 7's largest gain (up to 0.957 Strict F1 at ~¼ API cost and ½ latency).

1. **Immediate zero-training baselines — parallel ensembles:**
   - **Same-system merge (`4 + 4`, `merged_runs.csv`):** Union run 1 with unmatched run-2 rows. Strict F1 rises **0.974 → 0.989** (recall `0.952 → 0.979`, precision `1.000`), expected cost drops **$3.45 → $1.49/plan** (API `$0.593`), parallel p90 rises slightly (**192 → 195 s**).
   - **Cross-system hybrid (`4 + unmatched 7`, `analysis/hybrid_4_7.py`, offline cross-run simulation over all 40 `(r4, r7)` pairs):** Run System 4 and System 7 in parallel, keep all System 4 rows, and append unmatched System 7 rows using Hungarian dedup (`attr_penalty=0.1, unmatched_cost=1.0`, flagging appended rows `verify_width=true` since 10/37 added rows have wrong widths). Because both systems have `1.000` precision and complementary blind spots — System 7 finds all 3 persistent units System 4 misses in *both* runs (`example_08` TW1 and both `example_10` 22-in storefront returns) — Strict F1 climbs to **0.991** (Detection F1 **0.998**, TakeoffBench **0.996**, precision **1.000**, 32/40 perfect), expected cost drops to **$1.30/plan**, API spend is 36% cheaper than `4 + 4` (**$0.379** vs `$0.593`), and parallel p90 stays **192.5 s** (0 s overhead). *Caveat:* validate real-world System 7 precision and cross-model error decorrelation before relying on either ensemble.
2. **Next modeling stage:** Add a dedicated opening-decomposition step that crops each detected opening (including glazed doors with transoms), pulls its schedule row and elevation view, and predicts physical unit count + individual widths — gated by `shared_anchor_slice.csv` on an independent, dual-estimator holdout set (and benchmarked against the `4 + 4` / `4 + 7` zero-training bars).

---

## Reproduce & Inspect

```bash
python -m takeoff_eval                         # score all 80 runs, write results/ (~4–6 s, stdlib only)
python -m unittest discover -s tests -t .      # run 101 unit tests
python -m http.server 8765 --bind 127.0.0.1    # browse interactive tools locally:
# Drawing viewer:     http://127.0.0.1:8765/results/viewer.html#model=4&case=example_08&run=2&x=1535&y=2338
# Hungarian explorer: http://127.0.0.1:8765/results/hungarian.html
```
