import itertools
import random
import unittest

from takeoff_eval.assignment import match_with_unmatched_cost, solve_assignment


def brute_force_objective(costs, unmatched):
    """Exhaustive optimum of: sum(matched pair costs) + unmatched * (#free rows + #free cols)."""
    n = len(costs)
    m = len(costs[0]) if n else 0
    best = unmatched * (n + m)
    rows = range(n)
    for k in range(1, min(n, m) + 1):
        for chosen_rows in itertools.combinations(rows, k):
            for cols in itertools.permutations(range(m), k):
                pair_costs = [costs[i][j] for i, j in zip(chosen_rows, cols)]
                if any(c is None for c in pair_costs):
                    continue
                best = min(best, sum(pair_costs) + unmatched * (n + m - 2 * k))
    return best


def objective(costs, pairs, unmatched):
    n = len(costs)
    m = len(costs[0]) if n else 0
    return sum(costs[i][j] for i, j in pairs) + unmatched * (n + m - 2 * len(pairs))


class SolveAssignmentTest(unittest.TestCase):
    def test_square_matrix_finds_known_optimum(self):
        costs = [[4, 1, 3], [2, 0, 5], [3, 2, 2]]
        self.assertEqual(solve_assignment(costs), [1, 0, 2])

    def test_rectangular_matrix_assigns_every_row_to_a_distinct_column(self):
        costs = [[5, 1, 9], [1, 5, 9]]
        self.assertEqual(solve_assignment(costs), [1, 0])


class PartialMatchingTest(unittest.TestCase):
    def test_matches_brute_force_on_random_instances(self):
        rng = random.Random(7)
        for _ in range(300):
            n, m = rng.randint(0, 4), rng.randint(0, 4)
            costs = [[None if rng.random() < 0.3 else round(rng.uniform(0, 1.3), 3) for _ in range(m)]
                     for _ in range(n)]
            pairs = match_with_unmatched_cost(costs, 0.5)
            self.assertEqual(len({i for i, _ in pairs}), len(pairs), "a row was matched twice")
            self.assertEqual(len({j for _, j in pairs}), len(pairs), "a column was matched twice")
            self.assertTrue(all(costs[i][j] is not None for i, j in pairs), "a forbidden pair was matched")
            self.assertAlmostEqual(objective(costs, pairs, 0.5), brute_force_objective(costs, 0.5), places=9)

    def test_pair_costing_more_than_two_unmatched_rows_is_left_unmatched(self):
        self.assertEqual(match_with_unmatched_cost([[1.05]], 0.5), [])
        self.assertEqual(match_with_unmatched_cost([[0.95]], 0.5), [(0, 0)])

    def test_empty_sides_return_no_pairs(self):
        self.assertEqual(match_with_unmatched_cost([], 0.5), [])
        self.assertEqual(match_with_unmatched_cost([[], []], 0.5), [])


if __name__ == "__main__":
    unittest.main()
