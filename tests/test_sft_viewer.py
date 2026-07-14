import json
import tempfile
import unittest
from pathlib import Path

from src.app import data_viewer


class SftViewerTest(unittest.TestCase):
    def setUp(self):
        self.tempdir = tempfile.TemporaryDirectory()
        self.addCleanup(self.tempdir.cleanup)
        root = Path(self.tempdir.name)
        folder = root / "queries_live"
        folder.mkdir()
        fixture = json.loads(
            Path("tests/fixtures/judge_sft_sample.json").read_text(encoding="utf-8")
        )
        self.sample_path = folder / "live-sample.json"
        self.sample_path.write_text(
            json.dumps(fixture),
            encoding="utf-8",
        )

        self.original_root = data_viewer._DATA_ROOT
        data_viewer._DATA_ROOT = str(root)
        data_viewer._scan_cache = None
        data_viewer._sample_cache = {}
        self.addCleanup(self._restore_viewer)
        data_viewer.app.config.update(TESTING=True)
        self.client = data_viewer.app.test_client()

    def _restore_viewer(self):
        data_viewer._DATA_ROOT = self.original_root
        data_viewer._scan_cache = None
        data_viewer._sample_cache = {}

    def test_task_api_exposes_exact_judge_sft_preview(self):
        response = self.client.get("/api/sample/live-sample/task/0/0")

        self.assertEqual(200, response.status_code)
        attempt = response.get_json()["attempts"][0]
        preview = attempt["judge_sft"]
        self.assertTrue(preview["available"])
        self.assertTrue(preview["eligible_all"])
        self.assertTrue(preview["eligible_verified"])
        self.assertEqual("system", preview["messages"][0]["role"])
        self.assertEqual("call_0001_00", preview["messages"][2]["tool_calls"][0]["id"])
        self.assertEqual("call_0001_00", preview["messages"][3]["tool_call_id"])
        self.assertEqual("demo_get", preview["tools"][0]["function"]["name"])
        self.assertTrue(preview["metadata"]["grade_agreement"])
        self.assertTrue(preview["metadata"]["grade_success"])
        self.assertEqual(
            "record_exists",
            preview["metadata"]["grade_report"]["subgoals"][0]["id"],
        )
        self.assertEqual("ajbench", preview["metadata"]["trajectory_mode"])
        self.assertEqual("max_tool_rounds", attempt["termination_reason"])
        self.assertEqual(
            "max_tool_rounds",
            preview["metadata"]["termination_reason"],
        )
        self.assertEqual(0, preview["metadata"]["judge_retry_count"])
        self.assertEqual([], preview["metadata"]["judge_retry_errors"])

    def test_parser_includes_uncommitted_current_turn(self):
        raw = json.loads(Path("tests/fixtures/judge_sft_sample.json").read_text(encoding="utf-8"))
        raw["current_turn"] = raw["turns"][0]
        raw["turns"] = []

        parsed = data_viewer.parse_sample_data(raw, "current.json")

        self.assertEqual(1, parsed["n_turns"])
        self.assertEqual("Check the record", parsed["turns"][0]["tasks"][0]["query"])

    def test_page_contains_solve_and_judge_sft_tabs(self):
        response = self.client.get("/?sample=live-sample")

        self.assertEqual(200, response.status_code)
        html = response.get_data(as_text=True)
        self.assertIn("Solve Trajectory", html)
        self.assertIn("Judge SFT", html)
        self.assertIn("Full trajectory", html)
        self.assertIn("AJ-Bench summary", html)
        self.assertIn("Grade Function", html)
        self.assertIn("Grade Report", html)
        self.assertIn("cal 100%", html)
        self.assertIn("held n/a", html)

    def test_task_api_exposes_grade_split_metrics(self):
        response = self.client.get("/api/sample/live-sample/task/0/0")

        self.assertEqual(200, response.status_code)
        data = response.get_json()
        self.assertEqual([0], data["grade_calibration_indices"])
        self.assertEqual([], data["grade_heldout_indices"])
        self.assertEqual(1.0, data["grade_calibration_consistency"])
        self.assertIsNone(data["grade_heldout_consistency"])

    def test_legacy_task_keeps_consistency_without_split_metadata(self):
        raw = json.loads(self.sample_path.read_text(encoding="utf-8"))
        task = raw["turns"][0]["tasks"][0]
        for key in (
            "grade_calibration_indices",
            "grade_heldout_indices",
            "grade_calibration_consistency",
            "grade_heldout_consistency",
        ):
            task.pop(key, None)
        self.sample_path.write_text(json.dumps(raw), encoding="utf-8")
        data_viewer._scan_cache = None
        data_viewer._sample_cache = {}

        response = self.client.get("/api/sample/live-sample/task/0/0")

        self.assertEqual(200, response.status_code)
        data = response.get_json()
        self.assertEqual(1.0, data["consistency"])
        self.assertFalse(data["has_grade_split"])


if __name__ == "__main__":
    unittest.main()
