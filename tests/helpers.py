"""Small builders shared by the sanity tests."""
from __future__ import annotations

from takeoff_eval.config import EvalConfig
from takeoff_eval.data import Case, Row, RunOutput

# A 3000 x 4000 plan has a 5000 px diagonal, so the default 2% gate is exactly 100 px.
PLAN_SIZE = (3000, 4000)
CFG = EvalConfig()


def row(x, y, mark="A", width=36.0, room="kitchen", kind="window", index=-1):
    return Row(kind=kind, mark=mark, x=float(x), y=float(y), width_in=width, room=room, source_index=index)


def case(rows, name="example_99", size=PLAN_SIZE):
    return Case(name=name, plan_path=f"inputs/{name}/floor_plan.png", plan_size=size, rows=tuple(rows))


def run(rows, model="m", case_name="example_99", run_id=1, status="ok", invalid_rows=0,
        time_sec=10.0, cost_usd=0.01):
    return RunOutput(model=model, case=case_name, run_id=run_id, rows=list(rows), invalid_rows=invalid_rows,
                     time_sec=time_sec, cost_usd=cost_usd, status=status)
