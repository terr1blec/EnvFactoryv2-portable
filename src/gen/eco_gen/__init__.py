"""EcoGen owns ecosystem design, environment construction, binding, grading, and selection."""

import asyncio
import hashlib
import json
import logging
import random
import re
from copy import deepcopy
from dataclasses import dataclass, replace
from datetime import datetime
from pathlib import Path
from uuid import uuid4

from agents import Agent

from src.gen import Gen
from src.gen.artifacts import operation_folder
from src.gen.eco_gen.config import EcoGenConfig
from src.gen.eco_gen.prompts import (
    ECOSYSTEM_BIND_PROMPT, ECOSYSTEM_DESIGN_PROMPT, ECOSYSTEM_MATCH_PROMPT, SETTING_RULES,
)
from src.gen.eco_gen.registry import (
    covered_environments, ecosystem_fingerprint, ecosystem_lock, ecosystem_payload, load_ecosystems,
    render_ecosystem, save_ecosystems, summarize_ecosystems, usable_ecosystems,
    validate_ecosystem, write_ecosystem_json,
)
from src.gen.env_gen import EnvGen, EnvGenConfig
from src.tools.environment_library import atomic_bytes, commit, json_bytes, recover_pending_publication, settle_commit
from src.gen.evidence import last_payload
from src.tools.tool_manager import ToolManager
from src.tools.world_author import validate_authoring_compatibility
from src.utils.agent_tools import extract, read_sketch, search, web_tools
from src.utils.decorator import ModelOutputValidationError, retry
from src.utils.parser import parse_iso_time
from src.utils.sketch import load_sketches_from_config


@dataclass
class EcoGenContext:
    id: str
    config: EcoGenConfig | None = None


class EcoGen(Gen):
    def load_models(self):
        self.model = self._load_model(self.config.model_alias("ecosystem"))

    def load_agents(self):
        settings = self.agent_model_settings("ecosystem")
        self.match_agent = Agent(
            name="EcosystemMatchAgent", model=self.model, model_settings=settings,
            instructions=ECOSYSTEM_MATCH_PROMPT, tools=[read_sketch],
        )
        self.design_agent = Agent(
            name="EcosystemDesignAgent", model=self.model, model_settings=settings,
            instructions=SETTING_RULES, tools=[read_sketch, *web_tools(search, extract, disabled=self.config.disable_web_tools)],
        )
        self.bind_agent = Agent(
            name="EcosystemBindAgent", model=self.model, model_settings=settings,
            instructions=ECOSYSTEM_BIND_PROMPT, tools=[read_sketch],
        )

    def _catalog(self, envs):
        return load_sketches_from_config(
            self.config.environment_config_path, self.config.sketch_folder, env_names=envs,
        ) if envs else "No available environments."

    def _usable(self, registry, admitted):
        reviewed = {member for spec in registry.values()
                    if (spec.get("workflow_grade") or spec.get("handoff_validation") or {}).get("passed") is True
                    for member in spec["environments"]} & set(admitted)
        hashes = self._library_hashes(reviewed) if reviewed else None
        return usable_ecosystems(registry, admitted, self.config.max_ecosystem_envs, hashes)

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
            for key in ("facts", "initial_time", "workflow", "workflow_grade", "handoffs", "handoff_validation", "research_guidance"):
                spec.pop(key, None)
                if key in registry[spec["name"]]:
                    spec[key] = registry[spec["name"]][key]
            names.add(spec["name"])
            specs.append(spec)
        return {"matches": specs, "reason": decision["reason"]}

    @retry("design_agent", fresh_session=True)
    async def design(self, context, registry, available, name=None, unavailable=(), *, existing=None, save_new=False):
        if save_new:
            registry = load_ecosystems(self.config.ecosystem_config_path)
            unavailable = sorted(set(unavailable) | {member for prior in registry.values()
                for member in prior["environments"] if member not in available})
        if existing is not None and not existing.get("workflow"):
            raise ValueError(f"Ecosystem {existing['name']!r} is a legacy handoff ecosystem and cannot be extended.")
        instructions = (
            ECOSYSTEM_DESIGN_PROMPT + "\n\nEnglish guide template:\n"
            + (Path(__file__).resolve().parents[3] / "envs/interface/interface.md").read_text(encoding="utf-8")
        )
        output = await self._run_stage(
            self.design_agent, id=context.id, sub_id=self.design_agent.name, tags=("ecosystem",),
            context=context, build_prompt=lambda: (
                instructions + "\n\n" + self._guidance()
                + (f"Operation: OPTIONAL EXTENSION (no additions required).\n"
                   f"Saved ecosystem to preserve and optionally extend:\n"
                   f"{json.dumps({k: v for k, v in existing.items() if k not in ('handoff_validation', 'workflow_grade')}, ensure_ascii=False)}\n\n"
                   f"{self._extension_context(existing, available)}\n\n"
                   if existing is not None else "Operation: NEW DESIGN.\n")
                + f"Requested name: {name or 'Choose a new name'}\n"
                f"Maximum members: {self.config.max_ecosystem_envs}\n"
                f"Other ecosystems (do not duplicate their settings):\n"
                f"{summarize_ecosystems({n: s for n, s in registry.items() if not existing or n != existing['name']})}\n\n"
                f"Unavailable or reserved member names (choose other names): {', '.join(unavailable) or 'None'}\n"
                f"Available capabilities:\n{self._catalog(available)}"
            ),
        )
        raw = last_payload(output["ecosystem"])
        if existing is not None:
            raw = self._extension_spec(existing, raw)
        elif isinstance(raw, dict):
            raw = {k: v for k, v in raw.items() if k not in ("handoff_validation", "workflow_grade")}
        spec = self._spec(raw)
        assert spec.get("workflow"), "Include the English Markdown workflow guide"
        missing = [n for n in spec["environments"] if not re.search(rf"\b{re.escape(n)}\b", spec["workflow"])]
        assert not missing, f"Explain each named member's part in the workflow: {', '.join(missing)}"
        if existing is None:
            assert spec["name"] not in registry, "New ecosystem names must be unique"
        assert not name or spec["name"] == name, "Keep the requested ecosystem name"
        if existing is not None and spec == existing:
            return spec
        assert spec.get("facts"), "New ecosystem designs must include shared facts: place, time zone, dates or season, and currency"
        assert spec.get("initial_time"), "New ecosystem designs must include a shared initial_time with a UTC offset"
        known = {env.casefold(): env for env in available}
        broken = {env.casefold() for env in unavailable}
        for env in spec["environments"]:
            assert env.casefold() not in known or env == known[env.casefold()], "Reuse existing environment names exactly"
            if existing is not None and env in existing["environments"]:
                continue
            assert env.casefold() not in broken, f"{env} is unavailable or reserved by another ecosystem; choose another name"
        members = set(spec["environments"])
        for other, prior in ({} if existing is not None or self.config.ecosystem_guidance else registry).items():
            shared = sorted(members & set(prior["environments"]))
            assert len(shared) <= max(2, min(len(members), len(prior["environments"])) // 3), (
                f"This design adopts {len(shared)} members of the existing ecosystem {other} ({', '.join(shared)}), "
                "so it repeats that setting. Choose a setting in another domain and reuse at most a few "
                "setting-agnostic environments.")
        self._validate_initial_times(spec, members & set(available))
        if save_new:
            await self._save_new([spec])
        return spec

    @staticmethod
    def _extension_spec(existing, proposed):
        """Apply additions only; the host retains the saved core without model re-emission."""
        assert isinstance(proposed, dict), "Extension must be an object containing only additions"
        assert set(proposed) <= {"environments", "workflow", "facts", "research_guidance"}, (
            "Extension accepts only new environments, appended workflow/facts and new-member research_guidance"
        )
        added = proposed.get("environments")
        assert isinstance(added, dict), "Extension environments must map only new members to responsibilities"
        assert not set(added) & set(existing["environments"]), "Do not repeat or rewrite existing members"
        if not added:
            assert set(proposed) == {"environments"}, "No extension: return only environments: {}"
            return deepcopy(existing)
        assert "workflow" in proposed, "Explain the added members in an appended workflow section"
        for key in ("workflow", "facts"):
            if key in proposed:
                assert isinstance(proposed[key], str) and proposed[key].strip(), f"Appended {key} must be non-empty prose"
        research = proposed.get("research_guidance", {})
        assert isinstance(research, dict) and set(research) <= set(added), (
            "Extension research_guidance may name only added members"
        )
        spec = deepcopy(existing)
        spec.pop("workflow_grade", None)
        spec.pop("handoff_validation", None)
        spec["environments"].update(added)
        for key in ("workflow", "facts"):
            if key in proposed:
                spec[key] = (spec[key] + "\n\n" if spec.get(key) else "") + proposed[key].strip()
        if research:
            spec["research_guidance"] = {**spec.get("research_guidance", {}), **research}
        return spec

    @staticmethod
    def _extension_context(existing, available):
        members = sorted(set(existing["environments"]) & set(available))
        if not members:
            return "No existing members are admitted yet; retain their saved responsibilities."
        return ("These members keep their current tools and opening records: " + ", ".join(members)
                + ". Use the capability catalog below and read_sketch to check a proposed addition.")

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
            assert not spec.get("workflow") and not spec.get("handoffs"), (
                "Binding defines descriptive membership only; use ecosystem design/build for workflow ecosystems"
            )
            members = set(spec["environments"])
            assert spec["name"] not in names, "New ecosystem names must be unique"
            assert members <= set(available), "Only available environments may be used"
            assert members & set(unbound), "Each new ecosystem must cover unbound environments"
            names.add(spec["name"])
            covered.update(members & set(unbound))
            specs.append(spec)
        assert covered == set(unbound), "Account for every unbound environment"
        for spec in specs:
            self._validate_initial_times(spec, spec["environments"])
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

    @staticmethod
    def _initial_time_problem(manager, name, expected):
        try:
            current = manager.default_world(name).get("current_time")
        except Exception as exc:
            raise RuntimeError(f"Could not assess default current_time for {name}; initial-time compatibility is unassessed") from exc
        parsed = parse_iso_time(current, require_timezone=True)
        if parsed is None or datetime.fromisoformat(parsed) != datetime.fromisoformat(expected):
            return f"{name} default current_time {current!r} does not match ecosystem initial_time {expected}"
        return ""

    def _validate_initial_times(self, spec, members):
        """A saved opening instant must describe every reused member's actual default."""
        if not spec.get("initial_time") or not members:
            return
        manager = ToolManager(str(self.config.environment_config_path))
        try:
            for name in sorted(members):
                problem = self._initial_time_problem(manager, name, spec["initial_time"])
                if problem:
                    raise ModelOutputValidationError(problem + "; choose a compatible opening instant or member")
        finally:
            manager.shutdown()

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
            base = self._env_config()
            files = {}
            documents = [self.config.interface_folder / f"{spec['name']}.md" for spec in specs if spec.get("workflow")]

            def prepare(admitted):
                latest = load_ecosystems(self.config.ecosystem_config_path)
                reserved = {member.casefold() for existing in latest.values()
                            for member in existing["environments"] if member not in admitted}
                for spec in specs:
                    if spec["name"] in latest or (spec.get("workflow") and any(
                            n.casefold() == spec["name"].casefold() for n in latest)):
                        raise ModelOutputValidationError(f"Ecosystem {spec['name']!r} was created concurrently; choose another name")
                    new_members = {member.casefold() for member in spec["environments"] if member not in admitted}
                    if collision := reserved & new_members:
                        raise ModelOutputValidationError(f"Member names reserved by another ecosystem: {sorted(collision)}; choose other names")
                    reserved.update(new_members)
                    latest[spec["name"]] = {k: v for k, v in spec.items() if k not in ("handoff_validation", "workflow_grade")}
                # commit runs its guard under both locks before capturing replacement bytes.
                files[self.config.ecosystem_config_path] = json_bytes(ecosystem_payload(latest))
                for spec in specs:
                    if spec.get("workflow"):
                        files[self.config.interface_folder / f"{spec['name']}.md"] = (spec["workflow"] + "\n").encode()
                return ""

            commit(base.tool_folder, base.environment_config_path, files, lambda registry: registry,
                   guard=prepare, ecosystem_config_path=self.config.ecosystem_config_path,
                   interface_doc=documents[0] if len(documents) == 1 else None)
        await settle_commit(persist)

    async def _save_extension(self, spec, original):
        def persist():
            base = self._env_config()
            files = {}
            document = self.config.interface_folder / f"{spec['name']}.md" if spec.get("workflow") else None

            def prepare(_registry):
                latest = load_ecosystems(self.config.ecosystem_config_path)
                if latest.get(spec["name"]) != original:
                    raise RuntimeError("stale_snapshot: ecosystem changed during extension.")
                latest[spec["name"]] = {k: v for k, v in spec.items() if k not in ("handoff_validation", "workflow_grade")}
                files[self.config.ecosystem_config_path] = json_bytes(ecosystem_payload(latest))
                if document is not None:
                    files[document] = (spec["workflow"] + "\n").encode()
                return ""

            commit(base.tool_folder, base.environment_config_path, files, lambda registry: registry,
                   guard=prepare, ecosystem_config_path=self.config.ecosystem_config_path,
                   interface_doc=document)
        await settle_commit(persist)

    async def _match_environment(self, env, admitted):
        usable = self._usable(load_ecosystems(self.config.ecosystem_config_path), admitted)
        existing = [name for name, spec in usable.items() if env in spec["environments"]]
        if existing:
            return existing, "Already bound."
        choices = {name: spec for name, spec in usable.items()
                   if not spec.get("workflow") and not spec.get("handoffs")
                   and len(spec["environments"]) < self.config.max_ecosystem_envs}
        if any(spec.get("initial_time") for spec in choices.values()):
            manager = ToolManager(str(self.config.environment_config_path))
            try:
                choices = {name: spec for name, spec in choices.items()
                           if not spec.get("initial_time")
                           or not self._initial_time_problem(manager, env, spec["initial_time"])}
            finally:
                manager.shutdown()
        decision = await self._operation(self.match, env, choices) if choices else {
            "matches": [], "reason": "No compatible ecosystem has capacity.",
        }
        if not decision["matches"]:
            return [], decision["reason"]

        def persist():
            with ecosystem_lock(self.config.ecosystem_config_path):
                latest = load_ecosystems(self.config.ecosystem_config_path)
                for spec in decision["matches"]:
                    current = latest.get(spec["name"])
                    old = choices[spec["name"]]
                    if (current
                            and all(current["environments"].get(n) == role for n, role in old["environments"].items())
                            and all(current.get(key) == old.get(key) for key in ("facts", "initial_time", "workflow", "workflow_grade", "handoffs", "handoff_validation"))
                            and len(current["environments"]) < self.config.max_ecosystem_envs):
                        if current == old:
                            latest[spec["name"]] = spec
                        else:
                            current["environments"].setdefault(env, spec["environments"][env])
                save_ecosystems(self.config.ecosystem_config_path, latest)
                return [name for name, spec in self._usable(latest, admitted).items() if env in spec["environments"]]
        matched = await settle_commit(persist)
        return matched, decision["reason"] if matched else "Proposed ecosystem changed or reached its member cap."

    def _library_hashes(self, names):
        registry = json.loads(self.config.environment_config_path.read_text())
        hashes = {}
        for name in names:
            entry = registry.get(name)
            if entry is None or not entry.get("code_sha256"):
                continue
            path = Path(entry["path"])
            if path.is_file():
                digest = hashlib.sha256(path.read_bytes()).hexdigest()
                if digest == entry["code_sha256"]:
                    hashes[name] = digest
        return hashes

    async def grade(self, *, name):
        """Execute and assess an existing workflow ecosystem; never design, extend, or build members."""
        from src.gen.eco_gen.grade import grade
        return await grade(self, name)

    async def bind(self, env_names=None):
        """Bind currently unbound admitted environments; create settings for every unmatched member."""
        admitted, errors = self._admit()
        if env_names is not None and (unknown := set(env_names) - set(admitted)):
            raise ValueError(f"Cannot bind unavailable environment(s): {sorted(unknown)}; errors: {errors}")
        selected = admitted if env_names is None else list(dict.fromkeys(env_names))
        report = {"id": uuid4().hex, "admission_errors": errors, "actions": [], "error": None}
        path = operation_folder(self.config, "ecosystem", "_bindings", report["id"]) / "bindings.json"
        report["artifact"] = str(path)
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
            registry = self._usable(load_ecosystems(self.config.ecosystem_config_path), admitted)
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
        if getattr(self, "_env_base", None) is None:
            self._env_base = self._load_env_config()
        return self._env_base

    def _load_env_config(self):
        overrides = dict(
            environment_config_path=self.config.environment_config_path,
            ecosystem_config_path=self.config.ecosystem_config_path,
            sketch_folder=self.config.sketch_folder,
            evolve=False,
        )
        if self.config.environment_guidance is not None:
            overrides["environment_guidance"] = self.config.environment_guidance
        return Gen.load_config(EnvGenConfig, self.config.env_gen_config_path, **overrides)

    async def _build_member(self, spec, row, *, research_report="", offline_research=False):
        """One member's normal admission/retry path, in the caller's library."""
        base, name = self._env_config(), row["name"]
        guidance = "\n\n".join(filter(None, (
            base.environment_guidance, self._guidance(), render_ecosystem(spec, member=name),
            f"Build ONLY the environment named {name}. Its exact responsibility is: "
            f"{spec['environments'][name]}. Do not implement or rename any other system.",
            ("Implement your steps in the shared workflow through public tools. An operator must be able "
             "to obtain the upstream business fact, identify the same case downstream and read back its "
             "source IDs/versions, amounts and units where promised. Use read_sketch on admitted peers "
             "to preserve their contracts and opening identities. Establish legitimate simulator fixtures "
             "at their owner before assessment; a payment method must belong to the actual member, and "
             "bank statement evidence is not derivable from a payment. Missing authority is a contract "
             "conflict, not permission to fabricate data or change a peer. Choose local tool and argument "
             "names that suit this member; an operator may map documented public values."
             if spec.get("workflow") else ""),
        )))
        research = research_report
        remaining = base.member_case_limit
        retry_feedback = ""
        for attempt in range(self.config.max_env_retries + 1):
            generator = None
            try:
                generator = EnvGen(replace(
                    base,
                    expected_name=name,
                    environment_guidance=guidance + retry_feedback,
                    member_case_limit=remaining,
                    research_guidance="\n\n".join(filter(None, (
                        getattr(base, "research_guidance", None), spec.get("research_guidance", {}).get(name)))) or None,
                    expected_initial_time=spec.get("initial_time"),
                ))
                generator._request_gate = self._request_gate
                result = await generator.gen(
                    research_report=research,
                    **({"offline_research": True} if research and offline_research else {}),
                )
                if result != name:
                    reason = getattr(generator, "failure_reason", "") or "no reason recorded"
                    if reason.startswith("ended in state="):
                        retry_feedback = "\n\nPrevious build of this member ended without admission. Address its evidence:\n" + reason
                    raise RuntimeError(f"Requested {name}, EnvGen returned {result!r}: {reason}")
            except asyncio.CancelledError:
                row["attempts"].append({"attempt": attempt + 1, "error": "CancelledError"})
                raise
            except Exception as exc:
                row["attempts"].append({"attempt": attempt + 1, "error": f"{type(exc).__name__}: {exc}"})
                self.logger.logger.warning("Environment %s attempt %d failed: %s", name, attempt + 1, exc)
                recover_pending_publication(base.environment_config_path, base.tool_folder)
                latest = json.loads(base.environment_config_path.read_text()) if base.environment_config_path.exists() else {}
                if name in latest:
                    check = ToolManager(str(base.environment_config_path))
                    try:
                        self._check_member(check, name)
                        if spec.get("initial_time") and (problem := self._initial_time_problem(check, name, spec["initial_time"])):
                            raise ValueError(problem)
                    except Exception as invalid:
                        row["attempts"][-1]["error"] += f"; the registered member is unusable: {invalid}"
                        return row
                    finally:
                        check.shutdown()
                    row.update(admitted=True, recovered_publication=True)
                    return row
                if getattr(generator, "contract_conflict", False):
                    row["contract_conflict"] = getattr(generator, "failure_reason", str(exc))
                    return row
            else:
                row["attempts"].append({"attempt": attempt + 1, "error": None})
                row["admitted"] = True
                return row
            finally:
                remaining -= getattr(generator, "member_cases_used", 0)
                if row["attempts"] and getattr(generator, "last_report", None):
                    row["attempts"][-1]["artifact"] = generator.last_report
                research = getattr(generator, "research_report", research)
                offline_research = getattr(generator, "offline_research", offline_research) if research else False
        return row

    async def build_environments(self, spec, *, original=None):
        """Build missing members with fresh EnvGen attempts; preserve the full ecosystem brief."""
        spec = self._spec(spec)
        if spec.get("workflow") and original is None:
            document = self.config.interface_folder / f"{spec['name']}.md"
            if not document.is_file():
                atomic_bytes(document, (spec["workflow"] + "\n").encode())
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
                    if spec.get("initial_time"):
                        problem = self._initial_time_problem(manager, name, spec["initial_time"])
                        if problem:
                            raise ValueError(problem)
                except Exception as exc:
                    raise RuntimeError(f"Registered ecosystem system {name!r} is incompatible: {exc}") from exc
        finally:
            if manager:
                manager.shutdown()
        semaphore = asyncio.Semaphore(self.config.concurrency)
        rows = {name: {"name": name, "admitted": False, "attempts": []} for name in missing}
        operation_id = uuid4().hex
        report_path = operation_folder(self.config, "ecosystem", spec["name"], operation_id) / "build.json"
        report = {
            "ecosystem": spec["name"],
            "operation_id": operation_id,
            "artifact": str(report_path),
            "contract_hash": ecosystem_fingerprint(spec),
            "existing": sorted(existing),
            "environments": list(rows.values()),
            "error": None,
        }
        write_ecosystem_json(report_path.parent / "spec.json", spec)
        if spec.get("workflow"):
            (report_path.parent / "interface.md").write_text(spec["workflow"] + "\n", encoding="utf-8")

        async def build(name):
            async with semaphore:
                try:
                    return await self._build_member(spec, rows[name])
                finally:
                    write_ecosystem_json(report_path, report)

        tasks = [asyncio.create_task(build(name)) for name in missing]
        try:
            await asyncio.gather(*tasks)
            failures = [name for name, row in rows.items() if not row["admitted"]]
            if failures:
                raise RuntimeError(f"Ecosystem system(s) failed or returned an unexpected name after retries: {failures}")
            if original is not None:
                await self._save_extension(spec, original)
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
        """Design/build a new workflow ecosystem, or resume and optionally extend a saved one."""
        registry = load_ecosystems(self.config.ecosystem_config_path)
        existing = registry.get(name)
        if existing is not None and not self.config.enable_envs_extension:
            spec = existing
        else:
            admitted, errors = await asyncio.to_thread(self._admit)
            if existing is not None and (broken := set(existing["environments"]) & set(errors)):
                raise RuntimeError(f"Cannot extend an ecosystem with incompatible registered members: {sorted(broken)}")
            if errors:
                self.logger.logger.warning("Ecosystem design skips unloadable environments: %s", errors)
            reserved = {member for prior in registry.values() for member in prior["environments"]
                        if member not in admitted}
            args = (registry, admitted, name, sorted(set(errors) | reserved))
            spec = await self._operation(
                self.design, *args,
                **({"existing": existing} if existing else {"save_new": True}),
            )
        self.logger.logger.info("Ecosystem %s: build missing members; resume with --ecosystem %s",
                                spec["name"], spec["name"])
        extension = existing is not None and spec != existing
        await self.build_environments(spec, **({"original": existing} if extension else {}))
        return spec

    @staticmethod
    def select(registry, admitted, *, max_envs, name, rng, source_hashes=None):
        """Sample a usable ecosystem by member count, then a uniform operator role."""
        choices = usable_ecosystems(registry, admitted, max_envs, source_hashes)
        if name is not None:
            if name not in choices:
                raise ValueError(
                    f"Ecosystem {name!r} is absent, exceeds max_ecosystem_envs, has unavailable members, or lacks a current review. "
                    "For a workflow ecosystem, build its members then run scripts/gen/run_ecogen.py --ecosystem NAME --grade."
                )
            spec = choices[name]
        else:
            if not choices:
                raise ValueError("No usable ecosystem. Run scripts/gen/run_ecogen.py first.")
            candidates = [choices[key] for key in sorted(choices)]
            spec = rng.choices(candidates, weights=[len(s["environments"]) for s in candidates], k=1)[0]
        target = rng.choice(sorted(spec["environments"]))
        return deepcopy(spec), target


_logger = logging.getLogger(__name__)


async def _require_workflow_grade(generator, spec: dict, ecosystem_config_path) -> None:
    if not spec.get("workflow"):
        return
    # 建好成员只说明可运行；进入任务生成前才需要这份源码对应的协作评分。
    saved = load_ecosystems(ecosystem_config_path)[spec["name"]]
    if ecosystem_fingerprint(saved) != ecosystem_fingerprint(spec):
        raise RuntimeError(f"Ecosystem {spec['name']} changed before workflow admission; reselect its current contract.")
    receipt = saved.get("workflow_grade", {})
    if (receipt.get("contract_hash") == ecosystem_fingerprint(saved)
            and set(receipt["source_hashes"]) == set(saved["environments"])
            and receipt["source_hashes"] == await asyncio.to_thread(generator._library_hashes, saved["environments"])):
        if receipt["passed"]:
            return
        raise RuntimeError(f"Workflow Grade failed for {spec['name']}: {receipt.get('artifact', '')}")
    grade = await generator.grade(name=saved["name"])
    if grade["status"] != "passed":
        raise RuntimeError(f"Workflow Grade {grade['status']} for {spec['name']}: {grade.get('artifact', '')}")


async def prepare_ecosystem(
    config: EcoGenConfig,
    *,
    ecosystem_name: str | None = None,
    seed: int | None = None,
    eco_cls=None,
) -> tuple[dict, list[str]] | None:
    """Select/extend a reusable ecosystem and verify its workflow grade for scenario generation."""
    if not config.enable_envs_extension and not ecosystem_name:
        return None
    eco_cls = eco_cls or EcoGen
    registry = load_ecosystems(config.ecosystem_config_path)
    requested = registry.get(ecosystem_name, {})
    if requested.get("workflow") and len(requested["environments"]) > config.max_ecosystem_envs:
        raise ValueError(f"Ecosystem {requested['name']!r} exceeds the scenario member cap")
    if not config.enable_envs_extension:
        if requested.get("workflow"):
            await _require_workflow_grade(eco_cls(config), requested, config.ecosystem_config_path)
        return None
    generator = eco_cls(config)
    if requested.get("workflow"):
        # 指名的生态先完成扩员，再验收最终版本，避免扩员前后各评一次。
        spec = requested
    else:
        admitted, _ = await asyncio.to_thread(generator._admit)
        hashes = await asyncio.to_thread(generator._library_hashes, admitted)
        spec, _ = eco_cls.select(
            registry, admitted, max_envs=config.max_ecosystem_envs,
            name=ecosystem_name,
            rng=random.Random(f"ecosystem:{seed}" if seed is not None else None),
            source_hashes=hashes,
        )
    if spec.get("handoffs") and not spec.get("workflow"):
        _logger.info("Reusing legacy read-only ecosystem %s (%d environments) without extension",
                     spec["name"], len(spec["environments"]))
        return spec, []
    _logger.info("Reusing ecosystem %s (%d environments); Design will assess extension",
                 spec["name"], len(spec["environments"]))
    prepared = await generator.gen(name=spec["name"])
    await _require_workflow_grade(generator, prepared, config.ecosystem_config_path)
    return prepared, sorted(set(prepared["environments"]) - set(spec["environments"]))
