# Window takeoff evaluation: which system to deploy

Part 1 write-up. Every number below is reproduced offline by `python -m takeoff_eval` (see [Section 7](#7-how-to-run)), either in its generated tables or counted from its CSV outputs (e.g. per-plan merge costs from `per_run.csv`). Complete generated tables live in [results/summary.md](results/summary.md); the hand audit of individual errors is in [analysis/manual_review.csv](analysis/manual_review.csv).

## Recommendation

**Deploy System 4** under the stated objective: an asynchronous takeoff that an estimator reviews before quoting, where total cost is API spend plus estimator correction time.

- **Best quality by a wide margin.** Strict F1 is **0.974** [95% CI 0.945, 0.994], vs 0.798 for Systems 2 and 7 and 0.530 for System 5. On paired plans, System 4 beats System 7 by +0.176 [+0.081, +0.266] (9 wins, 1 loss) and beats Systems 2 and 5 on all 10 plans.
- **Zero false rows or field errors.** Precision is 1.000 across all 20 runs (no doors, skylights or duplicates), and every reported unit has the right mark, width and room. Its only error mode is missed units (recall 0.952).
- **Lowest expected cost.** Highest API price ($0.30/plan), but only 3.1 min of error-correction work per plan — **$3.45/plan** in API + marginal correction cost (excluding fixed baseline inspection time, which cancels out across systems), vs $13.23 for System 7, $16.53 for System 5 and $24.07 for System 2 at $60/h. It stays cheapest for any estimator rate above **$1.29/h**.
- **Operating assumptions:** p90 latency of 192 s fits a queued job; $0.30/plan is acceptable; an estimator still reviews the takeoff, paying special attention to transoms and multi-unit openings.

**How the choice changes under tighter constraints**

| Constraint | Choice | Trade-off |
|---|---|---|
| p90 latency ≤ 2 min (interactive wait) | **System 7** (p90 91 s, $0.08) | Strict F1 0.798; expected cost $13.23/plan. Detection matches System 4 (0.974), but 82 widths are flagged as assembly-like multiples/sums (hypothetical strict F1 0.957 if all 82 were fixed). |
| p90 latency 65–90 s, or API cap $0.051–$0.081 | **System 5** (p90 65 s, $0.05) | Wins strictly on expected cost ($16.53 vs $24.07 for System 2) because it misses fewer openings, but ranks last on every field-aware metric (strict F1 0.530, 100% poor runs) and adds heavy field cleanup. |
| p90 ≤ 45 s, or API cap ≤ $0.03/plan (bulk screening) | **System 2** (p90 32 s, $0.015) | Recall 0.713, 24% count error, expected cost $24.07/plan; 2 of 20 runs listed window types instead of units. Merging two parallel runs lifts strict F1 to 0.880, but averages $0.03003/plan (exceeding $0.03 on 5 of 10 plans, up to $0.042). |
| No human review | **System 4** | Still ~1 missed unit per plan. |

If users need feedback under 2 minutes, a hybrid avoids the quality hit: preview System 7 while System 4 finishes asynchronously.

**First improvement to investigate (for System 4):** splitting multi-unit openings (transoms and joined units), which accounts for 13 of its 21 misses (Section 6). A cheap immediate experiment is merging two parallel runs of System 4: on this simulated data strict F1 rises to 0.989 and expected cost drops from $3.45 to $1.49/plan, with a small latency bump from waiting on the slower call (151 → 158 s mean, 192 → 195 s p90).

## 1. What a correct takeoff is

Following the README: one row per separately framed physical wall-window unit (retained, new and replacement), excluding doors, roof skylights and removed/patch-fill openings. A correct takeoff has:

- one-to-one correspondence with the reference units (no misses, no duplicates or out-of-scope rows);
- accurate placement on the full floor plan (for review against the drawing and site location);
- accurate `mark`, individual-unit `width_in` and `room` (quantities by `(mark, width)` drive ordering).

## 2. Evaluation design

**Two-level association (Hungarian algorithm, one-to-one per run):**

- **Detection (Detection F1, Precision, Recall):** answers *did the system find the unit?* inside a gate of `R = 2%` of the plan diagonal (50–128 px across the 10 plans, scaling with resolution). A unit counts as found when it has an attribute-aware pair (below), or when a leftover row inside `R` was rejected only for its fields (error class *mislocated*, paired one-to-one by location). Rows explained as duplicates of a found unit never count, so detection agrees with the error taxonomy.
- **Attribute-aware association (Strict F1, field accuracies, error taxonomy):** pairs within `R` minimize `d/R + 0.1 × disagreeing_fields`, with unmatched cost 0.5 per row (so pairs costing ≥ 1.0 are rejected).
  - Why: 53 of 241 units share an anchor point (e.g. a W5 window and its TW1 transom above it), where distance cannot separate units. Dropping field tie-breaking lowers System 4 from 0.974 to 0.924 through no fault of the model.
  - A tiny cost (`0.001`) on every `close` width breaks ties toward the `exact` width (in practice between units sharing an anchor). A smaller one (`0.00001`) on every pair that would not count as a correct row then breaks the remaining ties toward the pairing that keeps more correct rows: without it, two wrong fields on one row and none on the other cost the same as one wrong field on each. Ties that survive both are settled by row content, not by the order of rows in the file. Because cost ≥ 1.0 rejects a pair, conflicting fields also tighten the effective gate from `1.0 R` down to `0.7 R` when all three fields disagree.

**Field rules and missing/invalid handling**

| Aspect | Rule | Rationale |
|---|---|---|
| `mark` | Upper-cased; spaces, `-`, `_`, `.` stripped. `null == null` is right; invented or omitted marks are errors. | Matches `"W-1"` to `"W1"` while enforcing the case-9 rule against inventing marks. |
| `width_in` | Tolerant (`close`): within `max(1 in, 2%)`. Exact (`1/8 in`) reported separately. Feet-inch strings parsed (`3'-4"` → 40). `null` reference requires `null`. | Absorbs rounding on approximate/measured references without hiding wrong product sizes. |
| `assembly` width diagnosis | Heuristic flag when a wrong width matches `2..8×` the unit width or the sum of a reference group (same anchor, same mark, or within `R`). | Separates plausible whole-assembly widths from arbitrary errors; diagnostic only (scored wrong). |
| `room` | Lower-cased, punctuation collapsed, exact match. | Drawing text; synonyms are not merged (sensitivity without room is reported). |
| `kind` | Only `window` rows are scored; other kinds are counted and ignored (a door row on a reference window explains a miss). | Downstream code can trivially filter `kind == "window"`, though emitting doors still signals scope leakage. |
| Missing/invalid inputs | Model files are auto-discovered. Missing runs score as empty takeoffs (excluded from deployment selection); unreadable rows count as FPs. Everything logs to `issues.csv`. | Nothing is dropped silently; adding a new system needs no code change. |

**Error taxonomy (`errors.csv`):** unmatched references are classed in order as *assembly_collapsed* (sibling at same anchor found), *labeled_non_window* (door row within `R`), *mislocated* (a leftover row that is not a duplicate could be it: any such row inside `R`, or one within `3R` without conflicting marks; each row explains at most one miss) or *missed*. Unmatched predictions are classed as *invalid_row*, *extra_unit* (within `R` of a found unit and at least as close to it as to any miss), *mislocated* (a miss it could be is nearby, by the same rule) or *no_nearby_reference* (no reference within `R`).

**Metrics, aggregation and economics:**

- Primary metric: **Strict F1** (associated + mark, width and room all correct). Reported alongside **Detection F1** (unit found, whatever its fields), **Order F1** (location-free `(mark, width)` multiset match), **TakeoffBench** (`Coverage^0.4 × P@.25^0.6`, a deterministic `(mark, width)` spec-rollup analogue of *TakeoffBench-v1*, Chicelli et al., 2026), **count error**, field accuracies, placement error and ops (API cost, mean/p90 latency).
- Repeated runs are averaged per plan first, then **macro-averaged over the 10 projects** so repeats never count as extra projects. 95% CIs and paired differences use a 5,000-resample bootstrap over plans (fixed seed).
- **Decision model:** converts errors into marginal correction minutes (missed unit 3 min, spurious row 1 min, width 2 min, mark 1 min, room 0.5 min) at $60/h, then ranks systems that meet scenario latency/API caps by expected cost (plus break-even labor rates).
- **Sanity checks:** 101 stdlib `unittest` tests verify the Hungarian solver against brute force, detection vs attribute-aware matching (duplicates never count as detections), shared anchors and tied pairings, row-order invariance, error reasons, invalid/all-missing model files (including full CLI/report generation), systems without API costs, run merging and decision rules.

## 3. Results

| System | Strict F1 [95% CI] | Detection F1 | Order F1 | TakeoffBench | Precision | Recall | Count err | API $/plan | Latency mean / p90 (s) | Review min/plan | Expected $/plan |
|---|---|---|---|---|---|---|---|---|---|---|---|
| **4** | **0.974** [0.945, 0.994] | 0.974 | 0.974 | **0.971** | 1.000 | 0.952 | 4.8% | 0.297 | 151 / 192 | 3.1 | **3.45** |
| 2 | 0.798 [0.730, 0.858] | 0.798 | 0.804 | 0.804 | 0.938 | 0.713 | 24.1% | 0.015 | 25 / 32 | 24.1 | 24.07 |
| 7 | 0.798 [0.716, 0.878] | 0.974 | 0.799 | 0.826 | 1.000 | 0.950 | 5.0% | 0.082 | 73 / 91 | 13.2 | 13.23 |
| 5 | 0.530 [0.446, 0.589] | 0.921 | 0.723 | 0.769 | 0.876 | 0.979 | 15.0% | 0.050 | 50 / 65 | 16.5 | 16.53 |

| System | Mark | Width (tol. / exact) | Room | Tight placement (≤ 0.5% diag) | Median loc. error | Run-to-run strict F1 gap |
|---|---|---|---|---|---|---|
| 4 | 100% | 100% / 100% | 100% | 100% | 0.06% diag | 0.024 |
| 2 | 100% | 100% / 100% | 100% | 97% | 0.30% | 0.095 |
| 7 | 100% | 82% / 73% | 100% | 100% | 0.13% | 0.102 |
| 5 | 85% | 85% / 85% | 86% | 21% | 0.84% | 0.129 |

Per-plan strict F1 (full breakdown in `results/summary.md`): System 4 scores 0.98–1.00 on 8 of 10 plans and dips only on **example_08** (0.93, transoms) and **example_10** (0.87, storefront returns). System 7 wins example_10 (1.00) and drops to 0.55 on example_03 and 0.63 on example_09. Systems 2 and 7 are statistically tied overall on Strict F1 (paired difference 0.000 [−0.109, +0.118]); under the location-free **TakeoffBench** roll-up (`tb_coverage` / `tb_p25` in `leaderboard.csv`), System 4 still leads (0.971), System 7 edges System 2 (0.826 vs 0.804, since surviving unit widths still cover the spec), and System 5 jumps to 0.769 because spec roll-ups ignore `[x, y]` jitter, `room` errors and unmatched spurious specs.

**Robustness (`sensitivity.csv` and constraint sweeps):**

- **System 4 stays first across all 12 evaluator variants** (gates 0.25%–5% of diagonal, no attribute tie-break, max-cardinality, exact or loose widths, no room, location-only — where it ties System 7 at 0.974). System 2 and System 7, level at 0.798 by default, swap under tight gates (≤ 0.5%), because System 2's placement is coarser, and under location-only scoring, where System 7's width errors no longer count and System 5 also passes System 2 (`4 > 7 > 5 > 2`).
- **Latency cap sweep (expected cost):** System 2 from 32 s, **System 5 from 65 s**, System 7 from 91 s, System 4 from 192 s.
- **API cap sweep (expected cost):** System 2 from $0.015, **System 5 from $0.050**, System 7 from $0.082, System 4 from $0.297.
- **Labor rate break-even:** System 4 beats Systems 2, 5 and 7 above **$0.81/h**, **$1.11/h** and **$1.29/h** respectively. Even if every fix took 10× less time, System 4 would still win above $12.90/h.

## 4. Successes and failures on the drawings

Legend: **green ring** = reference anchor (`xN` = units sharing it); **blue dot** = correct row; **purple dot** = found with field error; **red cross** = extra row; **dashed orange ring** = missed unit. All 80 runs can be browsed in `results/viewer.html`.

![System 4 success](results/figures/fig1_success_system4.png)

**Figure 1. Success.** System 4, example_01, run 1: all 31 units right, including the three units of assembly A sharing one anchor (`x3`).

![System 2 type list](results/figures/fig2_type_list_system2.png)

**Figure 2. System 2 returns a type list.** Example_01, run 1: 12 rows for 31 units (one per type; repeats missed). Run 2 returns 27 units, so the failure is intermittent (also occurs on example_08: 12 of 41).

![System 7 assembly widths](results/figures/fig3_assembly_width_system7.png)

**Figure 3. System 7 reports assembly widths.** Example_05, run 1: every unit is located, but several get assembly totals while siblings in the same openings keep unit widths — one of two mark 8 units gets 207 in (`2 × 103.5`), two of the three units in upper entry assembly 3 get the 569-in overall width (`220 + 174.5 + 174.5`), and one of two sidelights 2 gets 159 in instead of 12 in.

![System 5 duplicates](results/figures/fig4_duplicates_system5.png)

**Figure 4. System 5 duplicates and confuses fields.** Example_03, run 1: extra rows at found openings, invented mark `W01`, wrong rooms (`garage` for `bedroom`, `living room` for `dining`), and a mis-sized unit (22 vs 28 in). At the bottom `9'×5'` composite window, `48 vs 36` / `36 vs 48` is an evaluator cross-association across closely spaced sub-anchors (Section 5), not a model swap.

![System 5 door tags](results/figures/fig5_door_tags_system5.png)

**Figure 5. System 5 reads door tags as windows.** Example_08, run 2: rows placed on sliding-door tag `SD2` and door tag `D6`, plus W9 mis-sized (88 vs 82 in).

![System 2 misses](results/figures/fig6_missed_units_system2.png)

**Figure 6. System 2 under-reports.** Example_06, run 1: misses 15 of 35 units, concentrated in the living-room bay (including both units at two shared anchors), plus one row on a closet opening.

![System 4 transoms](results/figures/fig7_transoms_system4.png)

**Figure 7. System 4 misses transoms.** Example_08, run 2: finds every W5 window but misses 4 of the 5 TW1 transoms sharing those anchors (`x2`). Note also the clustered reference anchors (four W5 tags 280 px apart anchored within 110 px) — a labeling convention, not unit centers.

![System 4 storefront](results/figures/fig8_storefront_system4.png)

**Figure 8. System 4 misses storefront returns.** Example_10, run 1: misses all three narrow units (22, 22, 30 in) on the angled retail entry returns (the two 22-in units are missed in both runs).

**Error patterns across all 20 runs (`summary.md`):**

- **System 4 (21 misses, 0 other errors):** 10 TW1/TW2 transoms in example_08, 5 angled storefront returns in example_10, 3 other multi-unit openings, 3 single windows. 15 of 21 were found in the other run; only 3 distinct units fail in both runs.
- **System 7 (detection F1 0.974, precision 1.000):** 91 wrong widths, 38 rounded within tolerance, and 27 misses (8 at shared anchors). 82 of the 91 wrong widths match the `assembly` heuristic (`2..8×` unit width or group sums). Because the heuristic can also match coincidental `2×` errors on isolated single units — e.g., mark `E` in example_01 (`36 → 72 in` in both runs, 13 of 82 have no other reference within `R`) — treat 0.957 as the **hypothetical strict F1 if all 82 flagged widths were corrected**, not proof that all 82 share one root cause. Among the 9 remaining wrong widths, 2 are window `L` in example_01 reported at 79 in (from the elevation) rather than the scheduled 60 in — the exact schedule-vs-elevation conflict flagged in the README.
- **System 2 (154 misses, 19 FPs):** 123 openings missed outright, 31 collapsed assembly units, 2 type-list runs; 18 rows on doors/skylights and 1 duplicate (a further `kind="door"` row is ignored in scoring). Fields on found units are 100% right.
- **System 5 (68 FPs, pervasive field errors):** 40 extra units at found openings, 27 window rows on doors/skylights and 1 mislocated row (plus 7 `kind="door"` rows showing mild scope leakage), coarse placement (21% tight), 27 invented + 35 wrong marks, 65 wrong rooms (generic room vocabulary), and 66 wrong widths.

## 5. Model mistakes vs reference and evaluator limitations

Every error that could be a reference gap was checked on the drawings ([analysis/manual_review.csv](analysis/manual_review.csv), with zoomed viewer links):

| Audited subset | Count | Drawing evidence | Verdict |
|---|---|---|---|
| System 2 & 5 rows with no reference within `R` | 45 | 40 doors/door tags/non-window openings (e.g. hexagon door tags N101/N102/N109 in case 4, 104A in case 7, exit door 3068 in case 10); 5 roof skylights | All model errors. Zero missing reference windows. |
| System 4 missed units | 21 | 10 transoms, 5 storefront returns, 3 multi-unit openings, 3 single windows | All in scope per README. All model errors. |

**Reference limitations:**

1. **Anchors are conventions, not centers:** 53 units share points, and some adjacent groups cluster near a midpoint (Figure 7). Systems 4 and 7 reproduce these anchors within a few pixels, suggesting similarity to the production tooling behind the references.
2. **Approximate widths & single uncertified reference:** cases 5, 6, 8, 9 and 10 contain approximate splits or measurements (e.g. `569 → 220 / 174.5 / 174.5`), and there is no second estimator annotation to measure inter-annotator agreement.
3. **Free-text rooms & simulated ops:** ~12 of System 5's 65 room errors are near-synonyms (`living room` vs `great room`), but dropping room leaves System 5 last (0.659). Costs, latencies and run variation are simulated.

**Evaluator blind spots:**

- Inside `R`, detection is decided by location alone, so a row with a conflicting mark beside a missed unit (e.g. a door tag next to a window) would count as finding it. In this data the rule rescues a single row: System 5, example_02, run 1, an unmarked 60-in kitchen row 106 px from the 48-in unit.
- At shared anchors, attribute-aware assignment picks the best pairing for the model, so swapped identical-anchor units cannot be caught by location alone.
- Conversely, where a multi-unit opening uses closely spaced *distinct* anchors (`< R`, e.g. 43 px apart on the bottom `9'×5'` window in Figure 4) and a system has coarse placement jitter, `attr_penalty = 0.1` (`0.1 R` per field) lets proximity override field agreement and cross-associate valid unit widths (`36, 36, 36, 48, 48`). Raising the intra-gate penalty to `0.5` together with the unmatched cost to `1.0` (so that found pairs stay paired) removes 8 width and 6 mark errors on System 5 (strict F1 `0.530 → 0.548`, detection F1 `0.921 → 0.923`) without changing any system's rank or any other system's score. Raising the penalty alone reaches the same strict F1 but pairs 52 fewer System 5 rows, each becoming a miss plus an extra row (detection F1 `0.900`).
- All units weigh equally (a 252-in storefront equals a 20-in powder-room window), and the pixel gate scales with plan diagonal rather than physical inches.
- Review times are assumed and price **marginal correction effort only** (excluding the fixed inspection pass needed to catch silent omissions, which cancels out across systems). Batchable errors like System 7's repeated assembly widths may also fix faster than 2 min each. Break-even rates show the primary choice (System 4) is insensitive to these assumptions; the System 7 vs System 5 trade-off under a latency cap is more sensitive.
- With `N = 10` plans, intervals are wide (percentile bootstrap CIs at `N = 10` can be slightly narrow near 1.0), and transom/storefront failure modes rest on one plan each.

## 6. First improvement to investigate (for System 4)

For the **recommended system (System 4)**, the clearest error concentration is **decomposing multi-unit openings** (stacked transoms and joined units): 13 of its 21 misses occur there, and its miss rate on shared-anchor units is nearly 4× higher than on isolated windows. The same area is also System 7's largest potential gain (assembly-flagged widths + 8 shared-anchor misses), whereas System 2 is dominated by wholly missed openings (`+0.150` vs `+0.040` in `what_if.csv`) and System 5 by field errors (`+0.120`–`+0.129`).

| Metric (pooled over runs) | Shared-anchor units (53) | Other units (188) |
|---|---|---|
| System 4, recall | **0.896** | **0.973** |
| System 7, strict recall | 0.651 | 0.785 |
| System 2, recall | 0.377 | 0.766 |
| System 5, strict recall | 0.557 | 0.601 |

**What to investigate first:**

1. **Explicit opening-decomposition stage:** once an opening is detected on the plan, resolve unit count (including transoms over windows/doors) and individual-unit widths jointly from the schedule and elevations rather than emitting flat rows from the plan alone.
2. **Slice-gated releases:** track `shared_anchor_slice.csv` as a release gate alongside overall strict F1, which currently hides the 10.4% miss rate on stacked/joined openings.
3. **Confirm ordering granularity with product:** verify whether downstream quotes require individual units (per README) or assemblies — if assemblies suffice, System 7's main penalty largely disappears.

**Low-effort baseline experiment for System 4:** run two calls in parallel and union run 1 with unmatched run-2 rows (`merged_runs.csv`). Strict F1 improves from **0.974 → 0.989** (recall `0.952 → 0.979`, precision `1.000`), expected cost drops from **$3.45 → $1.49/plan** (API cost doubles to $0.59), and parallel wall-clock latency rises modestly to the slower call (**151 → 158 s mean, 192 → 195 s p90**). Because run variation is simulated, validate on real repeated calls before relying on it.

## 7. How to run

Everything runs offline on **Python 3.10+** using only the standard library; Pillow (`pillow>=10.1`) is optional for rendering figures.

```bash
# Plain Python 3.10+ (zero external dependencies)
python -m takeoff_eval                        # score all systems, write results/ (~6 s)
python -m unittest discover -s tests -t .

# Or with uv (plus optional Pillow for figures)
uv sync --extra figures
uv run python -m takeoff_eval --figures
uv run python -m unittest discover -s tests -t .
```

Key CLI flags (`--help` for all defaults): `--refs`, `--preds`, `--out`, `--gate-frac`, `--attr-penalty`, `--unmatched-cost`, `--width-abs-tol`, `--width-rel-tol`, `--strict-fields`, `--runs`, `--bootstrap`, `--seed`, `--labor-rate`, `--figures`. Adding a new system requires only placing `model_outputs/<id>.json` in the documented format.

**Outputs in `results/`:** `summary.md`, `leaderboard.csv`, `per_case.csv`, `per_run.csv`, `associations.csv`, `errors.csv`, `sensitivity.csv`, `what_if.csv`, `merged_runs.csv`, `shared_anchor_slice.csv`, `issues.csv`, `config.json`, `viewer.html`, and `figures/*.png`. To open the interactive viewer:

```bash
python -m http.server 8765 --bind 127.0.0.1
# http://127.0.0.1:8765/results/viewer.html#model=4&case=example_08&run=2&x=1535&y=2338
```
