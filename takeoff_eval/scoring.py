"""Run-level scoring: one system output for one plan against the plan's reference rows."""
from __future__ import annotations

import statistics
from dataclasses import dataclass, field

from .assignment import match_with_unmatched_cost
from .config import EvalConfig
from .data import Case, Row, RunOutput
from .matching import WIDTH_OK, associate, compare_mark, compare_room, compare_width, distance, normalize_mark

# Why a reference unit was missed, checked in this order.
FN_REASONS = (
    "assembly_collapsed",   # another unit at the same opening anchor was found: too few units reported there
    "labeled_non_window",   # a row of another kind (door) sits on it
    "mislocated",           # a mislocated row could be it (each row explains at most one miss); inside the
                            # gate the unit was found with wrong fields and counts for Detection F1
    "missed",               # nothing nearby
)
# Why a predicted window row did not match (report order; checked as invalid_row, extra_unit, mislocated,
# no_nearby_reference).
FP_REASONS = (
    "invalid_row",          # unusable row (no readable location or kind)
    "mislocated",           # a missed unit it could be is nearby (see _is_mislocated_pair)
    "extra_unit",           # duplicate / over-split: inside the gate of a found unit, at least as close as to any miss
    "no_nearby_reference",  # no reference inside the gate: out-of-scope opening (door, skylight...) or hallucination
)
_SAME_ANCHOR_PX = 0.5


@dataclass
class MatchedPair:
    pred: Row
    ref: Row
    distance: float
    mark: str
    width: str
    room: str
    strict: bool


@dataclass
class Unmatched:
    row: Row
    reason: str
    detail: str = ""


@dataclass
class RunScore:
    model: str
    case: str
    run_id: int
    status: str
    radius: float
    diagonal: float
    tight_radius: float
    n_ref: int
    n_window_rows: int  # valid rows the system labeled as windows
    n_nonwindow: int    # valid rows of other kinds (ignored for scoring)
    n_invalid: int      # unusable rows, counted as false positives
    matches: list[MatchedPair] = field(default_factory=list)
    false_positives: list[Unmatched] = field(default_factory=list)
    false_negatives: list[Unmatched] = field(default_factory=list)
    spatial_tp: int = 0
    order_matched: int = 0
    tb_coverage: float = 0.0
    tb_p25: float = 0.0
    tb_composite: float = 0.0
    time_sec: float | None = None
    cost_usd: float | None = None

    # --- counts ---------------------------------------------------------------------------
    @property
    def n_pred(self) -> int:
        return self.n_window_rows + self.n_invalid

    @property
    def tp(self) -> int:
        return len(self.matches)

    @property
    def fp(self) -> int:
        return len(self.false_positives) + self.n_invalid

    @property
    def fn(self) -> int:
        return len(self.false_negatives)

    @property
    def strict_tp(self) -> int:
        return sum(m.strict for m in self.matches)

    @property
    def count_error(self) -> int:
        return self.n_pred - self.n_ref

    # --- rates (zero-division convention: an empty side scores 0 unless both sides are empty) --
    def _precision(self, hits: int) -> float:
        return hits / self.n_pred if self.n_pred else (1.0 if self.n_ref == 0 else 0.0)

    def _recall(self, hits: int) -> float:
        return hits / self.n_ref if self.n_ref else 1.0

    def _f1(self, hits: int) -> float:
        total = self.n_pred + self.n_ref
        return 2 * hits / total if total else 1.0

    @property
    def precision(self) -> float:
        return self._precision(self.spatial_tp)

    @property
    def recall(self) -> float:
        return self._recall(self.spatial_tp)

    @property
    def f1(self) -> float:
        return self._f1(self.spatial_tp)

    @property
    def strict_precision(self) -> float:
        return self._precision(self.strict_tp)

    @property
    def strict_recall(self) -> float:
        return self._recall(self.strict_tp)

    @property
    def strict_f1(self) -> float:
        return self._f1(self.strict_tp)

    @property
    def order_f1(self) -> float:
        return self._f1(self.order_matched)

    @property
    def abs_count_error_rel(self) -> float:
        return abs(self.count_error) / self.n_ref if self.n_ref else float(self.n_pred > 0)

    # --- field accuracy over matched units (None when nothing matched) ----------------------
    def _share(self, predicate) -> float | None:
        if not self.matches:
            return None
        return sum(1 for m in self.matches if predicate(m)) / len(self.matches)

    @property
    def mark_acc(self) -> float | None:
        return self._share(lambda m: m.mark == "ok")

    @property
    def width_acc(self) -> float | None:
        return self._share(lambda m: m.width in WIDTH_OK)

    @property
    def width_exact_acc(self) -> float | None:
        return self._share(lambda m: m.width == "exact")

    @property
    def room_acc(self) -> float | None:
        return self._share(lambda m: m.room == "ok")

    @property
    def tight_rate(self) -> float | None:
        return self._share(lambda m: m.distance <= self.tight_radius)

    @property
    def loc_err_median_px(self) -> float | None:
        return statistics.median(m.distance for m in self.matches) if self.matches else None

    @property
    def loc_err_median_rel(self) -> float | None:
        med = self.loc_err_median_px
        return None if med is None else med / self.diagonal


def _assembly_widths(refs: list[Row], radius: float) -> list[tuple[float, ...]]:
    """Overall widths of the joined groups each reference unit may belong to (diagnosis only).

    Groups: units with the same mark at the same anchor; all units with the same mark on the plan (an
    assembly can be spread over several anchors, e.g. a three-unit entry); and all units within the
    gate radius, whatever their marks (joined units of different types).
    """
    sized = [o for o in refs if o.width_in is not None]
    totals: list[tuple[float, ...]] = []
    for r in refs:
        same_mark = [o for o in sized if r.mark is not None and normalize_mark(o.mark) == normalize_mark(r.mark)]
        groups = (
            [o for o in same_mark if distance(o, r) <= _SAME_ANCHOR_PX],
            same_mark,
            [o for o in sized if distance(o, r) <= radius],
        )
        totals.append(tuple(sum(o.width_in for o in g) for g in groups if len(g) >= 2))
    return totals


def _nearest(row: Row, others: list[Row]) -> tuple[float, Row | None]:
    best, best_row = float("inf"), None
    for o in others:
        d = distance(row, o)
        if d < best:
            best, best_row = d, o
    return best, best_row


def _describe(row: Row | None, d: float) -> str:
    if row is None:
        return ""
    return f"{d:.0f} px from {row.kind} mark={row.mark} width={row.width_in} room={row.room}"


def order_level_matches(preds: list[Row], refs: list[Row], cfg: EvalConfig) -> int:
    """Units that agree on (mark, width) regardless of location: the plan's order quantities."""
    costs = [[0.0 if compare_mark(p.mark, r.mark) == "ok"
              and compare_width(p.width_in, r.width_in, cfg, pred_invalid=p.width_invalid) in WIDTH_OK
              else None for r in refs] for p in preds]
    return len(match_with_unmatched_cost(costs, cfg.unmatched_cost))


def takeoffbench_rollup(preds: list[Row], refs: list[Row], cfg: EvalConfig) -> tuple[float, float, float]:
    """Deterministic (mark, width) spec-rollup analogue of TakeoffBench-v1 (Coverage^0.4 * P@.25^0.6).

    Reference units are grouped into distinct (normalized mark, width) specifications with reference
    quantities. Predicted rows matching a spec (within the width tolerance, closest reference width
    first) add to its predicted quantity. Coverage is the share of reference specs with predicted
    quantity >= 1; P@.25 is the share of covered specs whose predicted quantity is within 25% of the
    reference quantity; unmatched extra predicted specs do not enter either denominator.
    """
    if not refs:
        return 1.0, 1.0, 1.0
    gt_specs: dict[tuple[str | None, float | None], int] = {}
    for r in refs:
        key = (normalize_mark(r.mark), r.width_in)
        gt_specs[key] = gt_specs.get(key, 0) + 1
    pred_counts = {k: 0 for k in gt_specs}
    for p in preds:
        nm = normalize_mark(p.mark)
        cands = [k for k in gt_specs
                 if k[0] == nm and compare_width(p.width_in, k[1], cfg, pred_invalid=p.width_invalid) in WIDTH_OK]
        if cands:
            best = min(cands, key=lambda k: (0.0 if k[1] is None else abs((p.width_in or 0.0) - k[1]), k[1] or -1.0))
            pred_counts[best] += 1
    covered = [k for k in gt_specs if pred_counts[k] > 0]
    if not covered:
        return 0.0, 0.0, 0.0
    cov = len(covered) / len(gt_specs)
    p25 = sum(1 for k in covered if abs(pred_counts[k] - gt_specs[k]) <= 0.25 * gt_specs[k] + 1e-12) / len(covered)
    comp = (cov ** 0.4) * (p25 ** 0.6) if p25 > 0.0 else 0.0
    return cov, p25, comp


def _is_mislocated_pair(pred: Row, ref: Row, d: float, radius: float, near: float, cfg: EvalConfig) -> bool:
    """Whether an unmatched prediction and unmatched reference plausibly represent the same unit."""
    if d > near:
        return False
    # Inside the gate, location decides: attribute-aware association rejected the pair only for its fields.
    if d <= radius:
        return True
    # Beyond it, conflicting printed marks (e.g. door tag 104A near missed window 101) are not the same unit,
    # and rows without printed marks on both sides need widths that agree within tolerance.
    if pred.mark is not None and ref.mark is not None:
        return compare_mark(pred.mark, ref.mark) == "ok"
    return compare_width(pred.width_in, ref.width_in, cfg, pred_invalid=pred.width_invalid) in WIDTH_OK


def _pair_one_to_one(misses: list[Row], rows: list[Row], limit: float, radius: float, near: float,
                     cfg: EvalConfig) -> list[tuple[int, int]]:
    """Most (miss index, row index) pairs within `limit` that could be the same unit, then least distance."""
    costs = [[d / limit if (d := distance(p, r)) <= limit and _is_mislocated_pair(p, r, d, radius, near, cfg)
              else None for p in rows] for r in misses]
    # Every allowed pair costs <= 1.0, so this unmatched cost guarantees maximum cardinality first.
    return match_with_unmatched_cost(costs, float(max(len(misses), len(rows)) + 1))


def score_run(run: RunOutput, case: Case, cfg: EvalConfig) -> RunScore:
    radius = cfg.gate_frac * case.diagonal
    near = cfg.near_radius_mult * radius
    refs = list(case.rows)
    kinds = {k.lower() for k in cfg.window_kinds}
    windows = [r for r in run.rows if r.kind.lower() in kinds]
    others = [r for r in run.rows if r.kind.lower() not in kinds]

    score = RunScore(model=run.model, case=run.case, run_id=run.run_id, status=run.status, radius=radius,
                     diagonal=case.diagonal, tight_radius=cfg.tight_frac * case.diagonal, n_ref=len(refs),
                     n_window_rows=len(windows), n_nonwindow=len(others), n_invalid=run.invalid_rows,
                     time_sec=run.time_sec, cost_usd=run.cost_usd)

    assembly = _assembly_widths(refs, radius)
    pairs = associate(windows, refs, radius, cfg)
    matched_preds = {i for i, _ in pairs}
    matched_refs = {j for _, j in pairs}
    for i, j in pairs:
        p, r = windows[i], refs[j]
        fields = {
            "mark": compare_mark(p.mark, r.mark),
            "width": compare_width(p.width_in, r.width_in, cfg, assembly[j], pred_invalid=p.width_invalid),
            "room": compare_room(p.room, r.room),
        }
        ok = {"mark": fields["mark"] == "ok", "width": fields["width"] in WIDTH_OK, "room": fields["room"] == "ok"}
        score.matches.append(MatchedPair(pred=p, ref=r, distance=distance(p, r), strict=all(
            ok[f] for f in cfg.strict_fields), **fields))

    free_preds = [p for i, p in enumerate(windows) if i not in matched_preds]
    free_refs = [r for j, r in enumerate(refs) if j not in matched_refs]
    found_refs = [r for j, r in enumerate(refs) if j in matched_refs]

    # Classify FPs first so duplicates on already-matched openings are not also paired as mislocated FNs.
    mislocated_preds: list[Row] = []
    for p in free_preds:
        d_found, found = _nearest(p, found_refs)
        d_free, free = _nearest(p, free_refs)
        if d_found <= radius and d_found <= d_free:
            reason, detail = "extra_unit", _describe(found, d_found)
        elif free is not None and _is_mislocated_pair(p, free, d_free, radius, near, cfg):
            reason, detail = "mislocated", _describe(free, d_free)
            mislocated_preds.append(p)
        else:  # no reference inside the gate (any free one there would be a mislocated pair)
            d_ref, ref = _nearest(p, refs)
            reason, detail = "no_nearby_reference", _describe(ref, d_ref)
        score.false_positives.append(Unmatched(p, reason, detail))

    reasons: dict[int, tuple[str, str]] = {}
    pending: list[int] = []
    for k, r in enumerate(free_refs):
        d_sib, sib = _nearest(r, found_refs)
        d_other, other = _nearest(r, others)
        if d_sib <= _SAME_ANCHOR_PX:
            reasons[k] = ("assembly_collapsed", _describe(sib, d_sib))
        elif d_other <= radius:
            reasons[k] = ("labeled_non_window", _describe(other, d_other))
        else:
            pending.append(k)

    def pair_up(miss_ids: list[int], row_ids: list[int], limit: float) -> list[tuple[int, int]]:
        found = _pair_one_to_one([free_refs[k] for k in miss_ids], [mislocated_preds[j] for j in row_ids],
                                 limit, radius, near, cfg)
        return [(miss_ids[a], row_ids[b]) for a, b in found]

    # Pair the remaining misses with mislocated rows one-to-one: first inside the gate, where the row is the unit
    # found with wrong fields, then within near_radius_mult x R (diagnosis only).
    inside = pair_up(pending, list(range(len(mislocated_preds))), radius)
    used_misses, used_rows = {k for k, _ in inside}, {j for _, j in inside}
    beyond = pair_up([k for k in pending if k not in used_misses],
                     [j for j in range(len(mislocated_preds)) if j not in used_rows], near)
    for k, j in inside + beyond:
        p = mislocated_preds[j]
        reasons[k] = ("mislocated", _describe(p, distance(p, free_refs[k])))
    for k in pending:
        if k not in reasons:
            d_any, any_pred = _nearest(free_refs[k], free_preds)
            reasons[k] = ("missed", _describe(any_pred, d_any) if any_pred is not None else "")
    score.false_negatives = [Unmatched(r, *reasons[k]) for k, r in enumerate(free_refs)]

    # Detection: every attribute-aware pair, plus each miss whose mislocated row lies inside the gate. Duplicates at
    # found openings are extra_unit and never count, so Detection F1 agrees with the error classes.
    score.spatial_tp = score.tp + len(inside)
    score.order_matched = order_level_matches(windows, refs, cfg)
    score.tb_coverage, score.tb_p25, score.tb_composite = takeoffbench_rollup(windows, refs, cfg)
    return score
