"""Incremental ecosystem maintenance, independent of persona/Seed/task generation."""

import asyncio
import json
from dataclasses import dataclass
from pathlib import Path
from uuid import uuid4

from agents import Agent

from src.gen import Gen
from src.gen.evidence import last_payload
from src.gen.scen_gen.ecosystem import (
    covered_environments, load_ecosystems, load_pending, save_ecosystems,
    usable_ecosystems, validate_ecosystem, write_ecosystem_json,
)
from src.gen.scen_gen.prompts import ECOSYSTEM_BATCH_PROMPT, ECOSYSTEM_MATCH_PROMPT
from src.tools.tool_manager import ToolManager
from src.tools.world_author import validate_authoring_compatibility
from src.utils.agent_tools import read_sketch
from src.utils.decorator import ModelOutputValidationError, retry
from src.utils.sketch import load_sketches_from_config


@dataclass
class EcosystemContext:
    id: str


class EcosystemGen(Gen):
    def load_models(self):
        self.model = self._load_model(self.config.model_alias("ecosystem"), replay_reasoning=False)

    def load_agents(self):
        settings = self.agent_model_settings("ecosystem")
        self.match_agent = Agent(
            name="EcosystemMatchAgent", model=self.model, model_settings=settings,
            instructions=ECOSYSTEM_MATCH_PROMPT, tools=[read_sketch],
        )
        self.batch_agent = Agent(
            name="EcosystemBatchAgent", model=self.model, model_settings=settings,
            instructions=ECOSYSTEM_BATCH_PROMPT, tools=[read_sketch],
        )

    def _catalog(self, envs):
        return load_sketches_from_config(
            self.config.environment_config_path, self.config.sketch_folder, env_names=envs,
        )

    @retry("match_agent", fresh_session=True)
    async def match(self, context, env, registry):
        output = await self._run_stage(
            self.match_agent, id=context.id, sub_id=self.match_agent.name, tags=("match",),
            context=context,
            build_prompt=lambda: (
                f"Incoming environment:\n{self._catalog([env])}\n\n"
                f"Maximum members: {self.config.max_ecosystem_envs}\n"
                f"Existing ecosystems:\n{json.dumps(registry, ensure_ascii=False)}"
            ),
        )
        decision = last_payload(output["match"])
        assert isinstance(decision, dict), "match must be an object"
        assert isinstance(decision.get("reason"), str) and decision["reason"].strip(), "reason required"
        assert isinstance(decision.get("matches"), list), "matches must be a list (empty if none fit)"
        specs, names = [], set()
        for raw in decision["matches"]:
            try:
                spec = validate_ecosystem(raw)
            except ValueError as exc:
                raise ModelOutputValidationError(str(exc)) from exc
            assert spec["name"] in registry, "Matching may only update a supplied ecosystem"
            assert spec["name"] not in names, "Return each matched ecosystem only once"
            old = registry[spec["name"]]["environments"]
            assert set(spec["environments"]) == set(old) | {env}, "Keep old members; add only the incoming env"
            assert all(spec["environments"][n] == role for n, role in old.items()), "Keep old member responsibilities"
            assert len(spec["environments"]) <= self.config.max_ecosystem_envs, "Ecosystem is full"
            names.add(spec["name"])
            specs.append(spec)
        return {"matches": specs, "reason": decision["reason"]}

    @retry("batch_agent", fresh_session=True)
    async def plan_batch(self, context, pending, registry, available):
        output = await self._run_stage(
            self.batch_agent, id=context.id, sub_id=self.batch_agent.name,
            context=context,
            tags=("ecosystem_batch",), build_prompt=lambda: (
                f"Pending names and reasons:\n{json.dumps(pending, ensure_ascii=False)}\n\n"
                f"Existing ecosystems:\n{json.dumps(registry, ensure_ascii=False)}\n\n"
                f"Maximum members per ecosystem: {self.config.max_ecosystem_envs}\n\n"
                f"Available capabilities (including reusable supporting systems):\n{self._catalog(available)}"
            ),
        )
        result = last_payload(output["ecosystem_batch"])
        assert isinstance(result, dict), "ecosystem_batch must be an object"
        assert isinstance(result.get("ecosystems"), list), "ecosystems must be a list"
        remaining = result.get("remaining")
        assert isinstance(remaining, dict), "remaining must map pending names to reasons"
        assert all(isinstance(v, str) and v.strip() for v in remaining.values()), "remaining reasons required"
        specs, names, covered = [], set(registry), set()
        for raw in result["ecosystems"]:
            try:
                spec = validate_ecosystem(raw)
            except ValueError as exc:
                raise ModelOutputValidationError(str(exc)) from exc
            members = set(spec["environments"])
            assert spec["name"] not in names, "New ecosystem names must be unique"
            assert members <= set(available), "Only available environments may be used"
            assert len(members) <= self.config.max_ecosystem_envs, "Ecosystem exceeds member cap"
            assert members & set(pending), "Each new ecosystem must cover pending environments"
            names.add(spec["name"])
            covered.update(members & set(pending))
            specs.append(spec)
        assert not covered & set(remaining), "Covered environments cannot remain pending"
        assert covered | set(remaining) == set(pending), "Account for every pending env, without unknown names"
        return {"ecosystems": specs, "remaining": remaining}

    async def _operation(self, method, *args):
        context = EcosystemContext(id=uuid4().hex)
        try:
            return await method(context, *args)
        finally:
            try:
                await self.dump_log(context.id, method.__name__)
            finally:
                self.context_manager.close_session(context.id)

    async def match_new_environment(self, env: str) -> list[str]:
        """Match one admitted system to existing settings; do not generate new ecosystems."""
        from src.gen.env_gen.library import library_lock

        admitted = json.loads(Path(self.config.environment_config_path).read_text())
        if env not in admitted:
            raise ValueError(f"Cannot match unregistered environment {env}")
        registry = load_ecosystems(self.config.ecosystem_config_path)
        existing = [name for name, spec in registry.items() if env in spec["environments"]]
        choices = {name: spec for name, spec in usable_ecosystems(
            registry, list(admitted), self.config.max_ecosystem_envs).items()
            if len(spec["environments"]) < self.config.max_ecosystem_envs}
        try:
            decision = {"matches": [], "reason": "Already assigned to an existing ecosystem."} if existing else (
                await self._operation(self.match, env, choices) if choices else {
                "matches": [], "reason": "No existing compatible ecosystem has capacity."}
            )
        except Exception as exc:
            decision = {"matches": [], "reason": f"Ecosystem matching failed: {type(exc).__name__}: {exc}"}
            self.logger.logger.warning("Could not match %s: %s", env, decision["reason"])

        def persist():
            # Merge only this new membership under the library lock; concurrent requests keep their additions.
            with library_lock(self.config.sketch_folder.parent / "tools"):
                latest = load_ecosystems(self.config.ecosystem_config_path)
                for spec in decision["matches"]:
                    current = latest.get(spec["name"])
                    if (current and current["description"] == choices[spec["name"]]["description"]
                            and len(current["environments"]) < self.config.max_ecosystem_envs):
                        current["environments"].setdefault(env, spec["environments"][env])
                save_ecosystems(self.config.ecosystem_config_path, latest)
                matched = [name for name, spec in latest.items() if env in spec["environments"]]
                state = load_pending(self.config.ecosystem_pending_path)
                if matched:
                    state["pending"].pop(env, None)
                else:
                    state["pending"][env] = (
                        "Proposed ecosystem changed or reached its member cap before assignment."
                        if decision["matches"] else decision["reason"])
                write_ecosystem_json(self.config.ecosystem_pending_path, state)
                return matched

        return await asyncio.to_thread(persist)

    def _admit(self):
        names = json.loads(Path(self.config.environment_config_path).read_text())
        manager = ToolManager(str(self.config.environment_config_path))
        admitted, errors = [], {}
        for name in names:
            try:
                if name not in manager.servers:
                    raise ValueError("Registered environment could not be loaded")
                validate_authoring_compatibility(manager, name)
                sketch = json.loads((Path(self.config.sketch_folder) / f"{name}.json").read_text())
                if not isinstance(sketch, dict) or not sketch.get("description"):
                    raise ValueError("A readable capability sketch is required")
            except Exception as exc:
                errors[name] = str(exc)
            else:
                admitted.append(name)
        return admitted, errors

    async def gen(self, *, flush=False):
        registry = load_ecosystems(self.config.ecosystem_config_path)
        state = load_pending(self.config.ecosystem_pending_path)
        admitted, errors = self._admit()
        usable = usable_ecosystems(registry, admitted, self.config.max_ecosystem_envs)
        covered = covered_environments(usable)
        state["pending"] = {n: reason for n, reason in state["pending"].items()
                            if n in admitted and n not in covered}
        state["checked_ecosystems"] = {
            env: sorted(set(names) & set(registry))
            for env, names in state["checked_ecosystems"].items() if env in admitted
        }
        report = {
            "id": uuid4().hex, "admitted": admitted, "admission_errors": errors,
            "registry_before": registry.copy(), "actions": [], "error": None,
        }
        report_path = Path(self.config.log_folder) / f"maintenance_{report['id']}.json"

        def persist():
            # The registry is committed before queue entries are removed. On restart,
            # coverage reconciliation above removes already-committed queue items.
            write_ecosystem_json(self.config.ecosystem_pending_path, state)
            report.update(registry_after=registry.copy(), pending=dict(state["pending"]))
            write_ecosystem_json(report_path, report)

        async def assign(env, choices):
            self.logger.logger.info("🔎 Match environment %s against %d ecosystem(s)", env, len(choices))
            decision = await self._operation(self.match, env, choices) if choices else {
                "matches": [], "reason": "No existing compatible ecosystem has capacity.",
            }
            matches = decision["matches"]
            if matches:
                registry.update({spec["name"]: spec for spec in matches})
                save_ecosystems(self.config.ecosystem_config_path, registry)
                self.logger.logger.info("✅ Added %s to %s", env, ", ".join(s["name"] for s in matches))
            if env in covered_environments(usable_ecosystems(registry, admitted, self.config.max_ecosystem_envs)):
                state["pending"].pop(env, None)
            else:
                state["pending"][env] = decision["reason"]
                self.logger.logger.info("📥 Queued %s", env)
            state["checked_ecosystems"][env] = sorted(
                set(state["checked_ecosystems"].get(env, [])) | set(choices)
            )
            report["actions"].append({"env": env, "ecosystems": [s["name"] for s in matches],
                                      "considered": list(choices), "reason": decision["reason"]})
            persist()

        async def match_unchecked():
            for env in admitted:
                usable = usable_ecosystems(registry, admitted, self.config.max_ecosystem_envs)
                checked = state["checked_ecosystems"].get(env, [])
                choices = {n: s for n, s in usable.items()
                           if n not in checked and env not in s["environments"]
                           and len(s["environments"]) < self.config.max_ecosystem_envs}
                if choices or (env not in covered_environments(usable) and env not in state["pending"]):
                    await assign(env, choices)

        persist()
        try:
            await match_unchecked()
            pending_names = sorted(state["pending"])
            should_plan = bool(pending_names) and (
                flush or (len(pending_names) >= self.config.ecosystem_pending_threshold
                          and pending_names != state["last_planned"])
            )
            if should_plan:
                self.logger.logger.info("🗺️ Plan ecosystems for %d pending environments", len(pending_names))
                result = await self._operation(self.plan_batch, dict(state["pending"]), registry, admitted)
                for spec in result["ecosystems"]:
                    registry[spec["name"]] = spec
                save_ecosystems(self.config.ecosystem_config_path, registry)
                state["pending"] = dict(result["remaining"])
                state["last_planned"] = sorted(state["pending"])
                report["batch_result"] = result
                persist()
                # New circles consider ALL available envs, even those covered elsewhere.
                # Persisted pair decisions also make this pass resumable after interruption.
                await match_unchecked()
                state["last_planned"] = sorted(state["pending"])
            else:
                report["batch_skipped"] = "empty, below threshold, or unchanged since last planning"
            usable = usable_ecosystems(registry, admitted, self.config.max_ecosystem_envs)
            report["covered"] = sorted(covered_environments(usable) & set(admitted))
            self.logger.logger.info(
                "📊 Maintenance complete: %d/%d available envs covered; %d ecosystems; %d pending; %d excluded",
                len(report["covered"]), len(admitted), len(registry), len(state["pending"]), len(errors),
            )
        except BaseException as exc:
            report["error"] = f"{type(exc).__name__}: {exc}"
            raise
        finally:
            persist()
        return report
