# Window takeoff comparison

> **Evaluation write-up & how to run:** See **[REPORT.md](REPORT.md)** for the full analysis and deployment recommendation, **[results/summary.md](results/summary.md)** for all generated tables, and **[analysis/manual_review.csv](analysis/manual_review.csv)** for the per-error drawing audit. Run the offline evaluator (Python 3.10+, standard library only) with `python -m takeoff_eval` and the test suite with `python -m unittest discover -s tests -t .` (or via `uv run`).

---

The primary input is a **complete floor plan**, not a room crop or a preselected
window opening. Identify every in-scope wall-window unit across the supplied
plan. Schedules and elevations provide supplementary construction context.

There are ten distinct plans from ten completed production projects,
241 reference window units, four anonymous model files and two outputs per
model/plan: 80 comparisons. The primary plan images are copied at their original
recorded resolution, without further cropping or resizing. Supplementary images
are real drawing excerpts. Model variations, runtimes and costs are simulated.

```text
inputs/
  example_01/
    floor_plan.png             # complete plan, original resolution
    request.txt
    window_schedule.png        # where needed
    elevation_north.png         # other elevation names vary by case
  example_02/ ... example_10/
ground_truth/
  example_01.json ... example_10.json
model_outputs/
  2.json, 4.json, 5.json, 7.json
README.md
inspect_data.py
```

## Scope and counting

Read each case's request. Include retained existing, new and replacement
wall windows throughout the plan, including attached areas. Exclude doors,
roof skylights, and openings marked removed or patch/fill. Windows shown only
on another building's elevation, without representation on the primary plan,
are outside this inventory.

One row represents one separately framed physical window unit. A joined or
stacked assembly may require several rows, including units that share a plan
opening's anchor. Panes, repeated marks and additional views do not create
extra physical units. Count by rows, not by distinct marks or locations.

All output locations use the full floor plan. Supporting views resolve sizes
and assembly composition; there are no elevation coordinates or cross-view
location matching to implement.

## Item format

Reference and model rows have the same five fields. This is an actual reference
row from the first complete plan:

```json
{
  "kind": "window",
  "mark": "A",
  "location": [1180.82, 215.5],
  "width_in": 40,
  "room": "tv room"
}
```

- `kind`: `window` or `door`. The target references are windows; predictions
  may contain out-of-scope openings.
- `mark`: drawing/schedule mark, or `null` when unavailable. Marks can repeat.
- `location`: `[x, y]` in pixels on the complete `floor_plan.png`, measured
  from its top-left corner; x increases rightward and y downward.
- `width_in`: nominal individual-unit width in inches, or `null` when unknown.
- `room`: room label, or `null` when unknown.

Row order is arbitrary. Null means unknown, not zero or false. Units that share
an opening may have identical location points and otherwise identical fields.

## Reference files

Each `ground_truth/example_NN.json` contains `test_n`, an `input` request, the
`floor_plan` path and its `[width, height]` in `floor_plan_size_px`, supporting
image paths in `supporting_rois`, an anonymous `project_group` and expected
`rows`. The request is also saved in the input folder.

| Case | Full-plan size in pixels | Reference units |
| --- | --- | --- |
| example_01 | 4179 × 3446 | 31 |
| example_02 | 4443 × 3505 | 13 |
| example_03 | 3659 × 1863 | 18 |
| example_04 | 3482 × 3039 | 16 |
| example_05 | 4783 × 4236 | 20 |
| example_06 | 5275 × 3460 | 35 |
| example_07 | 3600 × 3476 | 22 |
| example_08 | 4561 × 3387 | 41 |
| example_09 | 4039 × 3452 | 34 |
| example_10 | 1274 × 2181 | 11 |

The references were curated from recorded production takeoffs and checked
against the supplied drawing context. They are assessment references, not
independent estimator-certified annotations. Relevant conventions include:

- In case 1, A contains three units sharing the opening anchor. Each 40-inch
  width is an equal-frame division of the scheduled 120-inch assembly. The west
  garage I opening contains two 48-inch frames; the east I remains a single
  96-inch unit as drawn. Window L uses its scheduled 60-inch nominal width
  despite a different apparent elevation width. Current plan notes supersede
  a scheduled window where it has been changed to a sliding door.
- Case 2 includes retained existing windows throughout the house, as well as
  the replacement and new ADU windows. It is not restricted to the altered area.
- Case 3 includes separately framed joined and upper/lower units. Some widths
  are equal divisions of printed assembly widths. The nine dashed SKYLT roof
  openings are excluded, as are patch/fill openings and existing-residence
  windows shown only on other elevations.

- Case 4: Use nominal unit widths from the window schedule, retaining fractional inches. Roof skylights are excluded even when they have window-style schedule marks.
- Case 5: Count separately framed sidelites and upper transoms, including those over doors; exclude the doors themselves. Mark 3 is a three-unit upper entry assembly, mapped left-to-right to the left fixed-panel, central entry-door and right fixed-panel plan anchors. Its individual widths are approximate splits of the scheduled overall width. Mark 9 has three upper frames and mark 8 has two. The unsized mark 5 width remains unknown. Do not infer additional units from unused schedule rows.
- Case 6: Include all retained windows as well as altered work. Four upper units clarified in the elevations share their lower-unit plan anchors. Existing windows on another floor are not part of this plan. Unprinted existing-unit sizes are approximate production measurements.
- Case 7: Repeated printed marks identify types, not unique physical instances. Preserve the scheduled fractional-inch widths. Door and window schedules can use similar identifiers; only windows are in scope.
- Case 8: Include separately framed TW1 and TW2 transoms above windows and glazed doors. The doors themselves are excluded; a transom can use its underlying door-opening anchor. The two TW3 units visible only on the elevation have no unambiguous floor-plan opening anchor and are outside this plan-grounded inventory. Windows anchored to the separate exterior plan are also outside this primary image. Different joined configurations can share a window mark. Use the architectural window drawings rather than the energy-model door names. Approximate unit splits in the reference are not fabrication dimensions; the drawings prohibit scaled dimensions for ordering.
- Case 9: Include new, replacement and retained wall windows, including narrow sidelites. No window marks are printed here; do not invent marks. Some individual widths are derived from group dimensions or approximate production measurements. Roof windows or units on the other floor are excluded.
- Case 10: Include the retained retail storefront units and their short angled returns, as well as the rear wall windows. The printed size 2026 means a 2-foot-wide window; it is not 2026 inches. Unmarked units stay unmarked. Storefront widths measured on the plan are approximate; an exit-door occupancy schedule does not create window types.

Discuss material reference limitations you identify. There are ten independent
source projects; two runs of one plan are repeated outputs of the same input,
not additional independent plans. Measured and derived dimensions are
approximate assessment references, not fabrication or ordering dimensions.

## Model files

Each `model_outputs/<model_id>.json` contains a `model_id` and `takeoff_preds`:

```json
{
  "model_id": "another_system",
  "takeoff_preds": [
    {
      "valid_file_name": "example_01",
      "run_id": 1,
      "rows": [],
      "time_to_takeoff_sec": 18.2,
      "cost_usd": 0.015
    }
  ]
}
```

`valid_file_name` is the reference filename stem without `.json`. Every supplied
model has 20 entries: two runs for each of the ten plans. Filenames are
anonymous system labels. All supplied outputs are valid JSON; the differences
are takeoff mistakes. Costs and runtimes are simulated per-call values, not
measurements of named providers. Add another system with a file of this format.

## Your task

Implement the offline evaluator, compare the predictions, investigate
representative errors, and justify a model choice under a stated quality,
latency and cost objective. Explain your metrics, matching, tolerances and
aggregation. No scorer or winner is prescribed. No model calls, training,
scraping or data collection are required for Part 1. Training-pipeline design
is a live discussion after the Part 1 presentation.

To inspect a plan using Python 3.10+ and no third-party dependencies:

```bash
python inspect_data.py --case 1 --model 2 --run 1 --output preview.html
```

Open the HTML to see the complete plan, reference points in green, prediction
points in orange and supporting images. Shared anchors can overlap; the row
lists show their individual units. The viewer does not score or match rows.
