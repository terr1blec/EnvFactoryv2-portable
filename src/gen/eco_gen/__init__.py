"""EcoGen owns ecosystem design, environment construction, binding, and selection."""

import asyncio
import json
import hashlib
import logging
import random
import re
from copy import deepcopy
from dataclasses import dataclass, replace
from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4
from agents import Agent
from agents.exceptions import MaxTurnsExceeded

from src.gen import Gen, _final_blocked_reason
from src.gen.artifacts import audit_reference, operation_folder
from src.gen.eco_gen.config import EcoGenConfig
from src.gen.eco_gen.handoffs import HandoffAudit, check_handoff_sources
from src.gen.eco_gen.repair_evidence import acceptance_interface, has_handoff_readback, required_cases, regressions_passed, validate_case_routes
from src.gen.eco_gen.prompts import (
    ECOSYSTEM_BIND_PROMPT, ECOSYSTEM_DESIGN_PROMPT, ECOSYSTEM_MATCH_PROMPT,
    ECOSYSTEM_HANDOFF_PROMPT, HANDOFF_BUILD_RULES, LEGACY_EXTENSION_PROMPT, SETTING_RULES,
)
from src.gen.eco_gen.registry import (
    covered_environments, ecosystem_lock, handoff_fingerprint, load_ecosystems, native_handoff_passed, render_ecosystem,
    requires_joint_validation, save_ecosystems, summarize_ecosystems, usable_ecosystems, validate_ecosystem, write_ecosystem_json,
)
from src.gen.env_gen import EnvGen, EnvGenConfig
from src.gen.env_gen.checks import advance_clock
from src.gen.env_gen.library import atomic_bytes, commit, json_bytes, recover_pending_publication, settle_commit
from src.gen.evidence import MissingSourceEvidence, _admitted_ledger, handoff_payload, last_payload
from src.gen.query_gen.execute import shown_tool_result
from src.tools.tool_manager import ToolManager
from src.tools.tool_parser import ToolCall
from src.tools.world_author import validate_authoring_compatibility
from src.utils.agent_tools import extract, read_sketch, search, web_tools
from src.utils.decorator import ContextOverflowError, ModelOutputValidationError, retry
from src.utils.hashing import sha256_json
from src.utils.parser import json_object, parse_iso_time
from src.utils.tool_result import is_tool_crash, is_tool_error
from src.utils.sketch import load_sketches_from_config

ECOSYSTEM_TIME_TOOL = "advance_ecosystem_time"
ECOSYSTEM_TIME_SCHEMA = {"type": "function", "function": {
    "name": ECOSYSTEM_TIME_TOOL,
    "description": "Audit control: advance every member's private world to the same later ISO 8601 instant, "
                   "applying its normal time-driven effects. This does not create physical business events.",
    "parameters": {"type": "object", "properties": {"new_time": {"type": "string"}},
                   "required": ["new_time"]}}}


@dataclass
class EcoGenContext:
    id: str
    config: EcoGenConfig | None = None


class HandoffValidationError(RuntimeError):
    """Members remain admitted; the source-bound joint audit did not establish readiness."""

    def __init__(self, ecosystem, audit):
        self.ecosystem = ecosystem
        self.audit = audit
        message = "Ecosystem members were admitted, but actual producer-to-recipient handoff checks failed."
        if audit.get("error"):
            message += f" {audit['error']}"
        super().__init__(message)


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
        self.handoff_agent = Agent(
            name="EcosystemHandoffAgent", model=self.model, model_settings=settings,
            instructions=ECOSYSTEM_HANDOFF_PROMPT,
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
            # Binding adds capabilities; it must not relocate or reschedule the shared setting.
            for key in ("facts", "initial_time", "workflow", "workflow_grade", "handoffs", "acceptance_cases", "handoff_validation", "research_guidance"):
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
        legacy_extension = existing is not None and not existing.get("workflow")
        instructions = LEGACY_EXTENSION_PROMPT if legacy_extension else (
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
        # 模型只提出设计；两种验收记录都只由对应的验收程序签发。
        if isinstance(raw, dict):
            raw = {k: v for k, v in raw.items() if k not in ("handoff_validation", "workflow_grade")}
        spec = self._spec(raw)
        if not legacy_extension:
            assert spec.get("workflow"), "Include the English Markdown workflow guide"
            missing = [n for n in spec["environments"] if not re.search(rf"\b{re.escape(n)}\b", spec["workflow"])]
            assert not missing, f"Explain each named member's part in the workflow: {', '.join(missing)}"
        else:
            assert not spec.get("workflow"), "An extension must preserve the saved contract format"
        if existing is not None:
            spec = self._extension_spec(existing, spec)
        else:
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
                continue # Retain this ecosystem's own unfinished members.
            assert env.casefold() not in broken, f"{env} is unavailable or reserved by another ecosystem; choose another name"
        members = set(spec["environments"])
        for other, prior in ({} if existing is not None or self.config.ecosystem_guidance else registry).items():
            shared = sorted(members & set(prior["environments"]))
            assert len(shared) <= max(2, min(len(members), len(prior["environments"])) // 3), (
                f"This design adopts {len(shared)} members of the existing ecosystem {other} ({', '.join(shared)}), "
                "so it repeats that setting. Choose a setting in another domain and reuse at most a few "
                "setting-agnostic environments.")
        self._validate_initial_times(spec, members & set(available))
        if legacy_extension:
            self._validate_legacy_extension(existing, spec, members & set(available))
        if save_new:
            await self._save_new([spec])
        return spec

    @staticmethod
    def _extension_spec(existing, proposed):
        """An extension can add members and contracts, never rewrite the saved core."""
        assert proposed["name"] == existing["name"], "Keep the saved ecosystem name"
        old_research = existing.get("research_guidance", {})
        research = proposed.get("research_guidance", {})
        assert all(research.get(name, text) == text for name, text in old_research.items()), (
            "Keep saved member research_guidance unchanged"
        )
        if old_research:
            proposed["research_guidance"] = {**old_research, **research}
        assert all(proposed["environments"].get(n) == role for n, role in existing["environments"].items()), (
            "Keep every existing member and responsibility unchanged"
        )
        old_facts, facts = existing.get("facts"), proposed.get("facts")
        assert not old_facts or facts == old_facts or (facts and facts.startswith(old_facts + "\n\n")), (
            "Preserve existing facts verbatim; append additional facts after a blank line"
        )
        assert "initial_time" not in existing or proposed.get("initial_time") == existing["initial_time"], (
            "Keep the saved initial_time unchanged"
        )
        old_handoffs = existing.get("handoffs", [])
        old_cases = existing.get("acceptance_cases", [])
        if old_cases:
            proposed["acceptance_cases"] = required_cases(existing, proposed.get("acceptance_cases", []))
        handoffs = proposed.get("handoffs", [])
        assert sha256_json(handoffs[:len(old_handoffs)], strict=True) == sha256_json(old_handoffs, strict=True), (
            "Keep every existing handoff unchanged and in order"
        )
        added = set(proposed["environments"]) - set(existing["environments"])
        if existing.get("workflow") and added:
            assert proposed.get("workflow", "").startswith(existing["workflow"] + "\n"), (
                "Preserve the saved guide and append the new member's workflow"
            )
        if not added:
            assert handoffs == old_handoffs, "New handoffs require an added environment"
            assert proposed.get("acceptance_cases", []) == old_cases, "Keep saved acceptance cases when declining extension"
            return deepcopy(existing) # A declined extension preserves even the controller receipt.
        assert all(h["producer"] in added or h["recipient"] in added
                   for h in handoffs[len(old_handoffs):]), "New handoffs must involve an added environment"
        return proposed

    def _extension_context(self, existing, available):
        """Ground additions in the admitted implementation, especially legacy briefs with no facts."""
        members = sorted(set(existing["environments"]) & set(available))
        if not members:
            return "No existing members are admitted yet; retain their saved responsibilities."
        if existing.get("workflow"):
            return ("These members keep their current tools and opening records: " + ", ".join(members)
                    + ". Use the capability catalog below and read_sketch to check a proposed addition.")
        registry = json.loads(self.config.environment_config_path.read_text())
        base = self._env_config()
        manager = ToolManager(str(self.config.environment_config_path))
        evidence = {}
        try:
            for name in members:
                examples = {}
                try:
                    ledger, digest = _admitted_ledger(registry, base, name)
                except (OSError, KeyError, TypeError, ValueError) as exc:
                    digest, note = None, f"No source-bound audit available: {exc}"
                else:
                    note = "Audit examples are later public workflows, not opening fixtures."
                    for event in ledger:
                        tool = event.get("tool_name", "")
                        if event.get("outcome") == "success" and tool not in examples and not is_tool_error(event["result"]):
                            examples[tool] = {"arguments": event.get("arguments"),
                                              "result": json_object(event["result"])}
                evidence[name] = {
                    "public_tools": manager.filter_tools([name]),
                    "default_world": manager.default_world(name),
                    "source_hash": digest, "audit_note": note, "public_examples": examples,
                }
        finally:
            manager.shutdown()
        return ("Existing admitted member evidence (FIXED): public APIs, exact default opening state and "
                "source-bound public results. Preserve actual reference IDs, names, enum/range/null meanings "
                "and opening records; never invent different fixtures for an existing member. "
                "Schema and audit tool names include the lowercase member prefix; strip that prefix "
                "in handoff produce_tool/receive_tool (donorhospital_submit_donor_referral becomes submit_donor_referral). "
                "Read the full producing result: every wire key, including status, must be retained. "
                "Successful audit examples illustrate subsequent workflows and do not create opening events.\n"
                + json.dumps(evidence, ensure_ascii=False, allow_nan=False))

    def _validate_legacy_extension(self, existing, spec, reused):
        """旧生态扩员时，原来明确约定的端点与回放用例仍要成立。"""
        assert len(spec["environments"]) == 1 or spec.get("handoffs"), (
            "Multi-member legacy extensions must include an explicit shared handoff"
        )
        connected = set(existing["environments"])
        while True:
            expanded = connected | {
                endpoint for handoff in spec.get("handoffs", [])
                if handoff["producer"] in connected or handoff["recipient"] in connected
                for endpoint in (handoff["producer"], handoff["recipient"])
            }
            if expanded == connected:
                break
            connected = expanded
        assert connected == set(spec["environments"]), (
            "New ecosystem members must form one connected workflow through declared handoffs, "
            "attached to the existing members when extending. "
            "Remove peripheral members or choose a genuinely connected core; do not invent "
            "unnecessary transfers just to connect the graph."
        )
        added_edges = spec.get("handoffs", [])[len(existing.get("handoffs", [])):]
        self._validate_extension_tools(added_edges, reused)
        if added_edges:
            assert all(edge.get("rules") for edge in added_edges), "Include public rules on every new handoff"
            assert all("duplicate" in edge for edge in added_edges), "Declare duplicate.mode on every new handoff"
            cases = spec.get("acceptance_cases", [])
            assert cases, "Include acceptance_cases for the new handoff"
            assert has_handoff_readback(cases, added_edges), "Include a live transfer and recipient readback on a new handoff"
            saved_ids = {c["id"] for c in existing.get("acceptance_cases", [])}
            try:
                validate_case_routes([c for c in cases if c["id"] not in saved_ids], spec["handoffs"])
            except ValueError as exc:
                raise ModelOutputValidationError(str(exc)) from exc

    def _validate_extension_tools(self, handoffs, reused):
        """Reject proposed new endpoints that would require changing admitted member code."""
        if not handoffs or not reused:
            return
        manager = ToolManager(str(self.config.environment_config_path))
        try:
            tools = {schema["function"]["name"] for schema in manager.filter_tools(sorted(reused))}
            for handoff in handoffs:
                for endpoint, operation in (("producer", "produce_tool"), ("recipient", "receive_tool")):
                    name, tool = handoff[endpoint], handoff[operation]
                    assert name not in reused or f"{name.lower()}_{tool}" in tools, (
                        f"{name} does not expose {tool}; extensions cannot change existing member code"
                    )
            registry = json.loads(self.config.environment_config_path.read_text())
            bound = {}
            for handoff in handoffs:
                producer = handoff["producer"]
                if producer not in reused:
                    continue
                tool = f"{producer.lower()}_{handoff['produce_tool']}"
                try:
                    if producer not in bound:
                        bound[producer] = _admitted_ledger(registry, self._env_config(), producer)[0]
                    for event in bound[producer]:
                        if (event.get("tool_name") != tool or event.get("outcome") != "success"
                                or is_tool_error(event["result"])):
                            continue
                        try:
                            handoff_payload(handoff, event["result"], event=event)
                        except MissingSourceEvidence:
                            continue  # 旧事件缺状态证据时，由联测实跑，仍检查后面的其它返回。
                except MissingSourceEvidence:
                    continue # Acquire missing evidence in the expanded native audit.
                except (OSError, KeyError, TypeError, ValueError) as exc:
                    raise ModelOutputValidationError(
                        f"Extension wire for {tool} is not supported by its admitted producer evidence: {exc}"
                    ) from exc
        finally:
            manager.shutdown()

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
            assert not spec.get("workflow") and not requires_joint_validation(spec), "Binding cannot create unvalidated handoff contracts; use ecosystem design/build"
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
            with ecosystem_lock(self.config.ecosystem_config_path):
                latest = load_ecosystems(self.config.ecosystem_config_path)
                path = self.config.environment_config_path
                admitted = json.loads(path.read_text()) if path.exists() else {}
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
                save_ecosystems(self.config.ecosystem_config_path, latest)
                for spec in specs:
                    if spec.get("workflow"):
                        atomic_bytes(self.config.interface_folder / f"{spec['name']}.md", (spec["workflow"] + "\n").encode())
        await settle_commit(persist)


    async def _match_environment(self, env, admitted):
        usable = self._usable(load_ecosystems(self.config.ecosystem_config_path), admitted)
        existing = [name for name, spec in usable.items() if env in spec["environments"]]
        if existing:
            return existing, "Already bound."
        # Adding a member changes the scope certified by a handoff receipt.
        choices = {name: spec for name, spec in usable.items()
                   if not spec.get("workflow") and not requires_joint_validation(spec) and len(spec["environments"]) < self.config.max_ecosystem_envs}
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
            # Model work runs outside the lock. Merge only the new membership,
            # preserving additions committed by another process in the meantime.
            with ecosystem_lock(self.config.ecosystem_config_path):
                latest = load_ecosystems(self.config.ecosystem_config_path)
                for spec in decision["matches"]:
                    current = latest.get(spec["name"])
                    old = choices[spec["name"]]
                    if (current
                            and all(current["environments"].get(n) == role for n, role in old["environments"].items())
                            and all(current.get(key) == old.get(key) for key in ("facts", "initial_time", "workflow", "workflow_grade", "handoffs", "handoff_validation"))
                            and len(current["environments"]) < self.config.max_ecosystem_envs):
                        if current == old: # Membership edits preserve the saved setting and clock.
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

    async def _record_handoff_validation(self, spec, audit, *, snapshot, base, invalidated_spec=None, regression_cases=()):
        """Publish only the executed snapshot; incomplete reassessment preserves current proof."""
        from src.gen.eco_gen.grade import regression_requirements
        passed = native_handoff_passed(spec, audit)
        contradiction = (audit.get("status") == "defect" or self._original_material_violation(spec, audit)
                         or any(row.get("status") == "incompatible" for row in audit.get("source_checks", [])))
        if not passed and not contradiction:
            return False
        if audit.get("contract_hash") != handoff_fingerprint(spec):
            raise RuntimeError("Native proof does not match the captured shared contract.")
        if passed and spec.get("acceptance_cases"):
            proof = audit.get("regression_audit") or {}
            if (proof.get("status") != "passed" or proof.get("source_hashes") != audit.get("source_hashes")
                    or proof.get("contract_hash") != audit["contract_hash"]):
                raise RuntimeError("Missing acceptance evidence for the captured contract and sources.")
        receipt_spec = invalidated_spec or spec
        hashes = audit.get("source_hashes", {})
        if (set(hashes) != set(spec["environments"])
                or any(snapshot.entries.get(name) is None
                       or hashes.get(name) != snapshot.entries[name].get("code_sha256")
                       for name in receipt_spec["environments"])):
            raise RuntimeError("Native proof does not match the captured member sources.")
        if invalidated_spec is not None and (passed or invalidated_spec != snapshot.spec
                                             or not self._original_material_violation(invalidated_spec, audit)):
            raise RuntimeError("Original-scope invalidation requires an attributed native contradiction.")
        destination = self.config.ecosystem_config_path.resolve()
        files = {}

        def guard(_registry):
            if snapshot.changed(self, base):
                return "stale_snapshot: library or shared contract changed during handoff validation."
            latest = load_ecosystems(destination)
            if latest.get(spec["name"]) != snapshot.spec:
                return "stale_snapshot: ecosystem membership or receipt changed during handoff validation."
            if regression_requirements(self, spec["name"]) != list(regression_cases):
                return "stale_snapshot: published recovery requirements changed during handoff validation."
            receipt = {"passed": passed, "contract_hash": handoff_fingerprint(receipt_spec),
                       "source_hashes": dict(hashes) if passed else {},
                       "artifact": str(Path(audit["artifact"]).resolve())}
            latest[spec["name"]] = {**deepcopy(receipt_spec), "handoff_validation": receipt}
            files[destination] = json_bytes(latest)
            if regression_cases:
                files[Path(audit["artifact"]).parent / "regression_suite.json"] = json_bytes({
                    "published": True, "ecosystem": receipt_spec["name"], "source_hashes": hashes,
                    "cases": list(regression_cases)})
            if invalidated_spec is not None:
                audit["original_scope_invalidated"] = {"contract_hash": handoff_fingerprint(invalidated_spec),
                    "source_hashes": {name: hashes[name] for name in invalidated_spec["environments"]}}
                files[Path(audit["artifact"])] = json_bytes(audit)
            return ""

        refusal = await settle_commit(commit, base.tool_folder, base.environment_config_path, files,
            lambda registry: registry, guard=guard, ecosystem_config_path=destination)
        if refusal:
            raise RuntimeError(refusal)
        return True

    async def plan_repair(self, context, packet):
        from src.gen.eco_gen.repair_prompts import REPAIR_PLAN_PROMPT
        agent = Agent(name="EcosystemRepairPlanAgent", model=self.model,
                      model_settings=self.agent_model_settings("ecosystem"), instructions=REPAIR_PLAN_PROMPT)
        packet = {**packet, "controller_tools": [ECOSYSTEM_TIME_SCHEMA]}
        # 调用模型时，同一份评分发现和同一版规格各发一次。宿主仍保留完整基线做验收。
        if "grade" in packet and packet["grade"]["findings"] == packet.get("findings"):
            del packet["findings"]
        if "current_spec" in packet and packet["current_spec"] == packet["spec"]:
            del packet["current_spec"]
        if "published_regressions" in packet:
            design_cases = packet["spec"].get("acceptance_cases", [])
            packet["published_regressions"] = [case for case in packet["published_regressions"] if case not in design_cases]
        if "grade" in packet and "joint_evidence" in packet:
            joint = packet["joint_evidence"]
            packet["grade"] = {**packet["grade"], "findings": [
                {key: value for key, value in finding.items()
                 if not (key == "native_checks" and value == joint.get("checks")
                         or key == "source_checks" and value == joint.get("source_checks"))}
                for finding in packet["grade"]["findings"]]}
        output = await self._run_stage(agent, id=context.id, sub_id=agent.name, context=context,
            tags=("repair",), bare_json_tag="repair", build_prompt=lambda: json.dumps(packet, ensure_ascii=False, separators=(",", ":")))
        return last_payload(output["repair"])

    async def review_repair(self, context, packet):
        from src.gen.eco_gen.repair_prompts import REPAIR_REVIEW_PROMPT
        agent = Agent(name="EcosystemRepairReviewAgent", model=self.model,
                      model_settings=self.agent_model_settings("ecosystem"), instructions=REPAIR_REVIEW_PROMPT)
        output = await self._run_stage(agent, id=context.id, sub_id=agent.name, context=context,
            tags=("review",), bare_json_tag="review", build_prompt=lambda: json.dumps(packet, ensure_ascii=False))
        return last_payload(output["review"])

    async def repair(self, *, name, dry_run=False, allow_contract_update=False, cases=()):
        """Stage, validate and atomically publish a bounded ecosystem repair."""
        from src.gen.eco_gen.repair import repair
        return await repair(self, name, dry_run=dry_run, allow_contract_update=allow_contract_update, cases=cases)

    async def grade(self, *, name, member_grades=None):
        """Reassess an existing ecosystem; never design, extend, or build members."""
        from src.gen.eco_gen.grade import grade
        return await grade(self, name, member_grades=member_grades)

    async def audit_handoffs(self, context, spec, base, *, catalog=None, report_path=None,
                             replay_events=None, regression_cases=None):
        """Exercise linked native workflows in separate private worlds, with controller-owned evidence."""
        contracts = spec.get("handoffs", [])
        audit = HandoffAudit(contracts)
        report = {"ecosystem": spec["name"], "contract_hash": handoff_fingerprint(spec),
                  "context_id": context.id, "log_folder": str(self.config.log_folder),
                  "checks": [], "source_hashes": {}, "rounds": 0,
                  "ledger": audit.ledger, "blocked_attempts": [], "clock_controls": [], "error": None,
                  "status": "incomplete"}
        artifact = (Path(report_path) if report_path is not None else
                    operation_folder(self.config, "ecosystem", spec["name"], context.id) / "handoff.json")
        report["artifact"] = str(artifact)
        manager, started = None, False
        sub_id = self.handoff_agent.name

        def fail(reason, status="incomplete"):
            report["error"] = reason
            report["status"] = status
            report["checks"] = audit.results() + [{"passed": False, "error": reason, "phase": "joint_audit"}]

        try:
            manager = ToolManager(builtin_config_path="")

            def prepare():
                registry = json.loads(base.environment_config_path.read_text())
                hashes = {}
                for name in spec["environments"]:
                    if name not in registry and regression_cases is not None:
                        continue # A fixed missing-feature witness can fail before a member exists.
                    entry = registry[name]
                    source = Path(entry["path"]).read_bytes()
                    if (hashlib.sha256(source).hexdigest() != entry.get("code_sha256")
                            or not manager.register_server(name, entry["path"], source_code=source)):
                        raise ValueError(f"Cannot load the registered source for {name}.")
                    validate_authoring_compatibility(manager, name)
                    hashes[name] = hashlib.sha256(manager._servers[name]["source_code"]).hexdigest()
                return hashes

            # A cancelled import must finish before shutdown; otherwise its thread
            # could register another module after the private manager was closed.
            report["source_hashes"] = await settle_commit(prepare)
            clients = {name: f"{name}-joint-audit-{context.id}" for name in report["source_hashes"]}
            for name, client in clients.items():
                world = manager.default_world(name)
                if spec.get("initial_time") and self._initial_time_problem(manager, name, spec["initial_time"]):
                    raise ValueError(f"{name} no longer shares the ecosystem opening clock.")
                manager.get_or_create_client(client, world)
            member_tools = {schema["function"]["name"]: name for name in clients
                            for schema in manager.filter_tools([name])}
            if ECOSYSTEM_TIME_TOOL in member_tools:
                raise ValueError("A public tool collides with the ecosystem audit clock control.")
            schemas = manager.filter_tools(list(clients)) + [ECOSYSTEM_TIME_SCHEMA]
            audit = HandoffAudit(contracts, {schema["function"]["name"]: schema["function"]["parameters"]
                                             for schema in schemas})
            report["ledger"] = audit.ledger
            # Loaded public receiver schemas can disprove compatibility before a
            # model spends rounds rediscovering an already observed wire defect.
            typed_checks = await settle_commit(check_handoff_sources, contracts, base, audit.receiver_schemas)
            report["source_checks"] = typed_checks
            if regression_cases is None and any(not check["passed"] and check["status"] != "needs_evidence"
                                               for check in typed_checks):
                report.update(checks=typed_checks, status="invalid_sources",
                              error="Observed admitted producer wires do not fit the current receiver schemas.")
                return report
            expected = {name: digest for row in typed_checks for name, digest in row["source_hashes"].items()}
            if any(report["source_hashes"].get(name) != digest for name, digest in expected.items()):
                raise ValueError("Member source changed between loading and the source-bound wire check.")
            if not contracts and regression_cases is None:
                report.update(status="passed", usage={"requests": 0, "prompt_tokens": 0, "completion_tokens": 0})
                return report

            def refusal(message):
                return json.dumps({"error": {"code": "AUDIT_CALL_REFUSED", "message": message}})

            def public_call_count():
                return sum(event["tool_name"] != ECOSYSTEM_TIME_TOOL for event in audit.ledger)

            def advance_all(args):
                before = {name: manager.get_config(client) for name, client in clients.items()}
                parsed = parse_iso_time(args.get("new_time"), require_timezone=True)
                invalid = set(args) != {"new_time"} or parsed is None or any(
                    (now := parse_iso_time(world.get("current_time"), require_timezone=True)) is None
                    or datetime.fromisoformat(parsed) <= datetime.fromisoformat(now) for world in before.values()
                )
                results = {}
                for name, client in (() if invalid else clients.items()):
                    results[name] = advance_clock(manager, client, name, {"new_time": parsed})
                    actual = parse_iso_time(manager.get_config(client).get("current_time"), require_timezone=True)
                    if not is_tool_error(results[name]) and (actual is None
                            or datetime.fromisoformat(actual) != datetime.fromisoformat(parsed)):
                        results[name] = refusal(f"{name} did not settle at the requested shared instant.")
                    if is_tool_error(results[name]):
                        for restore, previous in before.items():
                            manager.close_client(clients[restore])
                            manager.get_or_create_client(clients[restore], previous)
                        break
                failed = next((name for name, result in results.items() if is_tool_error(result)), None)
                after = {name: manager.get_config(client) for name, client in clients.items()}
                result = (refusal("new_time must be a timezone-aware instant later than every member's clock.") if invalid else
                          f"Error calling {ECOSYSTEM_TIME_TOOL}: {failed} could not advance; all member worlds were restored: {results[failed]}" if failed else
                          json.dumps({"success": True, "current_time": parsed}))
                control = {"after_public_call": public_call_count(), "arguments": args,
                    "result": result, "member_results": results,
                    "before_state_hashes": {name: sha256_json(world, strict=True) for name, world in before.items()},
                    "after_state_hashes": {name: sha256_json(world, strict=True) for name, world in after.items()}}
                report["clock_controls"].append(control)
                # Join the observed final transition to each member's execution chain,
                # after every member has committed or all worlds have been restored.
                for name, world in after.items():
                    audit.record(name, ECOSYSTEM_TIME_TOOL, args, result,
                                 control["before_state_hashes"][name], control["after_state_hashes"][name],
                                 world.get("current_time"))
                return result

            def call_tool(call, *, duplicate_probe=True, expect_refusal=False):
                args = json_object(call.arguments)
                name = member_tools.get(call.name)
                error = None
                if not isinstance(args, dict):
                    error = "Arguments must be a JSON object."
                elif call.name == ECOSYSTEM_TIME_TOOL:
                    return advance_all(args)
                elif name is None:
                    error = "Only the supplied public member tools and shared-clock control are available."
                elif not expect_refusal:
                    error = audit.receiver_error(name, call.name, args)
                if error:
                    result = refusal(error)
                    report["blocked_attempts"].append({"after_public_call": public_call_count(),
                        "environment": name, "tool_name": call.name, "arguments": args, "result": result})
                    return result # Controller refusals are not evidence of native duplicate safety.
                before = manager.get_config(clients[name])
                before_hash = sha256_json(before, strict=True)
                original_args = deepcopy(args)
                result = manager.call_tool(clients[name], call.name, args)
                try:
                    after = manager.get_config(clients[name])
                    after_hash = sha256_json(after, strict=True)
                except (TypeError, ValueError) as exc:
                    audit.record(name, call.name, original_args, result, before_hash, "", before.get("current_time"))
                    raise ValueError(f"{call.name} left an unreadable or non-JSON member world: {exc}") from exc
                audit.record(name, call.name, original_args, result, before_hash, after_hash, after.get("current_time"))
                if expect_refusal:
                    # 反例交给真实成员拒收，成功/写入都算失败，不能拿来证明正常交接。
                    audit.ledger[-1]["expected_refusal"] = True
                    return result
                audit.probe_terminal(manager, clients[name], audit.ledger[-1])
                if (duplicate_probe and not is_tool_error(result) and before_hash != after_hash
                        and any(name == contract["recipient"] and call.name == audit._tools(contract)[1]
                                for contract in contracts)):
                    # Probe before a second receipt/local write/clock change can
                    # remove the original accepting state. Never recurse twice.
                    call_tool(ToolCall(name=call.name, arguments=json.dumps(original_args)), duplicate_probe=False)
                    audit.ledger[-1]["duplicate_probe"] = True
                return result

            if regression_cases is not None:
                from src.gen.eco_gen.repair_evidence import execute_case
                from src.gen.env_gen.checks import _state_round_trip_problem
                report["regressions"] = []
                for case in regression_cases:
                    for name, client in clients.items():
                        manager.close_client(client)
                        manager.get_or_create_client(client, manager.default_world(name))
                    audit = HandoffAudit(contracts, audit.receiver_schemas)
                    report["ledger"] = audit.ledger
                    def execute():
                        blocked_before = len(report["blocked_attempts"])
                        def invoke(tool, args, expect_refusal=False):
                            return call_tool(ToolCall(name=tool, arguments=json.dumps(args)), expect_refusal=expect_refusal)
                        row = execute_case(case, invoke,
                            lambda: {name: manager.get_config(client) for name, client in clients.items()},
                            call_refusal=lambda tool, args: invoke(tool, args, True))
                        row["ledger"] = deepcopy(audit.ledger)
                        if spec.get("acceptance_cases"):
                            row["checks"] = audit.results()
                        row["native_errors"] = audit.errors()
                        row["blocked_attempts"] = report["blocked_attempts"][blocked_before:]
                        row["state_errors"] = {name: problem for name, client in clients.items()
                            if (problem := _state_round_trip_problem(manager, name, manager.get_config(client)))}
                        row["passed"] = (row["passed"] and not row["native_errors"] and not row["state_errors"]
                                         and not row["blocked_attempts"])
                        return row
                    report["regressions"].append(await settle_commit(execute))
                report.update(status="passed" if all(row["passed"] for row in report["regressions"]) else "defect",
                              checks=audit.results())
                return report

            if replay_events is not None:
                from src.gen.patch import same_json
                def replay():
                    last_clock = None
                    clock_events = {}
                    for event in replay_events:
                        if not isinstance(event, dict):
                            raise ValueError("Replay events must be objects")
                        if event.get("duplicate_probe"):
                            continue # The live controller inserts its own held-state probe.
                        tool, arguments = event["tool_name"], deepcopy(event["arguments"])
                        if tool == ECOSYSTEM_TIME_TOOL:
                            if arguments != last_clock:
                                last_clock = arguments
                                first = len(audit.ledger)
                                call_tool(ToolCall(name=tool, arguments=json.dumps(arguments)))
                                clock_events = {row["environment"]: row for row in audit.ledger[first:]}
                            actual = clock_events.get(event["environment"])
                            if (actual is None or actual["before_state_hash"] != event["before_state_hash"]
                                    or actual["after_state_hash"] != event["after_state_hash"]
                                    or not same_json(json_object(actual["result"]), json_object(event["result"]))):
                                raise ValueError("Replay diverged at shared-clock transition")
                            continue
                        name = member_tools.get(tool)
                        if (name != event["environment"] or sha256_json(manager.get_config(clients[name]), strict=True)
                                != event["before_state_hash"]):
                            raise ValueError("Replay diverged before " + tool)
                        first = len(audit.ledger)
                        result = call_tool(ToolCall(name=tool, arguments=json.dumps(arguments)),
                                           expect_refusal=event.get("expected_refusal") is True)
                        if (len(audit.ledger) == first or audit.ledger[first]["after_state_hash"] != event["after_state_hash"]
                                or not same_json(json_object(result), json_object(event["result"]))):
                            raise ValueError("Replay diverged at " + tool)
                try:
                    await settle_commit(replay)
                except (KeyError, TypeError, ValueError) as exc:
                    if errors := audit.errors():
                        fail("Replay exposed a native violation: " + "; ".join(errors), "defect")
                    else:
                        fail(str(exc), "replay_drift")
                    return report
                report["checks"] = audit.results()
                if errors := audit.errors():
                    fail("Replay reproduced a native violation: " + "; ".join(errors), "defect")
                elif report["checks"] and all(check["passed"] for check in report["checks"]):
                    report["status"] = "passed"
                    report["evidence_replayed"] = True
                    report["usage"] = {"requests": 0, "prompt_tokens": 0, "completion_tokens": 0}
                else:
                    fail("Replayed trajectory still needs native receipts/readback", "replay_incomplete")
                return report

            final_agent = self.handoff_agent.clone(instructions=ECOSYSTEM_HANDOFF_PROMPT)
            agent = self._bind_tools(final_agent, schemas, call_tool)
            session = self.context_manager.get_session(id=context.id, sub_id=sub_id)
            prompt = render_ecosystem(spec) + "\n\n# Member capabilities\n" + (
                catalog if catalog is not None else self._catalog(list(clients)))
            trajectory = [{"role": "user", "content": prompt}]
            shown = lambda result: shown_tool_result(result, 4000)
            limit = min(base.max_interaction_steps, max(40, 6 * len(contracts)))
            report["round_limit"] = limit
            self.logger.reset_run(context.id, sub_id, agent)
            started = True
            for step in range(limit):
                before_checks = audit.results()
                coverage_before_turn = bool(before_checks) and all(check["passed"] for check in before_checks)
                calls_before = (len(audit.ledger), len(report["blocked_attempts"]), len(report["clock_controls"]))
                output = await self._run_agent(agent, input=prompt, session=session, context=context,
                    max_turns=self.config.max_sdk_turns, shown_result=shown)
                parsed = await self.log(id=context.id, sub_id=sub_id, agent=agent, output=output, aggregate=True)
                prompt, stop_reason = self._handle_agent_output(trajectory, output,
                    parsed.get("reasoning_content", ""))
                report["rounds"] = step + 1
                report["summary"] = str(output.final_output or "")
                if blocked := _final_blocked_reason(output.final_output, parsed):
                    fail("Auditor reported a blocked workflow: " + blocked, "blocked")
                    break
                report["checks"] = audit.results()
                if errors := audit.errors():
                    fail("Observed native workflow violation: " + "; ".join(errors), "defect")
                    break
                complete = bool(report["checks"]) and all(check["passed"] for check in report["checks"])
                used_tools = self.tool_parser.is_tool_call_attempt(output) or calls_before != (
                    len(audit.ledger), len(report["blocked_attempts"]), len(report["clock_controls"]))
                if (coverage_before_turn and complete and not used_tools and stop_reason == "assistant_final"
                        and str(output.final_output or "").strip()):
                    break
                status = [{key: check.get(key) for key in (
                    "producer", "recipient", "passed", "fresh_receipts",
                    "completed_receipts", "required_receipts", "pending_receipts", "terminal_probes", "errors")}
                    for check in report["checks"]]
                progress = (f"Controller evidence, {limit - step - 1} rounds remain: "
                            + json.dumps(status, ensure_ascii=False)
                            + (". Coverage is complete. Review the latest results and finish any promised contrasts, "
                               "then give a concise final assessment without tool calls, or report a blocker."
                               if complete else ". Continue the linked workflow; prose PASS does not supply missing evidence."))
                if isinstance(prompt, list):
                    prompt = prompt + [{"role": "user", "content": progress}]
                else:
                    prompt = f"{prompt}\n\n{progress}" if prompt else progress
            else:
                if report["checks"] and all(check["passed"] for check in report["checks"]):
                    # The final tool round can complete the evidence. Its assessment
                    # gets one bounded, tool-free turn, just like the member Judge.
                    parsed = await self._finalize(trajectory, final_agent, prompt, session=session,
                        context=context, sub_id=sub_id, max_turns=self.config.max_sdk_turns, aggregate=True)
                    report["finalized_after_budget"] = True
                    report["summary"] = str(trajectory[-1].get("content") or "")
                    if blocked := _final_blocked_reason(report["summary"], parsed):
                        fail("Auditor reported a blocked workflow: " + blocked, "blocked")
                    elif (not report["summary"].strip()
                          or self.tool_parser.is_tool_call_attempt(report["summary"])):
                        fail(f"Joint handoff audit exhausted its {limit} tool rounds without a final assessment.")
                else:
                    fail(f"Joint handoff audit exhausted its {limit} tool rounds without complete evidence.")
            if not report["error"]:
                if report["source_hashes"] != await settle_commit(
                        lambda: {name: hashlib.sha256(Path(entry["path"]).read_bytes()).hexdigest()
                                 for name, entry in json.loads(base.environment_config_path.read_text()).items()
                                 if name in spec["environments"]}):
                    fail("Member source changed during the audit; its evidence cannot certify the new source.")
                else:
                    report["status"] = "passed"
            return report
        except (ContextOverflowError, MaxTurnsExceeded) as exc:
            fail(f"Joint audit exhausted its context or SDK turn budget: {type(exc).__name__}: {exc}")
            return report
        except BaseException as exc:
            fail(f"{type(exc).__name__}: {exc}")
            raise
        finally:
            try:
                if manager is not None:
                    manager.shutdown()
            finally:
                if started:
                    entries = getattr(self.logger, "logs", {}).get(context.id, {}).get(sub_id, [])
                    report["usage"] = deepcopy(entries[-1].get("usage")) if entries else None
                    self.logger.flush_run(context.id, sub_id)
                write_ecosystem_json(artifact, report)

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
            # Handoff ecosystems are usable only with current source hashes, as in ScenGen selection.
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
        # Loaded once: a long --count run must not pick up a config edited mid-run.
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
        edges = spec.get("handoffs", [])
        surface = (acceptance_interface(spec.get("acceptance_cases", []), spec["environments"], edges)
                   if not spec.get("workflow") else {})
        prefix = name.lower() + "_"
        operations = {tool.removeprefix(prefix): {"inputs": sorted(fields["inputs"]),
                      "returns": [json.loads(path) for path in sorted(fields["returns"])]}
                      for tool, fields in surface.items() if tool.startswith(prefix)}
        guidance = "\n\n".join(filter(None, (
            base.environment_guidance, self._guidance(), render_ecosystem(spec, member=name, surface=surface),
            f"Build ONLY the environment named {name}. Its exact responsibility is: "
            f"{spec['environments'][name]}. Do not implement or rename any other system.",
            ("Implement your steps in the shared workflow through public tools. An operator must be able "
             "to obtain the upstream business fact, identify the same case downstream and observe the effect. "
             "Choose local tool and argument names that suit this member; an operator may map public values."
             if spec.get("workflow") else ""),
            HANDOFF_BUILD_RULES if spec.get("handoffs") else "",
        )))
        research = research_report
        remaining = base.member_case_limit
        retry_feedback = ""
        for attempt in range(self.config.max_env_retries + 1):
            generator = None
            try:
                generator = EnvGen(replace(base, expected_name=name, environment_guidance=guidance + retry_feedback,
                    public_operations=operations, member_case_limit=remaining,
                    research_guidance="\n\n".join(filter(None, (
                        getattr(base, "research_guidance", None), spec.get("research_guidance", {}).get(name)))) or None,
                    expected_initial_time=spec.get("initial_time"),
                    handoff_contracts=tuple(h for h in spec.get("handoffs", [])
                                            if name in (h["producer"], h["recipient"]))))
                generator._request_gate = self._request_gate
                result = await generator.gen(research_report=research,
                    **({"offline_research": True} if research and offline_research else {}))
                if result != name:
                    reason = getattr(generator, "failure_reason", "") or "no reason recorded"
                    # 成员重建时带回最后一次实际未通过的审查，避免再次提交同一缺陷。
                    if reason.startswith("ended in state="):
                        retry_feedback = "\n\nPrevious build of this member ended without admission. Address its evidence:\n" + reason
                    raise RuntimeError(f"Requested {name}, EnvGen returned {result!r}: {reason}")
            except asyncio.CancelledError:
                row["attempts"].append({"attempt": attempt + 1, "error": "CancelledError"})
                raise
            except Exception as exc:
                row["attempts"].append({"attempt": attempt + 1, "error": f"{type(exc).__name__}: {exc}"})
                self.logger.logger.warning("Environment %s attempt %d failed: %s", name, attempt + 1, exc)
                # Admission may have committed before logging/cleanup failed.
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
                # 额度跟随这个成员，换一个构建尝试也不能重新领取。
                remaining -= getattr(generator, "member_cases_used", 0)
                if row["attempts"] and getattr(generator, "last_report", None):
                    row["attempts"][-1]["artifact"] = generator.last_report
                research = getattr(generator, "research_report", research)
                offline_research = getattr(generator, "offline_research", offline_research) if research else False
        return row

    @staticmethod
    def _original_material_violation(original, audit):
        """Attribute observed native contradictions, not incomplete coverage, to the saved promise."""
        edges = {(edge["producer"], edge["recipient"], *HandoffAudit._tools(edge))
                 for edge in original.get("handoffs", [])}
        endpoints = {tool for edge in original.get("handoffs", []) for tool in HandoffAudit._tools(edge)}
        for row in audit.get("checks", []) + audit.get("source_checks", []):
            identity = (row.get("producer"), row.get("recipient"), row.get("produce_tool"), row.get("receive_tool"))
            if identity in edges and (row.get("errors") or row.get("status") == "incompatible"):
                return True
        ledgers = [(audit.get("ledger", []), {})]
        ledgers += [(row.get("ledger", []), row.get("state_errors", {})) for row in audit.get("regressions", [])]
        for ledger, state_errors in ledgers:
            for event in ledger:
                if event.get("tool_name") not in endpoints:
                    continue
                before, after = event.get("before_state_hash"), event.get("after_state_hash")
                if (is_tool_crash(event.get("result"))
                        or (event.get("outcome") == "rejected" and before and after and before != after)
                        or (before and not after and "unreadable or non-JSON member world" in str(audit.get("error")))
                        or state_errors.get(event.get("environment"))):
                    return True
        return False


    async def _recover_handoffs(self, spec, base, folder, *, original=None,
                                snapshot=None, frozen=None, publish=True):
        """Freeze current bytes, replay useful evidence, and certify only that snapshot."""
        from src.gen.eco_gen.grade import _capture, _handoff_reports, _known_blockers, regression_requirements
        saved = load_ecosystems(self.config.ecosystem_config_path).get(spec["name"])
        if saved is None:
            declared = spec.get("acceptance_cases", [])
            proof = None
            if declared:
                proof = await self._operation(self.audit_handoffs, spec, base,
                    regression_cases=declared, report_path=folder / "regressions.json")
                if not regressions_passed(declared, proof):
                    return proof
            audit = await self._operation(self.audit_handoffs, spec, base, report_path=folder / "handoff.json")
            if proof is not None:
                if proof["source_hashes"] != audit.get("source_hashes"):
                    raise RuntimeError("Member sources changed between acceptance and joint validation.")
                audit["regression_audit"] = audit_reference(proof)
                write_ecosystem_json(Path(audit["artifact"]), audit)
            return audit
        with TemporaryDirectory(prefix="toolagent-native-audit-") as temporary:
            if snapshot is None:
                snapshot, frozen = await settle_commit(_capture, self, base, spec["name"], Path(temporary),
                                                       members=spec["environments"])
            if snapshot.spec != (original or spec):
                raise RuntimeError("stale_snapshot: ecosystem changed before handoff validation.")
            entries = json.loads(frozen.environment_config_path.read_text())
            hashes = {name: entry.get("code_sha256") for name, entry in entries.items() if entry}
            binding = {"source_hashes": hashes, "contract_hash": handoff_fingerprint(spec)}
            blockers = await settle_commit(_known_blockers, self, base, snapshot, binding)
            if original is not None:
                original_binding = {"source_hashes": {name: hashes.get(name) for name in original["environments"]},
                                    "contract_hash": handoff_fingerprint(original)}
                blockers += await settle_commit(_known_blockers, self, base, snapshot, original_binding)
            history = await settle_commit(regression_requirements, self, spec["name"])
            cases = required_cases(spec, history)
            regression = None
            if cases:
                regression = await self._operation(self.audit_handoffs, spec, frozen,
                    regression_cases=cases, report_path=folder / "regressions.json")
                covered = {path for case in history for path in case.get("blocker_artifacts", [])}
                if regressions_passed(cases, regression, source_hashes=hashes):
                    blockers = [row for row in blockers if row["artifact"] not in covered]
                elif original is None and spec.get("acceptance_cases"):
                    failed = [r["id"] for r in regression.get("regressions", []) if not r["passed"]]
                    regression["error"] = regression.get("error") or f"Required business cases failed: {failed}"
                    write_ecosystem_json(Path(regression["artifact"]), regression)
                    if publish:
                        await self._record_handoff_validation(spec, regression, snapshot=snapshot, base=base,
                                                              regression_cases=history)
                    return regression
            catalog = load_sketches_from_config(frozen.environment_config_path, frozen.sketch_folder,
                                               env_names=list(spec["environments"]))
            audited = None
            if original is None:
                paths = await settle_commit(_handoff_reports, self, base, spec["name"])
                for path in sorted(paths, key=lambda path: path.stat().st_mtime, reverse=True):
                    try:
                        old = json.loads(path.read_text())
                    except (OSError, ValueError):
                        continue
                    if native_handoff_passed(spec, old) and old.get("ledger"):
                        # Old bytes are evidence to replay, not a certificate for current sources.
                        audited = await self._operation(self.audit_handoffs, spec, frozen,
                            replay_events=old["ledger"], report_path=folder / "replay.json")
                        break
            if audited is None and regression and spec.get("acceptance_cases"):
                for row in regression.get("regressions", []):
                    candidate = {**audit_reference(regression), "checks": row.get("checks", [])}
                    if row.get("passed") and row.get("ledger") and native_handoff_passed(spec, candidate):
                        audited = await self._operation(self.audit_handoffs, spec, frozen,
                            replay_events=row["ledger"], report_path=folder / "replay.json")
                        break
            if (not native_handoff_passed(spec, audited)
                    and (audited is None or audited.get("status") not in {"defect", "invalid_sources"})):
                audited = await self._operation(self.audit_handoffs, spec, frozen,
                                                catalog=catalog, report_path=folder / "handoff.json")
            if regression is not None:
                audited["regression_audit"] = audit_reference(regression)
                if not regressions_passed(cases, regression, source_hashes=hashes):
                    if regression.get("status") == "defect":
                        audited.update(status="defect", error=audited.get("error") or "Published native recovery regressions failed.")
                    elif audited.get("status") not in {"defect", "invalid_sources"}:
                        audited.update(status="incomplete", error=audited.get("error") or "Published native recovery regressions are incomplete.")
            if blockers and audited.get("status") == "passed":
                audited.update(status="incomplete", error="Known native blockers still need recovery witnesses.",
                               known_blockers=blockers)
            audited["required_regressions"] = history
            write_ecosystem_json(Path(audited["artifact"]), audited)
            if publish and (original is None or native_handoff_passed(spec, audited)):
                await self._record_handoff_validation(spec, audited, snapshot=snapshot, base=base, regression_cases=history)
            elif original is not None and not native_handoff_passed(spec, audited):
                witness = audited if self._original_material_violation(original, audited) else regression
                if witness is not None and self._original_material_violation(original, witness):
                    await self._record_handoff_validation(spec, witness, snapshot=snapshot, base=base,
                                                          invalidated_spec=original, regression_cases=history)
            return audited


    async def _extend_environments(self, spec, original, reserved_members):
        """Reuse repair's private library and publish admitted additions as one group."""
        from src.gen.eco_gen.grade import _capture
        from src.gen.eco_gen.repair import RepairRefused, _candidate_files, _isolated, _publish
        from src.gen.env_gen.consumers import capture_consumers, validate_consumers
        base = self._env_config()
        recover_pending_publication(base.environment_config_path, base.tool_folder)
        identifier = uuid4().hex
        folder = operation_folder(self.config, "ecosystem", spec["name"], identifier)
        folder.mkdir(parents=True, exist_ok=True)
        report = {"ecosystem": spec["name"], "operation_id": identifier, "artifact": str(folder / "build.json"),
                  "contract_hash": handoff_fingerprint(spec), "published": False, "error": None,
                  "environments": [], "handoff_checks": []}
        write_ecosystem_json(folder / "spec.json", spec)
        if spec.get("workflow") or requires_joint_validation(spec):
            (folder / "interface.md").write_text((spec.get("workflow") or render_ecosystem(spec)) + "\n", encoding="utf-8")
        tasks = []
        try:
            baseline = folder / "baseline"
            baseline.mkdir()
            snapshot, frozen = await settle_commit(_capture, self, base, spec["name"], baseline,
                                                   members=spec["environments"])
            if snapshot.spec != original:
                raise RuntimeError("stale_snapshot: ecosystem changed during extension design.")
            isolated, config = await settle_commit(_isolated, self, base, snapshot, frozen, folder)
            missing = [name for name, entry in snapshot.entries.items() if entry is None]
            consumers = await settle_commit(capture_consumers, base, missing)
            report["existing"] = sorted(set(spec["environments"]) - set(missing))
            rows = {name: {"name": name, "admitted": False, "attempts": []} for name in missing}
            report["environments"] = list(rows.values())
            semaphore = asyncio.Semaphore(self.config.concurrency)

            async def build(name):
                async with semaphore:
                    try:
                        return await isolated._build_member(spec, rows[name])
                    finally:
                        write_ecosystem_json(Path(report["artifact"]), report)

            tasks = [asyncio.create_task(build(name)) for name in missing]
            await asyncio.gather(*tasks)
            if failures := [name for name, row in rows.items() if not row["admitted"]]:
                raise RuntimeError(f"Ecosystem system(s) failed or returned an unexpected name after retries: {failures}")
            validated = await settle_commit(_candidate_files, config)
            audited = None
            if not spec.get("workflow"):
                audited = await self._recover_handoffs(spec, base, folder, original=original,
                    snapshot=snapshot, frozen=config, publish=False)
                report["handoff_audit"] = audit_reference(audited)
                report["handoff_checks"] = [{key: value for key, value in check.items() if key != "witnesses"}
                                            for check in audited["checks"]]
                if not native_handoff_passed(spec, audited):
                    raise HandoffValidationError(spec["name"], report["handoff_audit"])
            entries = json.loads(config.environment_config_path.read_text())
            replacements = {name: {"source": Path(entries[name]["path"]).read_bytes(),
                "sketch": json.loads((config.sketch_folder / f"{name}.json").read_text()),
                "admission": json.loads((config.judge_folder / f"{name}.json").read_text())} for name in missing}
            consumer_result = await validate_consumers(self, consumers, replacements, folder / "consumers")
            if not consumer_result.get("passed"):
                raise RuntimeError(consumer_result.get("reason") or "Affected verified consumers did not pass")
            required_cases = audited["required_regressions"] if audited is not None else None
            await settle_commit(_publish, self, base, snapshot, config, spec, missing, report, required_cases or [], validated,
                consumers, consumer_result, audited, action="extension", reserved_members=reserved_members,
                existing_cases=required_cases)
            return report
        except BaseException as exc:
            report["error"] = f"{type(exc).__name__}: {exc}"
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
            if isinstance(exc, RepairRefused):
                raise RuntimeError(str(exc)) from exc
            raise
        finally:
            write_ecosystem_json(Path(report["artifact"]), report)


    async def build_environments(self, spec, *, original=None, reserved_members=()):
        """Build missing members with fresh EnvGen attempts; preserve the full ecosystem brief."""
        spec = self._spec(spec)
        if original is not None:
            return await self._extend_environments(spec, original, reserved_members)
        if spec.get("workflow"):
            document = self.config.interface_folder / f"{spec['name']}.md"
            if not document.is_file():
                # 注册表先落盘。若上次在导出 Markdown 前中断，续跑可恢复同一份文档。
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
        report = {"ecosystem": spec["name"], "existing": sorted(existing),
                  "environments": list(rows.values()), "error": None}
        operation_id = uuid4().hex
        report_path = operation_folder(self.config, "ecosystem", spec["name"], operation_id) / "build.json"
        report.update(artifact=str(report_path), operation_id=operation_id,
                      contract_hash=handoff_fingerprint(spec))
        write_ecosystem_json(report_path.parent / "spec.json", spec)
        if spec.get("workflow") or requires_joint_validation(spec):
            (report_path.parent / "interface.md").write_text((spec.get("workflow") or render_ecosystem(spec)) + "\n", encoding="utf-8")
        needs_audit = requires_joint_validation(spec)
        if needs_audit:
            if not missing:
                saved = load_ecosystems(self.config.ecosystem_config_path).get(spec["name"])
                if (saved and handoff_fingerprint(saved) == handoff_fingerprint(spec)
                        and spec["name"] in self._usable({spec["name"]: saved}, existing)):
                    report.update(handoff_checks=[], handoff_validation_reused=True)
                    write_ecosystem_json(report_path, report)
                    return report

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
            report["handoff_checks"] = []
            if needs_audit:
                audited = await self._recover_handoffs(spec, base, report_path.parent)
                report["handoff_audit"] = audit_reference(audited)
                report["handoff_checks"] = [{key: value for key, value in check.items() if key != "witnesses"}
                                            for check in audited["checks"]]
            if needs_audit and not native_handoff_passed(spec, audited):
                raise HandoffValidationError(spec["name"], report["handoff_audit"])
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
            admitted, errors = await asyncio.to_thread(self._admit)
            if existing is not None and (broken := set(existing["environments"]) & set(errors)):
                raise RuntimeError(f"Cannot extend an ecosystem with incompatible registered members: {sorted(broken)}")
            if errors: # A broken member stays out of new designs; it does not block them
                self.logger.logger.warning("Ecosystem design skips unloadable environments: %s", errors)
            reserved = {member for prior in registry.values() for member in prior["environments"]
                        if member not in admitted}
            args = (registry, admitted, name, sorted(set(errors) | reserved))
            spec = await self._operation(self.design, *args,
                **({"existing": existing} if existing else {"save_new": True}))
        self.logger.logger.info("Ecosystem %s: build missing members; resume with --ecosystem %s",
                                spec["name"], spec["name"])
        extension = existing is not None and spec != existing
        await self.build_environments(spec, **({"original": existing,
            "reserved_members": [member for member in spec["environments"] if member not in admitted]}
            if extension else {}))
        return spec

    @staticmethod
    def select(registry, admitted, *, max_envs, name, rng, source_hashes=None):
        """Sample a usable ecosystem by member count, then a uniform operator role."""
        choices = usable_ecosystems(registry, admitted, max_envs, source_hashes)
        if name is not None:
            if name not in choices:
                raise ValueError(
                    f"Ecosystem {name!r} is absent, exceeds max_ecosystem_envs, has unavailable members, or lacks a current review. "
                    "For a workflow ecosystem, build its members then run scripts/gen/run_ecogen.py --ecosystem NAME --grade. "
                    "For a legacy handoff ecosystem, run scripts/gen/run_ecogen.py --ecosystem NAME."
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
    receipt = saved.get("workflow_grade", {})
    if (receipt.get("contract_hash") == handoff_fingerprint(saved)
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
    _logger.info("Reusing ecosystem %s (%d environments); Design will assess extension",
                 spec["name"], len(spec["environments"]))
    prepared = await generator.gen(name=spec["name"])
    await _require_workflow_grade(generator, prepared, config.ecosystem_config_path)
    return prepared, sorted(set(prepared["environments"]) - set(spec["environments"]))
