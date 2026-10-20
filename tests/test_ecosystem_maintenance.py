"""Offline regression checks for durable queue transitions and ecosystem selection."""

import asyncio
import logging
import random
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

from src.gen.scen_gen import ScenGen, ScenGenConfig
from src.gen.scen_gen.ecosystem import (
    load_ecosystems, load_pending, save_ecosystems, usable_ecosystems,
    write_ecosystem_json,
)
from src.gen.scen_gen.ecosystem_gen import EcosystemContext, EcosystemGen


def spec(name, *members):
    return dict(name=name, description="A concrete workplace.", keywords=["workplace"],
                environments={env: f"Owns {env} operations" for env in members})


class FakeMaintenance(EcosystemGen):
    def __init__(self, root, names, threshold=2):
        self.config = ScenGenConfig(
            ecosystem_config_path=str(root / "ecosystems.json"),
            ecosystem_pending_path=str(root / "pending.json"),
            log_folder=str(root / "logs"), ecosystem_pending_threshold=threshold,
        )
        self.logger = SimpleNamespace(logger=logging.getLogger("test"))
        self.names = names
        self.matches = []
        self.batches = []
        self.additions = {}
        self.result = {"ecosystems": [], "remaining": {n: "Needs related systems" for n in names}}

    def _admit(self):
        return self.names, {}

    async def _operation(self, method, *args):
        return await method(EcosystemContext("test"), *args)

    async def match(self, context, env, registry):
        self.matches.append(env)
        return {"matches": self.additions.get(env, []), "reason": "Match or defer"}

    async def plan_batch(self, context, pending, registry, available):
        self.batches.append(set(pending))
        return self.result


class MaintenanceTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def targeted(self, names):
        gen = FakeMaintenance(self.root, names)
        gen.config.environment_config_path = self.root / "environments.json"
        gen.config.sketch_folder = self.root / "envs/sketches"
        write_ecosystem_json(gen.config.environment_config_path, {n: {} for n in names})
        return gen

    def test_targeted_match_adds_only_one_env_and_preserves_concurrent_members(self):
        g = self.targeted(["EnvA", "NewDesk", "OtherDesk"])
        save_ecosystems(g.config.ecosystem_config_path, {"Campus": spec("Campus", "EnvA")})

        async def match(_method, env, choices):
            self.assertEqual(env, "NewDesk")
            save_ecosystems(g.config.ecosystem_config_path, {"Campus": spec("Campus", "EnvA", "OtherDesk")})
            return {"matches": [spec("Campus", "EnvA", "NewDesk")], "reason": "Fits"}

        g._operation = match
        self.assertEqual(asyncio.run(g.match_new_environment("NewDesk")), ["Campus"])
        self.assertEqual(set(load_ecosystems(g.config.ecosystem_config_path)["Campus"]["environments"]),
                         {"EnvA", "NewDesk", "OtherDesk"})
        self.assertEqual(g.batches, [])

    def test_targeted_match_without_a_fit_queues_the_admitted_env(self):
        g = self.targeted(["EnvA", "NewDesk"])
        save_ecosystems(g.config.ecosystem_config_path, {"Campus": spec("Campus", "EnvA")})
        self.assertEqual(asyncio.run(g.match_new_environment("NewDesk")), [])
        self.assertIn("NewDesk", load_pending(g.config.ecosystem_pending_path)["pending"])
        self.assertEqual(set(load_ecosystems(g.config.ecosystem_config_path)), {"Campus"})
        self.assertEqual(g.batches, [])

    def test_targeted_match_reuses_existing_membership(self):
        g = self.targeted(["EnvA", "NewDesk"])
        save_ecosystems(g.config.ecosystem_config_path, {"Campus": spec("Campus", "EnvA", "NewDesk")})
        write_ecosystem_json(g.config.ecosystem_pending_path, {"pending": {"NewDesk": "Earlier match failed"},
                                                             "last_planned": [], "checked_ecosystems": {}})
        self.assertEqual(asyncio.run(g.match_new_environment("NewDesk")), ["Campus"])
        self.assertEqual(g.matches, [])
        self.assertNotIn("NewDesk", load_pending(g.config.ecosystem_pending_path)["pending"])

    def test_targeted_match_respects_the_member_cap(self):
        g = self.targeted(["EnvA", "NewDesk"])
        g.config.max_ecosystem_envs = 1
        save_ecosystems(g.config.ecosystem_config_path, {"Campus": spec("Campus", "EnvA")})
        self.assertEqual(asyncio.run(g.match_new_environment("NewDesk")), [])
        self.assertEqual(g.matches, [])
        self.assertIn("NewDesk", load_pending(g.config.ecosystem_pending_path)["pending"])

    def test_targeted_match_rechecks_capacity_after_concurrent_assignment(self):
        g = self.targeted(["EnvA", "NewDesk", "OtherDesk"])
        g.config.max_ecosystem_envs = 2
        save_ecosystems(g.config.ecosystem_config_path, {"Campus": spec("Campus", "EnvA")})

        async def match(_method, env, choices):
            save_ecosystems(g.config.ecosystem_config_path, {"Campus": spec("Campus", "EnvA", "OtherDesk")})
            return {"matches": [spec("Campus", "EnvA", "NewDesk")], "reason": "Fits"}

        g._operation = match
        self.assertEqual(asyncio.run(g.match_new_environment("NewDesk")), [])
        self.assertEqual(set(load_ecosystems(g.config.ecosystem_config_path)["Campus"]["environments"]),
                         {"EnvA", "OtherDesk"})
        self.assertIn("member cap", load_pending(g.config.ecosystem_pending_path)["pending"]["NewDesk"])

    def test_matching_updates_registry_and_survives_restart(self):
        g = FakeMaintenance(self.root, ["HR", "Payroll"])
        save_ecosystems(g.config.ecosystem_config_path, {"Work": spec("Work", "HR")})
        g.additions["Payroll"] = [spec("Work", "HR", "Payroll")]
        asyncio.run(g.gen())
        self.assertEqual(set(load_ecosystems(g.config.ecosystem_config_path)["Work"]["environments"]), {"HR", "Payroll"})
        resumed = FakeMaintenance(self.root, g.names)
        asyncio.run(resumed.gen())
        self.assertEqual(resumed.matches, [])
        self.assertEqual(resumed.batches, [])

    def test_threshold_batches_entire_queue_and_unchanged_queue_is_not_retried(self):
        g = FakeMaintenance(self.root, ["EnvA", "EnvB", "EnvC"])
        asyncio.run(g.gen())
        self.assertEqual(g.batches, [{"EnvA", "EnvB", "EnvC"}])
        asyncio.run(g.gen())
        self.assertEqual(len(g.batches), 1)
        self.assertEqual(len(load_pending(g.config.ecosystem_pending_path)["pending"]), 3)
        asyncio.run(g.gen(flush=True))
        self.assertEqual(len(g.batches), 2)

    def test_one_env_joins_multiple_worlds_and_restart_does_not_repeat(self):
        g = FakeMaintenance(self.root, ["EnvA", "EnvB", "Payroll"])
        save_ecosystems(g.config.ecosystem_config_path, {
            "Campus": spec("Campus", "EnvA"), "Media": spec("Media", "EnvB"),
        })
        g.additions["Payroll"] = [spec("Campus", "EnvA", "Payroll"), spec("Media", "EnvB", "Payroll")]
        result = asyncio.run(g.gen())
        registry = load_ecosystems(g.config.ecosystem_config_path)
        self.assertTrue(all("Payroll" in s["environments"] for s in registry.values()))
        self.assertEqual(result["pending"], {})  # Existing members refused elsewhere are not queued.
        self.assertEqual(g.matches.count("Payroll"), 1)
        resumed = FakeMaintenance(self.root, g.names)
        asyncio.run(resumed.gen())
        self.assertEqual(resumed.matches, [])

    def test_new_circle_reuses_an_already_covered_env(self):
        g = FakeMaintenance(self.root, ["HR", "EnvA"], threshold=1)
        save_ecosystems(g.config.ecosystem_config_path, {"Campus": spec("Campus", "HR")})
        g.result = {"ecosystems": [spec("Media", "EnvA")], "remaining": {}}
        g.additions["HR"] = [spec("Media", "EnvA", "HR")]
        asyncio.run(g.gen())
        registry = load_ecosystems(g.config.ecosystem_config_path)
        self.assertTrue(all("HR" in s["environments"] for s in registry.values()))
        self.assertEqual(g.matches, ["EnvA", "HR"])

    def test_restart_after_new_circle_commit_checks_old_members(self):
        g = FakeMaintenance(self.root, ["HR", "EnvA"])
        save_ecosystems(g.config.ecosystem_config_path, {"Campus": spec("Campus", "HR")})
        asyncio.run(g.gen())
        registry = load_ecosystems(g.config.ecosystem_config_path)
        registry["Media"] = spec("Media", "EnvA")
        save_ecosystems(g.config.ecosystem_config_path, registry)
        resumed = FakeMaintenance(self.root, g.names)
        resumed.additions["HR"] = [spec("Media", "EnvA", "HR")]
        asyncio.run(resumed.gen())
        self.assertEqual(resumed.matches, ["HR"])
        self.assertEqual(load_pending(g.config.ecosystem_pending_path)["pending"], {})

    def test_multi_match_validation_rejects_duplicate_unknown_and_overfull(self):
        g = FakeMaintenance(self.root, ["EnvA", "Payroll"])
        g.match_agent = SimpleNamespace(name="Match")
        registry = {"Campus": spec("Campus", "EnvA"), "Media": spec("Media", "EnvA")}
        valid = [spec("Campus", "EnvA", "Payroll"), spec("Media", "EnvA", "Payroll")]
        g._run_stage = AsyncMock(return_value={"match": {"matches": valid, "reason": "Fits both"}})
        result = asyncio.run(EcosystemGen.match.__wrapped__(g, EcosystemContext("test"), "Payroll", registry))
        self.assertEqual(len(result["matches"]), 2)
        for matches, message in [([valid[0], valid[0]], "only once"),
                                 ([spec("Unknown", "Payroll")], "supplied ecosystem")]:
            g._run_stage.return_value = {"match": {"matches": matches, "reason": "Invalid"}}
            with self.assertRaisesRegex(AssertionError, message):
                asyncio.run(EcosystemGen.match.__wrapped__(g, EcosystemContext("test"), "Payroll", registry))
        g.config.max_ecosystem_envs = 1
        g._run_stage.return_value = {"match": {"matches": valid, "reason": "Full"}}
        with self.assertRaisesRegex(AssertionError, "full"):
            asyncio.run(EcosystemGen.match.__wrapped__(g, EcosystemContext("test"), "Payroll", registry))

    def test_below_threshold_waits_and_flush_can_create(self):
        g = FakeMaintenance(self.root, ["EnvA"])
        asyncio.run(g.gen())
        self.assertEqual(g.batches, [])
        g.result = {"ecosystems": [spec("Community", "EnvA")], "remaining": {}}
        asyncio.run(g.gen(flush=True))
        self.assertEqual(load_pending(g.config.ecosystem_pending_path)["pending"], {})

    def test_new_input_reactivates_pending_batch(self):
        g = FakeMaintenance(self.root, ["EnvA", "EnvB"])
        asyncio.run(g.gen())
        g.names.append("EnvC")
        g.result["remaining"]["EnvC"] = "Needs related systems"
        asyncio.run(g.gen())
        self.assertEqual(len(g.batches), 2)

    def test_partial_batch_rechecks_remaining_against_new_world(self):
        g = FakeMaintenance(self.root, ["EnvA", "EnvB", "EnvC"])
        g.result = {"ecosystems": [spec("Community", "EnvA", "EnvB")],
                    "remaining": {"EnvC": "Possibly a partner"}}
        g.additions["EnvC"] = [spec("Community", "EnvA", "EnvB", "EnvC")]
        asyncio.run(g.gen())
        self.assertEqual(g.matches, ["EnvC"])
        self.assertEqual(load_pending(g.config.ecosystem_pending_path)["pending"], {})
        self.assertEqual(g.result["remaining"], {"EnvC": "Possibly a partner"})

    def test_committed_registry_reconciles_stale_queue(self):
        g = FakeMaintenance(self.root, ["EnvA"])
        save_ecosystems(g.config.ecosystem_config_path, {"Community": spec("Community", "EnvA")})
        write_ecosystem_json(g.config.ecosystem_pending_path, {"pending": {"EnvA": "old"}, "last_planned": []})
        asyncio.run(g.gen())
        self.assertEqual(load_pending(g.config.ecosystem_pending_path)["pending"], {})
        self.assertEqual(g.batches, [])

    def test_model_cannot_drop_pending_items_or_remove_old_members(self):
        g = FakeMaintenance(self.root, ["EnvA", "EnvB"])
        g.match_agent = SimpleNamespace(name="Match")
        g.batch_agent = SimpleNamespace(name="Batch")
        g._run_stage = AsyncMock(return_value={"ecosystem_batch": {
            "ecosystems": [spec("New", "EnvA")], "remaining": {},
        }})
        with self.assertRaisesRegex(AssertionError, "Account for every"):
            asyncio.run(EcosystemGen.plan_batch.__wrapped__(g, EcosystemContext("test"),
                {"EnvA": "waiting", "EnvB": "waiting"}, {}, g.names))
        g._run_stage = AsyncMock(return_value={"match": {
            "matches": [spec("Old", "EnvB")], "reason": "bad replacement",
        }})
        with self.assertRaisesRegex(AssertionError, "Keep old members"):
            asyncio.run(EcosystemGen.match.__wrapped__(g, EcosystemContext("test"),
                "EnvB", {"Old": spec("Old", "EnvA")}))

    def test_large_ecosystem_is_usable_but_lifecycle_is_still_limited(self):
        members = [f"Env{i}" for i in range(10)]
        registry = {"Large": spec("Large", *members)}
        self.assertIn("Large", usable_ecosystems(registry, members, 16))
        gen = ScenGen.__new__(ScenGen)
        gen.config = ScenGenConfig(log_folder=str(self.root), max_lifecycle_envs=8)
        with self.assertRaisesRegex(AssertionError, "10 distinct"):
            gen._validate_ladder([SimpleNamespace(id="one", envs=members)])

    def test_selection_uses_attempt_counts_and_respects_explicit_name(self):
        gen = ScenGen.__new__(ScenGen)
        gen.config = ScenGenConfig(log_folder=str(self.root))
        gen._rng = random.Random(30)
        gen._admitted_envs = ["EnvA", "EnvB"]
        gen.batch_folder = self.root / "task" / "new"
        write_ecosystem_json(self.root / "task" / "old" / "run.json", {
            "chains": [{"target_env": "EnvA"}, {"target_env": "EnvA"}],
        })
        registry = {"One": spec("One", "EnvA"), "Two": spec("Two", "EnvB")}
        asyncio.run(gen._prepare_ecosystem(None, registry))
        self.assertEqual(gen.ecosystem["name"], "Two")
        gen.config.ecosystem_name = "One"
        asyncio.run(gen._prepare_ecosystem(None, registry))
        self.assertEqual(gen.ecosystem["name"], "One")


if __name__ == "__main__":
    unittest.main()
