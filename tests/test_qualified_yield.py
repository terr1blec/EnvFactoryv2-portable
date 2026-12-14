import copy
import json
from pathlib import Path
import tempfile
import unittest

from src.analysis.qualified_yield import build_report, digest, project_log


def save(path, value):
    path.write_text(json.dumps(value, indent=2, sort_keys=True) + "\n")
    return digest(path.read_bytes())


def synthetic(root):
    runs = []
    for i, (prompt, completion) in enumerate([(100, 20), (30, 20), (60, 20), (130, 20), (80, 20)]):
        request = {"request_id": f"r{i}", "model": "synthetic", "outcome": "error" if i == 1 else "ok",
                   "duration_seconds": 1, "usage": {"prompt_tokens": prompt, "completion_tokens": completion,
                                                  "reasoning_tokens": 10, "cache_hit_tokens": 0}}
        runs.append({"kind": "agent_run", "schema": 1, "run_id": f"run{i}", "stage": "QueryGen",
                     "retries": {"timeout": 1} if i == 1 else {}, "requests": [request]})
    production = {"_telemetry": runs}
    evaluation = copy.deepcopy({"_telemetry": [runs[0]]})
    evaluation["_telemetry"][0]["run_id"] = "eval-run"
    evaluation["_telemetry"][0]["requests"][0].update(request_id="eval-request", usage={"prompt_tokens": 180, "completion_tokens": 20})
    sources = []
    for name, data, role in (("production.json", production, "production"), ("evaluation.json", evaluation, "evaluation"),
                             ("snapshot.json", {"_telemetry": [runs[0]]}, "production")):
        sources.append({"path": name, "sha256": save(root / name, data), "role": role})
    candidates = []
    for i, (verdict, decision, cluster) in enumerate([("qualified", "accept", "a"), ("qualified", "accept", "a"),
                                                     ("bad", "accept", "b"), ("qualified", "reject", "c"), ("bad", "reject", "d")]):
        artifact = digest(str(i).encode())
        candidates.append({"id": str(i), "artifact_sha256": artifact, "cluster_sha256": cluster * 64,
                           "complete": True, "decision": decision,
                           "label": {"verdict": verdict, "independent": True, "blinded": True,
                                     "reviewer": "offline-auditor", "artifact_sha256": artifact, "evidence_sha256": "e" * 64}})
    manifest = {"schema": 1, "cohort": "heldout", "baseline_revision": "synthetic-v1",
                "protocol_version": "independent-task-quality-v1", "seed": 1729,
                "budget": {"production_tokens": 500, "evaluation_tokens": 200}, "producers": ["pipeline"],
                "inventory_complete": True, "inventory_evidence_sha256": "f" * 64,
                "candidate_inventory_complete": True, "candidate_inventory_evidence_sha256": "f" * 64,
                "sources": sources, "candidates": candidates,
                "prices": {"synthetic": {"currency": "TEST", "input": 1, "output": 1}}}
    return manifest


class QualifiedYieldTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.manifest = synthetic(self.root)

    def report(self):
        path = self.root / "manifest.json"
        save(path, self.manifest)
        return build_report(path)

    def rewrite_source(self, index, change):
        source = self.manifest["sources"][index]
        path = self.root / source["path"]
        data = json.loads(path.read_text())
        change(data)
        source["sha256"] = save(path, data)

    def test_hand_calculation_failed_retry_discard_dedup_and_evaluation(self):
        report = self.report()
        self.assertEqual(report["cost"]["production"]["requests"], 5)
        self.assertEqual(report["cost"]["production"]["failed_requests"], 1)
        self.assertEqual(report["cost"]["production"]["total_tokens"], 500)
        self.assertEqual(report["cost"]["evaluation"]["total_tokens"], 200)
        self.assertEqual(report["cost"]["production"]["observed_tokens"]["reasoning_tokens"], 50)
        self.assertEqual(report["qualified_unique"], 1)
        self.assertEqual(report["qualified_per_million_production_tokens"], 2000)
        self.assertAlmostEqual(report["production_cost_per_qualified"]["TEST"], .0005)
        self.assertEqual(report["independent_review"]["bad_release"]["rate"], .5)
        self.assertEqual(report["independent_review"]["good_rejection"]["rate"], 1 / 3)
        self.assertEqual(report["agent_run_retries"], {"timeout": 1})

    def test_identical_reruns(self):
        self.assertEqual(self.report(), self.report())

    def test_conflicting_duplicate_request_is_rejected(self):
        self.rewrite_source(2, lambda data: data["_telemetry"][0]["requests"][0]["usage"].update(prompt_tokens=101))
        with self.assertRaisesRegex(ValueError, "Conflicting telemetry"):
            self.report()

    def test_missing_usage_even_on_failed_request_makes_denominator_unknown(self):
        self.rewrite_source(0, lambda data: data["_telemetry"][1]["requests"][0].update(usage=None))
        report = self.report()
        self.assertEqual(report["cost"]["production"]["observed_tokens"]["total_tokens"], 450)
        self.assertEqual(report["cost"]["production"]["requests_missing_usage"], 1)
        self.assertIsNone(report["qualified_per_million_production_tokens"])

    def test_attested_empty_output_census_has_zero_yield(self):
        self.manifest["candidates"] = []
        report = self.report()
        self.assertEqual(report["qualified_unique"], 0)
        self.assertEqual(report["qualified_per_million_production_tokens"], 0)
        self.assertIsNone(report["production_cost_per_qualified"]["TEST"])

    def test_zero_token_denominator(self):
        for index in (0, 2):
            self.rewrite_source(index, lambda data: [r["requests"][0].update(usage={"prompt_tokens": 0, "completion_tokens": 0}) for r in data["_telemetry"]])
        self.assertEqual(self.report()["cost"]["production"]["total_tokens"], 0)
        self.assertIsNone(self.report()["qualified_per_million_production_tokens"])

    def test_no_qualified_is_zero_yield_but_undefined_unit_cost(self):
        for candidate in self.manifest["candidates"]:
            candidate["label"]["verdict"] = "bad"
        report = self.report()
        self.assertEqual(report["qualified_per_million_production_tokens"], 0)
        self.assertIsNone(report["production_cost_per_qualified"]["TEST"])
        self.assertIsNone(report["independent_review"]["good_rejection"]["rate"])

    def test_missing_labels_and_protocol_errors_are_unknown_not_rejected(self):
        self.manifest["candidates"][0]["label"] = {"verdict": "protocol_error"}
        self.manifest["candidates"][1].pop("label")
        report = self.report()
        self.assertIsNone(report["qualified_unique"])
        self.assertEqual(report["independent_review"]["verdicts"]["protocol_error"], 1)
        self.assertEqual(report["independent_review"]["verdicts"]["unjudged"], 1)

    def test_pipeline_judge_cannot_supply_independent_label(self):
        self.manifest["candidates"][0]["label"]["reviewer"] = "pipeline"
        with self.assertRaisesRegex(ValueError, "Independent blinded label"):
            self.report()

    def test_incomplete_artifact_cannot_qualify(self):
        self.manifest["candidates"][0]["complete"] = False
        with self.assertRaisesRegex(ValueError, "incomplete artifact"):
            self.report()

    def test_stale_label_and_source_hashes_rejected(self):
        self.manifest["candidates"][0]["label"]["artifact_sha256"] = "0" * 64
        with self.assertRaises(ValueError):
            self.report()
        self.manifest = synthetic(self.root)
        self.manifest["sources"][0]["sha256"] = "0" * 64
        with self.assertRaisesRegex(ValueError, "Source hash mismatch"):
            self.report()

    def test_conflicting_cluster_labels_rejected(self):
        self.manifest["candidates"][0]["label"]["verdict"] = "bad"
        with self.assertRaisesRegex(ValueError, "Conflicting independent"):
            self.report()

    def test_inventory_gaps_and_targeted_cohorts(self):
        self.manifest["inventory_complete"] = False
        self.assertIsNone(self.report()["qualified_per_million_production_tokens"])
        self.manifest["inventory_complete"] = True
        self.manifest["cohort"] = "targeted"
        self.assertEqual(self.report()["frozen"]["cohort"], "targeted")
        self.assertEqual(self.report()["qualified_per_million_production_tokens"], 2000)
        self.manifest["candidate_inventory_complete"] = False
        self.assertIsNone(self.report()["qualified_unique"])

    def test_bad_token_values_are_not_zero_filled(self):
        for value in (True, -1, 1.5, "100"):
            with self.subTest(value=value):
                self.manifest = synthetic(self.root)
                self.rewrite_source(0, lambda data: data["_telemetry"][1]["requests"][0]["usage"].update(prompt_tokens=value))
                self.assertIsNone(self.report()["cost"]["production"]["total_tokens"])

    def test_duplicate_keys_rejected(self):
        path = self.root / "manifest.json"
        path.write_text('{"schema":1,"schema":1}')
        with self.assertRaisesRegex(ValueError, "Duplicate JSON key"):
            build_report(path)

    def test_projection_strips_content_and_binds_raw_source(self):
        path = self.root / "legacy.json"
        save(path, {"ReviewAgent:private-task": [{"prompt": "PRIVATE", "usage": {"prompt_tokens": 10, "completion_tokens": 2, "secret": "PRIVATE"}}]})
        projection = project_log(path, "QueryGen")
        self.assertNotIn("PRIVATE", json.dumps(projection))
        self.assertNotIn("private-task", json.dumps(projection))
        self.assertEqual(projection["source_sha256"], digest(path.read_bytes()))

    def test_mixed_native_and_legacy_stage_is_not_exact(self):
        self.rewrite_source(0, lambda data: data.update({"ReviewAgent": [{"usage": {"prompt_tokens": 5, "completion_tokens": 5}}]}))
        self.manifest["sources"][0]["stage"] = "QueryGen"
        report = self.report()
        self.assertIsNone(report["cost"]["production"]["total_tokens"])
        stage = next(s for s in report["stages"] if s["role"] == "production")
        self.assertFalse(stage["inventory_complete"])
        self.assertIsNone(stage["total_tokens"])

    def test_telemetry_backed_summary_does_not_double_count(self):
        self.rewrite_source(0, lambda data: data.update({"ReviewAgent": [{"usage": {"telemetry_schema": 1, "prompt_tokens": 5000}}]}))
        self.assertEqual(self.report()["cost"]["production"]["total_tokens"], 500)
        self.assertEqual(self.report()["legacy_stage_observations"], [])

    def test_legacy_source_projection_dedup_and_conflict(self):
        raw = self.root / "legacy.json"
        save(raw, {"ReviewAgent:private": [{"usage": {"prompt_tokens": 10, "completion_tokens": 2, "total_tokens": 12}}]})
        projection = project_log(raw, "QueryGen")
        projection_path = self.root / "projection.json"
        self.manifest["sources"].append({"path": raw.name, "sha256": digest(raw.read_bytes()), "stage": "QueryGen", "role": "production"})
        self.manifest["sources"].append({"path": projection_path.name, "sha256": save(projection_path, projection), "role": "production"})
        report = self.report()
        self.assertEqual(report["legacy_stage_observations"][0]["observed"]["total_tokens"], 12)
        projection["records"][0]["usage"]["total_tokens"] = 13
        self.manifest["sources"][-1]["sha256"] = save(projection_path, projection)
        with self.assertRaisesRegex(ValueError, "Conflicting legacy source"):
            self.report()

    def test_projection_cannot_leak_non_numeric_usage_values(self):
        path = self.root / "private.json"
        save(path, {"ReviewAgent": [{"usage": {"prompt_tokens": "PRIVATE", "cost": {"prompt": "PRIVATE"}, "requests": True}}]})
        result = project_log(path, "QueryGen")
        self.assertNotIn("PRIVATE", json.dumps(result))
        self.assertEqual(result["records"][0]["usage"], {"prompt_tokens": None, "cost": None, "requests": None})

    def test_reconciliation_is_validated_but_not_used_as_labels(self):
        from src.eval.toolagent.reconcile import reconcile
        source = self.root / "solver-run"
        source.mkdir()
        save(source / "manifest.json", {"task_count": 1, "planned_attempts": 1,
                                        "config": {"solvers": [{"name": "solver", "n_samples": 1}]}})
        task = {"id": "task-0000", "source": {"dataset_id": "synthetic", "row": 0},
                "query": "synthetic", "messages": [], "envs": [], "initial_state": {}, "tools": []}
        save(source / "tasks.json", [task])
        save(source / "private.json", {"task-0000": {"grade_fcn": "synthetic"}})
        save(self.root / "scores.json", reconcile(source))
        self.manifest["reconciliation"] = {"source": "solver-run", "snapshot": "scores.json"}
        self.manifest["candidates"][0].pop("label")
        report = self.report()
        self.assertEqual(report["reconciliation"]["summary"]["unresolved"], 1)
        self.assertIsNone(report["qualified_unique"])
        task["query"] = "changed"
        save(source / "tasks.json", [task])
        with self.assertRaisesRegex(ValueError, "Stale reconciliation"):
            self.report()

    def test_same_artifact_cannot_inflate_dedup_count(self):
        self.manifest["candidates"][1]["cluster_sha256"] = "f" * 64
        self.manifest["candidates"][1]["artifact_sha256"] = self.manifest["candidates"][0]["artifact_sha256"]
        with self.assertRaisesRegex(ValueError, "Identical artifacts"):
            self.report()

    def test_stage_only_legacy_projection_aggregates_across_stages(self):
        sources = []
        stage_specs = [
            ("EnvGen", 40, 1000, 200, 150),
            ("EcoGen", 50, 1500, 300, 250),
            ("ScenGen", 30, 800, 150, 100),
            ("QueryGen", 70, 2200, 400, 320),
            ("GradeGen", 50, 1400, 250, 200),
        ]
        for idx, (stage, reqs, prompt, completion, reasoning) in enumerate(stage_specs, start=1):
            raw = self.root / f"raw-{idx}.json"
            save(raw, {f"{stage}Agent": [{"usage": {
                "requests": reqs, "prompt_tokens": prompt, "completion_tokens": completion,
                "total_tokens": prompt + completion, "reasoning_tokens": reasoning,
            }}]})
            projected = self.root / f"stage-{idx}.json"
            sha = save(projected, project_log(raw, stage))
            sources.append({"path": projected.name, "sha256": sha, "role": "production"})
        manifest_path = self.root / "stage_only.manifest.json"
        save(manifest_path, {
            "schema": 1, "cohort": "stage_only", "baseline_revision": "legacy-v1",
            "protocol_version": "independent-task-quality-v1", "seed": 1729,
            "budget": {"production_tokens": 10000, "evaluation_tokens": 0}, "producers": ["pipeline"],
            "inventory_complete": False, "inventory_evidence_sha256": "f" * 64,
            "candidate_inventory_complete": False, "candidate_inventory_evidence_sha256": "f" * 64,
            "sources": sources, "candidates": [], "prices": {},
        })
        report = build_report(manifest_path)
        observed = report["legacy_stage_observations"]
        self.assertEqual(sum(row["observed"]["requests"] for row in observed), 240)
        self.assertEqual(sum(row["observed"]["prompt_tokens"] for row in observed), 6900)
        self.assertEqual(sum(row["observed"]["completion_tokens"] for row in observed), 1300)
        self.assertEqual(sum(row["observed"]["total_tokens"] for row in observed), 8200)
        self.assertEqual(sum(row["observed"]["reasoning_tokens"] for row in observed), 1020)
        self.assertIsNone(report["qualified_per_million_production_tokens"])
        self.assertEqual(report["frozen"]["cohort"], "stage_only")


if __name__ == "__main__":
    unittest.main()
