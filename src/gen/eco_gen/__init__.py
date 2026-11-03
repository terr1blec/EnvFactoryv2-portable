"""EcoGen owns ecosystem design, environment construction, binding, and selection."""

import asyncio
import json
from copy import deepcopy
from dataclasses import dataclass, replace
from uuid import uuid4

from agents import Agent

from src.gen import Gen
from src.gen.eco_gen.config import EcoGenConfig
from src.gen.eco_gen.prompts import (
    ECOSYSTEM_BIND_PROMPT, ECOSYSTEM_DESIGN_PROMPT, ECOSYSTEM_MATCH_PROMPT,
)
from src.gen.eco_gen.registry import (
    covered_environments, ecosystem_lock, least_scheduled, load_ecosystems, render_ecosystem,
    save_ecosystems, usable_ecosystems, validate_ecosystem, write_ecosystem_json,
)
from src.gen.env_gen import EnvGen, EnvGenConfig
from src.gen.env_gen.library import recover_pending_publication, settle_commit
from src.gen.evidence import last_payload
from src.tools.tool_manager import ToolManager
from src.tools.world_author import validate_authoring_compatibility
from src.utils.agent_tools import read_sketch
from src.utils.decorator import ModelOutputValidationError, retry
from src.utils.sketch import load_sketches_from_config


@dataclass
class EcoGenContext:
    id: str
    config: EcoGenConfig | None = None


class EcoGen(Gen):
    def load_models(self):
        self.model = self._load_model(self.config.model_alias("ecosystem"), replay_reasoning=False)

    def load_agents(self):
        settings = self.agent_model_settings("ecosystem")
        self.match_agent = Agent(
            name="EcosystemMatchAgent", model=self.model, model_settings=settings,
            instructions=ECOSYSTEM_MATCH_PROMPT, tools=[read_sketch],
        )
        self.design_agent = Agent(
            name="EcosystemDesignAgent", model=self.model, model_settings=settings,
            instructions=ECOSYSTEM_DESIGN_PROMPT, tools=[read_sketch],
        )
        self.bind_agent = Agent(
            name="EcosystemBindAgent", model=self.model, model_settings=settings,
            instructions=ECOSYSTEM_BIND_PROMPT, tools=[read_sketch],
        )

    def _catalog(self, envs):
        return load_sketches_from_config(
            self.config.environment_config_path, self.config.sketch_folder, env_names=envs,
        ) if envs else "No available environments."

    def _guidance(self):
        return f"Ecosystem guidance:\n{self.config.ecosystem_guidance or 'Choose a coherent setting.'}\n\n"

    def _spec(self, raw):
        try:
            spec = validate_ecosystem(raw)
        except ValueError as exc:
            raise ModelOutputValidationError(str(exc)) from exc
        assert len(spec["environments"]) <= self.config.max_ecosystem_envs, "Ecosystem exceeds member cap"
        return spec

    @retry("match_agent", fresh_session=True)
    async def match(self, context, env, registry):
        output = await self._run_stage(
            self.match_agent, id=context.id, sub_id=self.match_agent.name, tags=("match",),
            context=context, build_prompt=lambda: (
                self._guidance() + f"Incoming environment:\n{self._catalog([env])}\n\n"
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
            spec = self._spec(raw)
            assert spec["name"] in registry, "Matching may only update a supplied ecosystem"
            assert spec["name"] not in names, "Return each matched ecosystem only once"
            old = registry[spec["name"]]["environments"]
            assert set(spec["environments"]) == set(old) | {env}, "Keep old members; add only the incoming env"
            assert all(spec["environments"][n] == role for n, role in old.items()), "Keep old member responsibilities"
            names.add(spec["name"])
            specs.append(spec)
        return {"matches": specs, "reason": decision["reason"]}

    @retry("design_agent", fresh_session=True)
    async def design(self, context, registry, available, name=None, *, existing=None):
        output = await self._run_stage(
            self.design_agent, id=context.id, sub_id=self.design_agent.name, tags=("ecosystem",),
            context=context, build_prompt=lambda: (
                self._guidance()
                + ("Operation: OPTIONAL EXTENSION (no additions required).\n"
                   f"Saved ecosystem to preserve and optionally extend:\n{json.dumps(existing, ensure_ascii=False)}\n\n"
                   if existing is not None else "Operation: NEW DESIGN.\n")
                + f"Requested name: {name or 'Choose a new name'}\n"
                f"Maximum members: {self.config.max_ecosystem_envs}\n"
                f"Existing ecosystems:\n{json.dumps(registry, ensure_ascii=False)}\n\n"
                f"Available capabilities:\n{self._catalog(available)}"
            ),
        )
        spec = self._spec(last_payload(output["ecosystem"]))
        if existing is None:
            assert spec["name"] not in registry, "New ecosystem names must be unique"
        else:
            assert spec["name"] == existing["name"], "Keep the saved ecosystem name"
            assert all(spec["environments"].get(member) == role for member, role in existing["environments"].items()), (
                "Keep every existing member and responsibility unchanged"
            )
            if set(spec["environments"]) == set(existing["environments"]):
                return deepcopy(existing)
        assert not name or spec["name"] == name, "Keep the requested ecosystem name"
        known = {env.casefold(): env for env in available}
        for env in spec["environments"]:
            assert env.casefold() not in known or env == known[env.casefold()], "Reuse existing environment names exactly"
        return spec

    @retry("bind_agent", fresh_session=True)
    async def plan_bindings(self, context, unbound, registry, available):
        output = await self._run_stage(
            self.bind_agent, id=context.id, sub_id=self.bind_agent.name,
            context=context, tags=("ecosystem_batch",), build_prompt=lambda: (
                self._guidance() + f"Unbound names and match reasons:\n{json.dumps(unbound, ensure_ascii=False)}\n\n"
                f"Existing ecosystems:\n{json.dumps(registry, ensure_ascii=False)}\n\n"
                f"Maximum members: {self.config.max_ecosystem_envs}\n"
                f"Available capabilities:\n{self._catalog(available)}"
            ),
        )
        result = last_payload(output["ecosystem_batch"])
        assert isinstance(result, dict) and isinstance(result.get("ecosystems"), list), "ecosystems must be a list"
        specs, names, covered = [], set(registry), set()
        for raw in result["ecosystems"]:
            spec = self._spec(raw)
            members = set(spec["environments"])
            assert spec["name"] not in names, "New ecosystem names must be unique"
            assert members <= set(available), "Only available environments may be used"
            assert members & set(unbound), "Each new ecosystem must cover unbound environments"
            names.add(spec["name"])
            covered.update(members & set(unbound))
            specs.append(spec)
        assert covered == set(unbound), "Account for every unbound environment"
        return specs

    async def _operation(self, method, *args, **kwargs):
        context = EcoGenContext(uuid4().hex, self.config)
        try:
            return await method(context, *args, **kwargs)
        finally:
            try:
                await self.dump_log(context.id, method.__name__)
            finally:
                self.context_manager.close_session(context.id)

    def _check_member(self, manager, name):
        if name not in manager.servers:
            raise ValueError("Registered environment could not be loaded")
        validate_authoring_compatibility(manager, name)
        sketch = json.loads((self.config.sketch_folder / f"{name}.json").read_text())
        if not isinstance(sketch, dict) or not isinstance(sketch.get("description"), str) or not sketch["description"].strip():
            raise ValueError("A readable capability sketch is required")

    def _admit(self):
        path = self.config.environment_config_path
        recover_pending_publication(path, self._env_config().tool_folder)
        names = json.loads(path.read_text()) if path.exists() else {}
        if not isinstance(names, dict):
            raise ValueError("Environment registry must be a JSON object")
        manager = ToolManager(str(path)) if names else None
        admitted, errors = [], {}
        try:
            for name in names:
                try:
                    self._check_member(manager, name)
                except Exception as exc:
                    errors[name] = str(exc)
                else:
                    admitted.append(name)
        finally:
            if manager:
                manager.shutdown()
        return admitted, errors

    async def _save_new(self, specs):
        def persist():
            with ecosystem_lock(self.config.ecosystem_config_path):
                latest = load_ecosystems(self.config.ecosystem_config_path)
                path = self.config.environment_config_path
                admitted = json.loads(path.read_text()) if path.exists() else {}
                reserved = {member.casefold() for other in latest.values()
                            for member in other["environments"] if member not in admitted}
                for spec in specs:
                    if spec["name"] in latest:
                        raise ValueError(f"Ecosystem {spec['name']!r} was created concurrently; retry with another name")
                    new_members = {member.casefold() for member in spec["environments"] if member not in admitted}
                    if collision := reserved & new_members:
                        raise ValueError(f"Member names reserved by another ecosystem: {sorted(collision)}")
                    reserved.update(new_members)
                    latest[spec["name"]] = spec
                save_ecosystems(self.config.ecosystem_config_path, latest)
        await settle_commit(persist)

    async def _save_extension(self, existing, spec):
        def persist():
            with ecosystem_lock(self.config.ecosystem_config_path):
                latest = load_ecosystems(self.config.ecosystem_config_path)
                if latest.get(existing["name"]) != existing:
                    raise RuntimeError("Ecosystem changed during extension design; rerun against the current brief.")
                if spec != existing:
                    path = self.config.environment_config_path
                    admitted = json.loads(path.read_text()) if path.exists() else {}
                    reserved = {member.casefold() for name, other in latest.items() if name != existing["name"]
                                for member in other["environments"] if member not in admitted}
                    new_members = {member.casefold() for member in spec["environments"]
                                   if member not in existing["environments"] and member not in admitted}
                    if collision := reserved & new_members:
                        raise ValueError(f"Member names reserved by another ecosystem: {sorted(collision)}")
                    latest[existing["name"]] = spec
                    save_ecosystems(self.config.ecosystem_config_path, latest)
        await settle_commit(persist)

    async def _match_environment(self, env, admitted):
        registry = load_ecosystems(self.config.ecosystem_config_path)
        usable = usable_ecosystems(registry, admitted, self.config.max_ecosystem_envs)
        existing = [name for name, spec in usable.items() if env in spec["environments"]]
        if existing:
            return existing, "Already bound."
        choices = {name: spec for name, spec in usable.items()
                   if len(spec["environments"]) < self.config.max_ecosystem_envs}
        decision = await self._operation(self.match, env, choices) if choices else {
            "matches": [], "reason": "No compatible ecosystem has capacity.",
        }
        if not decision["matches"]:
            return [], decision["reason"]

        def persist():
            # Model work runs outside the lock. Merge only the new membership,
            # preserving additions committed by another process in the meantime.
            with ecosystem_lock(self.config.ecosystem_config_path):
                latest = load_ecosystems(self.config.ecosystem_config_path)
                for spec in decision["matches"]:
                    current = latest.get(spec["name"])
                    old = choices[spec["name"]]
                    if (current
                            and all(current["environments"].get(n) == role for n, role in old["environments"].items())
                            and len(current["environments"]) < self.config.max_ecosystem_envs):
                        if current == old:
                            latest[spec["name"]] = spec
                        else:
                            current["environments"].setdefault(env, spec["environments"][env])
                save_ecosystems(self.config.ecosystem_config_path, latest)
                return [name for name, spec in usable_ecosystems(
                    latest, admitted, self.config.max_ecosystem_envs).items() if env in spec["environments"]]
        matched = await settle_commit(persist)
        return matched, decision["reason"] if matched else "Proposed ecosystem changed or reached its member cap."

    async def bind(self, env_names=None):
        """Bind currently unbound admitted environments; create settings for every unmatched member."""
        admitted, errors = self._admit()
        if env_names is not None and (unknown := set(env_names) - set(admitted)):
            raise ValueError(f"Cannot bind unavailable environment(s): {sorted(unknown)}; errors: {errors}")
        selected = admitted if env_names is None else list(dict.fromkeys(env_names))
        report = {"id": uuid4().hex, "admission_errors": errors, "actions": [], "error": None}
        path = self.config.log_folder / f"bindings_{report['id']}.json"
        try:
            unbound = {}
            for env in selected:
                matched, reason = await self._match_environment(env, admitted)
                report["actions"].append({"env": env, "ecosystems": matched, "reason": reason})
                if not matched:
                    unbound[env] = reason
                write_ecosystem_json(path, report)
            if unbound:
                registry = load_ecosystems(self.config.ecosystem_config_path)
                specs = await self._operation(self.plan_bindings, unbound, registry, admitted)
                await self._save_new(specs)
                report["created"] = [spec["name"] for spec in specs]
            registry = usable_ecosystems(
                load_ecosystems(self.config.ecosystem_config_path), admitted, self.config.max_ecosystem_envs)
            report["bindings"] = {env: [n for n, s in registry.items() if env in s["environments"]] for env in selected}
            report["unbound"] = sorted(set(selected) - covered_environments(registry))
            if report["unbound"]:
                raise RuntimeError(f"Environment(s) still unbound: {report['unbound']}")
        except BaseException as exc:
            report["error"] = f"{type(exc).__name__}: {exc}"
            raise
        finally:
            write_ecosystem_json(path, report)
        return report

    def _env_config(self):
        overrides = dict(
            environment_config_path=self.config.environment_config_path,
            ecosystem_config_path=self.config.ecosystem_config_path,
            sketch_folder=self.config.sketch_folder,
            evolve=False,
        )
        if self.config.environment_guidance is not None:
            overrides["environment_guidance"] = self.config.environment_guidance
        return Gen.load_config(EnvGenConfig, self.config.env_gen_config_path, **overrides)

    async def build_environments(self, spec):
        """Build missing members with fresh EnvGen attempts; preserve the full ecosystem brief."""
        spec = self._spec(spec)
        base = self._env_config()
        recover_pending_publication(base.environment_config_path, base.tool_folder)
        registry = json.loads(base.environment_config_path.read_text()) if base.environment_config_path.exists() else {}
        if not isinstance(registry, dict):
            raise ValueError("Environment registry must be a JSON object")
        missing = [name for name in spec["environments"] if name not in registry]
        existing = set(spec["environments"]) - set(missing)
        manager = ToolManager(str(base.environment_config_path)) if existing else None
        try:
            for name in existing:
                try:
                    self._check_member(manager, name)
                except Exception as exc:
                    raise RuntimeError(f"Registered ecosystem system {name!r} is incompatible: {exc}") from exc
        finally:
            if manager:
                manager.shutdown()
        semaphore = asyncio.Semaphore(self.config.concurrency)
        rows = {name: {"name": name, "admitted": False, "attempts": []} for name in missing}
        report = {"ecosystem": spec["name"], "existing": sorted(existing),
                  "environments": list(rows.values()), "error": None}
        report_path = self.config.log_folder / f"build_{spec['name']}_{uuid4().hex}.json"

        async def build(name):
            async with semaphore:
                guidance = "\n\n".join(filter(None, (
                    base.environment_guidance,
                    self._guidance(), render_ecosystem(spec),
                    f"Build ONLY the environment named {name}. Its exact responsibility is: "
                    f"{spec['environments'][name]}. Do not implement or rename any other system.",
                )))
                row = rows[name]
                attempts = row["attempts"]
                for attempt in range(self.config.max_env_retries + 1):
                    try:
                        generator = EnvGen(replace(base, expected_name=name, environment_guidance=guidance))
                        # All member builds and retries share the parent request cap.
                        generator._request_gate = self._request_gate
                        result = await generator.gen()
                        if result != name:
                            raise RuntimeError(f"Requested {name}, EnvGen returned {result!r}")
                    except asyncio.CancelledError:
                        attempts.append({"attempt": attempt + 1, "error": "CancelledError"})
                        raise
                    except Exception as exc:
                        attempts.append({"attempt": attempt + 1, "error": f"{type(exc).__name__}: {exc}"})
                        self.logger.logger.warning("Environment %s attempt %d failed: %s", name, attempt + 1, exc)
                        # Publication may have succeeded before a log/cleanup error.
                        # Reuse that admitted member instead of generating it again.
                        recover_pending_publication(base.environment_config_path, base.tool_folder)
                        latest = json.loads(base.environment_config_path.read_text()) if base.environment_config_path.exists() else {}
                        if name in latest:
                            check = ToolManager(str(base.environment_config_path))
                            try:
                                self._check_member(check, name)
                            finally:
                                check.shutdown()
                            row.update(admitted=True, recovered_publication=True)
                            return row
                    else:
                        attempts.append({"attempt": attempt + 1, "error": None})
                        row["admitted"] = True
                        return row
                    finally:
                        write_ecosystem_json(report_path, report)
                return row

        tasks = [asyncio.create_task(build(name)) for name in missing]
        try:
            await asyncio.gather(*tasks)
            failures = [name for name, row in rows.items() if not row["admitted"]]
            if failures:
                raise RuntimeError(f"Ecosystem system(s) failed or returned an unexpected name after retries: {failures}")
        except BaseException as exc:
            report["error"] = f"{type(exc).__name__}: {exc}"
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
            raise
        finally:
            write_ecosystem_json(report_path, report)
        return report

    async def gen(self, *, name=None):
        """Design/build a new ecosystem, or resume and optionally extend a saved one."""
        registry = load_ecosystems(self.config.ecosystem_config_path)
        existing = registry.get(name)
        if existing is not None and not self.config.enable_envs_extension:
            spec = existing
        else:
            admitted, errors = self._admit()
            if errors:
                raise ValueError(f"Repair registered environments before ecosystem design: {errors}")
            spec = await self._operation(self.design, registry, admitted, name, existing=existing)
            # Save the brief first so a failed build can resume by exact ecosystem name.
            if existing is not None:
                await self._save_extension(existing, spec)
            else:
                await self._save_new([spec])
        self.logger.logger.info("Ecosystem %s: build missing members; resume with --ecosystem %s",
                                spec["name"], spec["name"])
        await self.build_environments(spec)
        return spec

    @staticmethod
    def select(registry, admitted, *, max_envs, name, counts, rng):
        """ScenGen uses this model-free selection; generation remains an explicit development step."""
        choices = usable_ecosystems(registry, admitted, max_envs)
        if name is not None:
            if name not in choices:
                raise ValueError(
                    f"Ecosystem {name!r} is absent, exceeds max_ecosystem_envs, or has unavailable members. "
                    "Run scripts/gen/run_ecogen.py --ecosystem NAME or repair its members."
                )
            spec = choices[name]
            target = least_scheduled(list(spec["environments"]), counts, rng)
        else:
            if not choices:
                raise ValueError("No usable ecosystem. Run scripts/gen/bind_eco_env.py or run_ecogen.py first.")
            target = least_scheduled(sorted(covered_environments(choices)), counts, rng)
            spec = rng.choice([s for s in choices.values() if target in s["environments"]])
        return deepcopy(spec), target
