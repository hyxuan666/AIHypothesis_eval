"""Partial-target scoring must preserve complete-data scores and missingness."""
import unittest

import numpy as np

from .prepare_scores import depmap_target_scores


class PartialTargetsTest(unittest.TestCase):
    def setUp(self):
        self.effects = np.array([[-.8, np.nan], [-.6, -.5], [-.2, .1], [0, .2]], dtype=np.float32)
        self.genes = [{"ensembl": "ENSG1", "gene": "A", "depmap_column": "A (1)"},
                      {"ensembl": "ENSG2", "gene": "B", "depmap_column": "B (2)"},
                      {"ensembl": "ENSG3", "gene": "C", "depmap_column": ""}]
        self.columns = {"A (1)": 0, "B (2)": 1}

    def test_complete_target_matches_original_float32_arithmetic(self):
        value, details = depmap_target_scores(self.effects, [0, 1], self.genes[:1], self.columns)
        expected = float(np.median(self.effects[:, 0]) - np.median(self.effects[[0, 1], 0]))
        self.assertEqual(value, expected)
        self.assertEqual(details[0]["pan_models"], 4)
        self.assertEqual(details[0]["cancer_models"], 2)

    def test_partial_targets_and_measurements_keep_actual_denominators(self):
        value, details = depmap_target_scores(self.effects, [0, 1], self.genes, self.columns)
        self.assertAlmostEqual(value, .6, places=6)
        self.assertEqual(details[1]["pan_models"], 3)
        self.assertEqual(details[1]["cancer_models"], 1)
        self.assertIsNone(details[2]["selectivity"])
        self.assertEqual(details[2]["missing_reason"], "no_matrix_column")

    def test_unmeasured_target_is_missing_instead_of_zero(self):
        value, details = depmap_target_scores(self.effects, [0], self.genes[1:], self.columns)
        self.assertIsNone(value)
        self.assertEqual(details[0]["missing_reason"], "no_finite_measurements")
        self.assertEqual(details[0]["pan_models"], 3)
        self.assertEqual(details[0]["cancer_models"], 0)


if __name__ == "__main__":
    unittest.main()
