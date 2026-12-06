"""Optimal one-to-one assignment (Hungarian algorithm), pure Python.

`match_with_unmatched_cost` is the entry point used by the evaluator: it finds the partial matching
that minimizes  sum(cost of matched pairs) + unmatched_cost * (number of unmatched rows and columns).
"""
from __future__ import annotations

from typing import Sequence

_BIG = 1e9


def solve_assignment(cost: Sequence[Sequence[float]]) -> list[int]:
    """Minimum-cost assignment of every row of an n x m matrix (n <= m) to a distinct column.

    Shortest-augmenting-path Hungarian algorithm with potentials, O(n^2 m). Returns the column
    index assigned to each row.
    """
    n = len(cost)
    if n == 0:
        return []
    m = len(cost[0])
    if n > m:
        raise ValueError("solve_assignment needs at least as many columns as rows")
    inf = float("inf")
    u = [0.0] * (n + 1)
    v = [0.0] * (m + 1)
    owner = [0] * (m + 1)  # owner[j] = row (1-based) currently assigned to column j
    way = [0] * (m + 1)
    for i in range(1, n + 1):
        owner[0] = i
        j0 = 0
        minv = [inf] * (m + 1)
        used = [False] * (m + 1)
        while True:
            used[j0] = True
            i0 = owner[j0]
            row = cost[i0 - 1]
            delta, j1 = inf, 0
            for j in range(1, m + 1):
                if not used[j]:
                    cur = row[j - 1] - u[i0] - v[j]
                    if cur < minv[j]:
                        minv[j], way[j] = cur, j0
                    if minv[j] < delta:
                        delta, j1 = minv[j], j
            for j in range(m + 1):
                if used[j]:
                    u[owner[j]] += delta
                    v[j] -= delta
                else:
                    minv[j] -= delta
            j0 = j1
            if owner[j0] == 0:
                break
        while j0:
            j1 = way[j0]
            owner[j0] = owner[j1]
            j0 = j1
    result = [-1] * n
    for j in range(1, m + 1):
        if owner[j]:
            result[owner[j] - 1] = j - 1
    return result


def _components(n: int, m: int, edges: list[tuple[int, int]]) -> list[tuple[list[int], list[int]]]:
    """Connected components of the bipartite candidate graph (rows 0..n-1, columns n..n+m-1)."""
    parent = list(range(n + m))

    def find(a: int) -> int:
        while parent[a] != a:
            parent[a] = parent[parent[a]]
            a = parent[a]
        return a

    for i, j in edges:
        ri, rj = find(i), find(n + j)
        if ri != rj:
            parent[ri] = rj
    groups: dict[int, tuple[list[int], list[int]]] = {}
    for i, j in edges:
        root = find(i)
        rows, cols = groups.setdefault(root, ([], []))
        if i not in rows:
            rows.append(i)
        if j not in cols:
            cols.append(j)
    return list(groups.values())


def match_with_unmatched_cost(pair_costs: Sequence[Sequence[float | None]], unmatched_cost: float
                              ) -> list[tuple[int, int]]:
    """Optimal partial matching between rows and columns.

    `pair_costs[i][j]` is the cost of matching row i with column j, or None if the pair is not allowed.
    Leaving a row or a column unmatched costs `unmatched_cost` each. Returns sorted (row, column) pairs.
    """
    n = len(pair_costs)
    m = len(pair_costs[0]) if n else 0
    if n == 0 or m == 0:
        return []
    # A pair is only worth matching if it is cheaper than leaving both sides unmatched.
    edges = [(i, j) for i in range(n) for j in range(m)
             if pair_costs[i][j] is not None and pair_costs[i][j] < 2 * unmatched_cost]
    pairs: list[tuple[int, int]] = []
    # Candidate pairs are local (a distance gate), so the graph splits into small independent clusters.
    for rows, cols in _components(n, m, edges):
        r, c = len(rows), len(cols)
        size = r + c
        # Square matrix: [real pairs | row i unmatched] over [column j unmatched | dummy-dummy (free)].
        matrix = [[_BIG] * size for _ in range(size)]
        for a, i in enumerate(rows):
            for b, j in enumerate(cols):
                cost = pair_costs[i][j]
                if cost is not None and cost < 2 * unmatched_cost:
                    matrix[a][b] = cost
            matrix[a][c + a] = unmatched_cost
        for b in range(c):
            matrix[r + b][b] = unmatched_cost
            for k in range(r):
                matrix[r + b][c + k] = 0.0
        assignment = solve_assignment(matrix)
        for a, b in enumerate(assignment[:r]):
            if b < c and matrix[a][b] < _BIG:
                pairs.append((rows[a], cols[b]))
    return sorted(pairs)
