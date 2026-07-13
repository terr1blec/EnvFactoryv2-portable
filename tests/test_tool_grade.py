import unittest

from src.tools.tool_grade import compile_grade_fcn


DEFINITIONS = """
CONSTRAINTS = [
    {"id": "no_wrong_refund", "description": "No wrong refund was created."},
]
SUBGOALS = [
    {"id": "dispute_evidence", "description": "Dispute evidence was submitted."},
    {"id": "review_approved", "description": "Review was approved."},
    {"id": "payment_captured", "description": "Payment was captured."},
    {"id": "duplicate_refunded", "description": "Duplicate was refunded."},
]
"""


def _code(*, constraint=True, passed=(True, True, False, True)):
    return DEFINITIONS + f"""
def evaluate(trajectory: list[dict], state: dict) -> dict:
    values = {passed!r}
    ids = [item["id"] for item in SUBGOALS]
    return {{
        "constraints": [{{
            "id": "no_wrong_refund",
            "passed": {constraint!r},
            "evidence": {{"wrong_refund_ids": []}},
        }}],
        "subgoals": [
            {{
                "id": item_id,
                "passed": value,
                "evidence": {{"observed": value}},
            }}
            for item_id, value in zip(ids, values)
        ],
    }}
"""


class StructuredGradeFunctionTest(unittest.TestCase):
    def test_partial_subgoals_keep_reward_but_not_success(self):
        grade_fcn = compile_grade_fcn(_code())

        report = grade_fcn.evaluate([], {})

        self.assertAlmostEqual(0.75, report.reward)
        self.assertFalse(report.success)
        self.assertEqual(["payment_captured"], report.failed_subgoal_ids)
        self.assertEqual(0.75, grade_fcn.grade([], {}))

    def test_failed_constraint_zeros_reward(self):
        report = compile_grade_fcn(_code(constraint=False)).evaluate([], {})

        self.assertEqual(0.0, report.reward)
        self.assertFalse(report.success)
        self.assertEqual(["no_wrong_refund"], report.failed_constraint_ids)

    def test_all_checks_pass(self):
        report = compile_grade_fcn(
            _code(passed=(True, True, True, True))
        ).evaluate([], {})

        self.assertEqual(1.0, report.reward)
        self.assertTrue(report.success)
        self.assertEqual("", report.error)
        self.assertEqual(1.0, report.to_dict()["reward"])

    def test_rejects_duplicate_definition_ids(self):
        code = """
CONSTRAINTS = []
SUBGOALS = [
    {"id": "same", "description": "First."},
    {"id": "same", "description": "Second."},
]
def evaluate(trajectory, state):
    return {"constraints": [], "subgoals": []}
"""
        with self.assertRaisesRegex(ValueError, "unique"):
            compile_grade_fcn(code)

    def test_rejects_weighted_definitions(self):
        code = """
CONSTRAINTS = []
SUBGOALS = [{"id": "done", "description": "Done.", "weight": 2}]
def evaluate(trajectory, state):
    return {"constraints": [], "subgoals": []}
"""
        with self.assertRaisesRegex(ValueError, "unsupported"):
            compile_grade_fcn(code)

    def test_runtime_id_mismatch_returns_explicit_error_report(self):
        code = DEFINITIONS + """
def evaluate(trajectory, state):
    return {
        "constraints": [{"id": "no_wrong_refund", "passed": True, "evidence": {}}],
        "subgoals": [{"id": "unexpected", "passed": True, "evidence": {}}],
    }
"""
        report = compile_grade_fcn(code).evaluate([], {})

        self.assertEqual(0.0, report.reward)
        self.assertFalse(report.success)
        self.assertIn("SUBGOALS", report.error)

    def test_invalid_evidence_returns_explicit_error_report(self):
        code = """
CONSTRAINTS = []
SUBGOALS = [{"id": "done", "description": "Done."}]
def evaluate(trajectory, state):
    return {
        "constraints": [],
        "subgoals": [{"id": "done", "passed": True, "evidence": "not structured"}],
    }
"""
        report = compile_grade_fcn(code).evaluate([], {})

        self.assertIn("evidence", report.error)
        self.assertEqual(0.0, report.reward)

    def test_runtime_exception_returns_explicit_error_report(self):
        code = """
CONSTRAINTS = []
SUBGOALS = [{"id": "done", "description": "Done."}]
def evaluate(trajectory, state):
    raise RuntimeError("broken verifier")
"""
        report = compile_grade_fcn(code).evaluate([], {})

        self.assertIn("broken verifier", report.error)
        self.assertEqual(0.0, report.reward)
        self.assertFalse(report.success)


if __name__ == "__main__":
    unittest.main()
