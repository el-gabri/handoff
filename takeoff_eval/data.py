"""Reference and prediction loading with explicit validation issues.

Nothing is dropped silently: unreadable files, unknown cases, duplicate, missing or unexpected runs,
unusable rows and coerced values are all recorded as `Issue`s and written to the results.
"""
from __future__ import annotations

import json
import math
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Mapping, Sequence


@dataclass(frozen=True)
class Row:
    kind: str
    mark: str | None
    x: float
    y: float
    width_in: float | None
    room: str | None
    width_invalid: bool = False
    source_index: int = -1


@dataclass(frozen=True)
class Case:
    name: str
    plan_path: str
    plan_size: tuple[int, int]
    rows: tuple[Row, ...]
    request: str = ""
    supporting: tuple[str, ...] = ()
    project_group: str = ""

    @property
    def diagonal(self) -> float:
        return math.hypot(*self.plan_size)


@dataclass
class Issue:
    severity: str  # "error" or "warning"
    source: str
    message: str
    model: str | None = None
    case: str | None = None
    run_id: int | None = None


@dataclass
class RunOutput:
    model: str
    case: str
    run_id: int
    rows: list[Row]
    invalid_rows: int = 0
    time_sec: float | None = None
    cost_usd: float | None = None
    status: str = "ok"  # "ok", "missing" or "invalid"


@dataclass
class ModelOutputs:
    model: str
    path: str
    runs: dict[tuple[str, int], RunOutput] = field(default_factory=dict)


def _is_number(value) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


_FEET_INCHES = re.compile(
    r"""^\s*(?:(?P<ft>\d+(?:\.\d+)?)\s*(?:'|ft\.?|feet)\s*-?\s*)?
        (?:(?P<inch>\d+(?:\.\d+)?(?:\s+\d+/\d+)?|\d+/\d+)\s*(?:"|''|in\.?|inch(?:es)?)?)?\s*$""",
    re.IGNORECASE | re.VERBOSE)


def _inches(text: str) -> float:
    total = 0.0
    for part in text.split():
        if "/" in part:
            num, den = part.split("/")
            total += float(num) / float(den)
        else:
            total += float(part)
    return total


def parse_width(value) -> tuple[float | None, bool]:
    """Width in inches from a number, a numeric string or a feet-inch string such as 3'-4".

    Returns (inches, invalid). Null stays null: an unknown width is not zero.
    """
    if value is None:
        return None, False
    if _is_number(value):
        return (float(value), False) if value > 0 else (None, True)
    if isinstance(value, str):
        text = value.strip()
        try:
            number = float(text)
            return (number, False) if number > 0 and math.isfinite(number) else (None, True)
        except ValueError:
            pass
        m = _FEET_INCHES.match(text)
        if m and (m.group("ft") or m.group("inch")):
            inches = float(m.group("ft") or 0) * 12 + (_inches(m.group("inch")) if m.group("inch") else 0.0)
            if inches > 0:
                return inches, False
    return None, True


def _label(value, name: str, warn) -> str | None:
    if value is None or isinstance(value, str):
        return value
    warn(f"{name} {value!r} is not a string; compared as {str(value)!r}")
    return str(value)


def parse_row(obj, index: int, error, warn, plan_size: tuple[int, int] | None = None) -> Row | None:
    """One reference or prediction row, or None (after reporting why) when it cannot be used."""
    if not isinstance(obj, dict):
        error(f"row {index} is not an object")
        return None
    kind = obj.get("kind")
    if not isinstance(kind, str) or not kind.strip():
        error(f"row {index} has no readable kind: {kind!r}")
        return None
    loc = obj.get("location")
    if not (isinstance(loc, (list, tuple)) and len(loc) == 2 and all(_is_number(v) for v in loc)):
        error(f"row {index} has an unusable location: {loc!r}")
        return None
    x, y = float(loc[0]), float(loc[1])
    if plan_size is not None and not (0 <= x <= plan_size[0] and 0 <= y <= plan_size[1]):
        warn(f"row {index} location ({x:.0f}, {y:.0f}) is outside the {plan_size[0]}x{plan_size[1]} plan")
    raw_width = obj.get("width_in")
    width, width_invalid = parse_width(raw_width)
    if width_invalid:
        warn(f"row {index} width_in {raw_width!r} is not a positive width in inches; scored as wrong")
    elif isinstance(raw_width, str):
        warn(f"row {index} width_in {raw_width!r} read as {width:g} in")
    return Row(kind=kind.strip().lower(), mark=_label(obj.get("mark"), f"row {index} mark", warn), x=x, y=y,
               width_in=width, room=_label(obj.get("room"), f"row {index} room", warn),
               width_invalid=width_invalid, source_index=index)


def load_cases(ref_dir: Path) -> dict[str, Case]:
    """Reference files; a malformed reference is a broken benchmark, so it raises."""
    cases: dict[str, Case] = {}
    for path in sorted(Path(ref_dir).glob("*.json")):
        obj = json.loads(path.read_text(encoding="utf-8"))

        def fail(message: str, _path=path):
            raise ValueError(f"{_path.name}: {message}")

        size = obj.get("floor_plan_size_px")
        if not (isinstance(size, list) and len(size) == 2 and all(_is_number(v) and v > 0 for v in size)):
            fail(f"floor_plan_size_px is not [width, height]: {size!r}")
        rows = [parse_row(r, i, fail, lambda _m: None) for i, r in enumerate(obj.get("rows", []))]
        cases[path.stem] = Case(
            name=path.stem, plan_path=obj.get("floor_plan", ""), plan_size=(int(size[0]), int(size[1])),
            rows=tuple(rows), request=obj.get("input", ""), supporting=tuple(obj.get("supporting_rois", [])),
            project_group=obj.get("project_group", ""))
    if not cases:
        raise ValueError(f"no reference files found in {ref_dir}")
    return cases


def _number_or_none(entry: dict, key: str, warn) -> float | None:
    value = entry.get(key)
    if _is_number(value) and value >= 0:
        return float(value)
    warn(f"{key} {value!r} is not a non-negative number; left unknown")
    return None


def _load_file(path: Path, cases: Mapping[str, Case], expected_runs: Sequence[int], kinds: set[str],
               taken: set[str], issues: list[Issue]) -> ModelOutputs | None:
    def report(severity, message, model=None, case=None, run_id=None):
        issues.append(Issue(severity, path.name, message, model, case, run_id))

    try:
        obj = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        report("error", f"unreadable model file: {exc}")
        return None
    if not isinstance(obj, dict) or not isinstance(obj.get("takeoff_preds"), list):
        report("error", "model file has no takeoff_preds list")
        return None
    model = str(obj["model_id"]) if obj.get("model_id") is not None else path.stem
    if obj.get("model_id") is None:
        report("warning", f"no model_id; using the file name {model!r}", model)
    if model in taken:
        report("warning", f"model_id {model!r} already used by another file; renamed", model)
        model = f"{model} ({path.stem})"
    taken.add(model)
    out = ModelOutputs(model=model, path=str(path))

    for k, entry in enumerate(obj["takeoff_preds"]):
        if not isinstance(entry, dict):
            report("error", f"takeoff_preds[{k}] is not an object; ignored", model)
            continue
        case_name, run_id = entry.get("valid_file_name"), entry.get("run_id")
        if not isinstance(case_name, str) or case_name not in cases:  # a list or object here must not stop the run
            report("error", f"takeoff_preds[{k}] refers to unknown case {case_name!r}; ignored", model)
            continue
        if isinstance(run_id, str) and run_id.strip().isdigit():
            report("warning", f"run_id {run_id!r} is a string; read as {int(run_id)}", model, case_name)
            run_id = int(run_id)
        if not isinstance(run_id, int) or isinstance(run_id, bool):
            report("error", f"takeoff_preds[{k}] has an unusable run_id {run_id!r}; ignored", model, case_name)
            continue
        if (case_name, run_id) in out.runs:
            report("error", f"duplicate entry for {case_name} run {run_id}; kept the first", model, case_name, run_id)
            continue
        if run_id not in expected_runs:
            report("warning", f"run {run_id} is not one of the expected runs ({', '.join(map(str, expected_runs))}); "
                              "scored as an extra run", model, case_name, run_id)

        def warn(message, _c=case_name, _r=run_id):
            report("warning", message, model, _c, _r)

        def error(message, _c=case_name, _r=run_id):
            report("error", message, model, _c, _r)

        run = RunOutput(model=model, case=case_name, run_id=run_id, rows=[],
                        time_sec=_number_or_none(entry, "time_to_takeoff_sec", warn),
                        cost_usd=_number_or_none(entry, "cost_usd", warn))
        raw_rows = entry.get("rows")
        if not isinstance(raw_rows, list):
            error(f"rows is not a list ({type(raw_rows).__name__}); scored as an empty output")
            run.status = "invalid"
        else:
            plan_size = cases[case_name].plan_size
            for i, raw in enumerate(raw_rows):
                parsed = parse_row(raw, i, error, warn, plan_size)
                if parsed is not None:
                    run.rows.append(parsed)
                    continue
                raw_kind = raw.get("kind") if isinstance(raw, dict) else None
                if not isinstance(raw_kind, str) or raw_kind.strip().lower() in kinds:
                    run.invalid_rows += 1  # an unusable claimed window counts as a false positive
        out.runs[(case_name, run_id)] = run

    for case_name in cases:
        for run_id in expected_runs:
            if (case_name, run_id) not in out.runs:
                report("error", f"missing output for {case_name} run {run_id}; scored as an empty takeoff",
                       model, case_name, run_id)
                out.runs[(case_name, run_id)] = RunOutput(model=model, case=case_name, run_id=run_id, rows=[],
                                                          status="missing")
    return out


def load_models(pred_dir: Path, cases: Mapping[str, Case], expected_runs: Sequence[int] = (1, 2),
                window_kinds: Sequence[str] = ("window",)) -> tuple[dict[str, ModelOutputs], list[Issue]]:
    """Every `*.json` in `pred_dir` is one system; adding a file adds a system."""
    issues: list[Issue] = []
    models: dict[str, ModelOutputs] = {}
    kinds = {k.lower() for k in window_kinds}
    taken: set[str] = set()
    for path in sorted(Path(pred_dir).glob("*.json")):
        loaded = _load_file(path, cases, expected_runs, kinds, taken, issues)
        if loaded is not None:
            models[loaded.model] = loaded
    return models, issues
