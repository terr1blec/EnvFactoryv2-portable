"""JSON-lines RPC server for pinned AutomationBench tools and native assertions.

Run only through backend.py using the isolated Python 3.13+ environment. All
benchmark imports, credentials removal, and network restrictions stay here.
"""

from __future__ import annotations

import argparse
import copy
from contextlib import nullcontext
import hashlib
import inspect
import importlib.metadata
import json
import math
import os
from pathlib import Path
import random
import socket
import subprocess
import sys
import traceback
import uuid


if not __package__:  # python -I excludes the script directory.
    sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from src.eval.automationbench import protocol

PROTOCOL = {
    "schema": "toolagent.automationbench.v1",
    "offline": True,
    "chatgpt": "upstream_no_key_simulation",
    "assertions": "strict",
    "score": "task_completed_correctly",
    "state": "executed_terminal_world",
    "round_boundary": "model_round_limit_before_final_tool_batch",
    "grade_path": "native_world_before_serialization",
    "assertion_patch": "google_ads_conversion_value_e4eaa89",
}


class OfflineViolation(RuntimeError):
    pass


def _valid_unicode(value):
    """Join split surrogate pairs and replace lone ones, which tools and UTF-8 output cannot carry."""
    if isinstance(value, str):
        return value.encode("utf-16", "surrogatepass").decode("utf-16", "replace")
    if isinstance(value, list):
        return [_valid_unicode(item) for item in value]
    if isinstance(value, dict):
        return {_valid_unicode(key): _valid_unicode(item) for key, item in value.items()}
    return value


def _terminal_digest(terminal: dict) -> str:
    envelope = {key: value for key, value in terminal.items() if key != "terminal_sha256"}
    return hashlib.sha256(json.dumps(envelope, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()).hexdigest()


def _offline_guard(event: str, args: tuple) -> None:
    if event in {"socket.connect", "socket.connect_ex", "socket.getaddrinfo", "socket.gethostbyname", "socket.gethostbyaddr"}:
        raise OfflineViolation("AutomationBench evaluation has network access disabled")
    if event == "socket.__new__" and args[1] in (socket.AF_INET, socket.AF_INET6):
        raise OfflineViolation("AutomationBench evaluation cannot create network sockets")


def _no_children(event: str, args: tuple) -> None:
    if event in {"subprocess.Popen", "os.system", "os.posix_spawn", "os.fork", "os.forkpty"}:
        raise OfflineViolation("AutomationBench evaluation cannot launch child processes")


def _verify_checkout(root: Path, release: protocol.Release) -> None:
    if not (root / "automationbench" / "schema" / "world.py").is_file():
        raise RuntimeError(f"AutomationBench checkout not found: {root}")
    revision = subprocess.check_output(["git", "-C", str(root), "rev-parse", "HEAD"], text=True).strip()
    if revision != release.revision:
        raise RuntimeError(f"AutomationBench revision mismatch: expected {release.revision}, found {revision}")
    dirty = subprocess.check_output(["git", "-C", str(root), "status", "--porcelain", "--untracked-files=all"], text=True).strip()
    if dirty:
        raise RuntimeError("AutomationBench has source changes; use the clean pinned checkout")


def _prepare(root: Path, version: str) -> dict:
    if sys.version_info < (3, 13):
        raise RuntimeError("AutomationBench requires its isolated Python 3.13+ runtime")
    _verify_checkout(root, protocol.RELEASES[version])
    # This allowlist also applies when worker.py is invoked directly for a smoke
    # test, rather than through the parent's already sanitized subprocess env.
    keep = {"PATH", "HOME", "TMPDIR", "TEMP", "TMP", "LANG", "LC_ALL", "SYSTEMROOT"}
    for key in list(os.environ):
        if key not in keep:
            del os.environ[key]
    os.environ.update({
        "AUTOMATIONBENCH_STRICT_ASSERTIONS": "1",
        "HF_DATASETS_OFFLINE": "1",
        "HF_HUB_OFFLINE": "1",
        "HF_HUB_DISABLE_TELEMETRY": "1",
        "TOKENIZERS_PARALLELISM": "false",
        "PYTHONDONTWRITEBYTECODE": "1",
    })
    sys.dont_write_bytecode = True
    sys.addaudithook(_offline_guard)
    sys.path.insert(0, str(root))

    from automationbench.domains import get_domain_dataset
    from automationbench.rubric import partial_credit, task_completed_correctly
    from automationbench.runner import strip_none_values, compute_allowed_services
    from automationbench.schema.world import WorldState
    from automationbench.task_contract import task_contract_sha256
    from automationbench.tools.api import API_TOOLS
    from automationbench.tools import ALL_TOOLS
    from automationbench.rubric.assertions import google_ads
    protocol.install_conversion_guard(google_ads)
    if version == "1.5":
        # slack_find_user_by_id is already in ALL_TOOLS in 1.5.
        from automationbench.schema.clock import scenario_clock
        from automationbench.tools.api import fetch
        from automationbench.tools.api.impl.google_sheets import initialize_protected_rows
        fetch_tool_parameters = getattr(fetch, "fetch_tool_parameters", None)
    else:
        from automationbench.tools.zapier.slack.users import slack_find_user_by_id
        if not any(tool.__name__ == slack_find_user_by_id.__name__ for tool in ALL_TOOLS):
            ALL_TOOLS.append(slack_find_user_by_id)
    from automationbench.tools.zapier.meta import search_tools, execute_tool
    from verifiers.envs.stateful_tool_env import filter_signature
    from verifiers.utils.tool_utils import convert_func_to_tool_def
    if importlib.metadata.version("verifiers") != "0.2.1":
        raise RuntimeError("AutomationBench adapter requires verifiers==0.2.1 for fixed tool schemas")
    # Imports are complete. No tool can escape the network guard via a subprocess.
    sys.addaudithook(_no_children)
    return locals()


class Server:
    def __init__(self, runtime: dict) -> None:
        self.runtime = runtime
        self.catalog: dict[str, dict] = {}
        self.sessions: dict[str, dict] = {}
        self.schemas: list[dict] = []
        self.tools: dict = {}
        self._loaded = False

    def load(self, config: dict) -> dict:
        if self._loaded:
            raise RuntimeError("AutomationBench worker catalog is immutable after loading")
        mode = config["mode"]
        if mode not in protocol.TOOL_MODES:
            raise ValueError(f"Unsupported AutomationBench tool mode: {mode}")
        release = protocol.RELEASES[self.runtime["version"]]
        if config["version"] != release.version:
            raise ValueError("AutomationBench version does not match the worker checkout")
        self.mode = mode
        self.protocol = {**PROTOCOL, "tool_mode": mode, "version": release.version, "revision": release.revision}
        if release.version == "1.0":
            self.protocol["tool_registry_patch"] = "register_upstream_slack_find_user_by_id_v1"
        tools = (
            self.runtime["API_TOOLS"] if mode == "api"
            else [self.runtime["search_tools"], self.runtime["execute_tool"]] if mode == "zapier"
            else self.runtime["ALL_TOOLS"]
        )
        self.tools = {tool.__name__: tool for tool in tools}
        fetch_parameters = self.runtime.get("fetch_tool_parameters")
        for tool in tools:
            skipped = ["world"] if "world" in inspect.signature(tool).parameters else []
            definition = self.runtime["convert_func_to_tool_def"](self.runtime["filter_signature"](tool, skipped))
            parameters = definition.parameters
            if mode == "api" and definition.name == "api_fetch" and fetch_parameters is not None:
                # Like the runner's OAI schema, expose free-form JSON without strict mode.
                parameters = fetch_parameters(parameters)
            self.schemas.append({"type": "function", "function": {
                "name": definition.name,
                "description": definition.description,
                "parameters": parameters,
            }})
        selected: dict[str, list[dict]] = {}
        counts = {}
        for domain in config["domains"]:
            records = []
            dataset = self.runtime["get_domain_dataset"](domain)
            for row in dataset:
                info = row["info"]
                if isinstance(info, str):
                    info = json.loads(info)
                prompt = row["prompt"]
                example_id = row["example_id"]
                info = protocol.task_info(info, mode)
                task_name = info.get("task_name")
                if not isinstance(task_name, str) or not task_name:
                    raise ValueError(f"Missing AutomationBench task name: {domain}:{example_id}")
                task_key = f"{release.revision}:{domain}:{task_name}"
                contract = self.runtime["task_contract_sha256"](example_id=example_id, prompt=prompt, info=info)
                if task_key in self.catalog:
                    raise RuntimeError(f"Duplicate AutomationBench task identity: {task_key}")
                if mode in protocol.LIMITED_MODES:
                    unknown = set(info.get("zapier_tools", [])) - self.tools.keys()
                    if unknown:
                        raise ValueError(f"{task_key}: Unknown tools specified in task: {sorted(unknown)}")
                task = {
                    "task_key": task_key,
                    "example_id": example_id,
                    "domain": domain,
                    "task_name": task_name,
                    "task_contract_sha256": contract,
                    "protocol": copy.deepcopy(self.protocol),
                }
                self.catalog[task_key] = {"task": task, "info": info, "prompt": prompt}
                records.append({
                    "prompt": prompt,
                    "label": {"benchmark": "automationbench", "task_key": task_key, "task_contract_sha256": contract},
                    "metadata": {
                        "eval_name": "automationbench",
                        "eval_id": task_key,
                        "eval_domain": domain,
                        "eval_scored": domain != "simple",
                        "automationbench": task,
                    },
                })
            counts[domain] = len(records)
            domain_seed = hashlib.sha256(f"{config['seed']}:{domain}".encode()).digest()
            random.Random(domain_seed).shuffle(records)
            selected[domain] = records[:max(1, math.ceil(len(records) * config["ratio"]))]
        if set(protocol.PUBLIC_DOMAINS) <= counts.keys():
            expected = release.expected_public_tasks // len(protocol.PUBLIC_DOMAINS)
            if any(counts[d] != expected for d in protocol.PUBLIC_DOMAINS):
                raise RuntimeError(f"Expected {expected} public tasks per domain for {release.version}, found {counts}")
        # Interleave domains so eval_samples remains balanced instead of taking
        # the beginning of one domain. The full default includes every task.
        rows = []
        for index in range(max(map(len, selected.values()), default=0)):
            rows.extend(group[index] for group in selected.values() if index < len(group))
        if config["samples"] is not None:
            rows = rows[:config["samples"]]
        if not rows:
            raise RuntimeError("AutomationBench selection contains no tasks")
        self._loaded = True
        return {"rows": copy.deepcopy(rows), "available": counts, "protocol": copy.deepcopy(self.protocol)}

    def _record(self, task: dict) -> dict:
        record = self.catalog.get(task.get("task_key"))
        if record is None or task != record["task"]:
            raise RuntimeError("AutomationBench task contract or protocol does not match the pinned dataset")
        return record

    def create(self, task: dict) -> dict:
        record = self._record(task)
        info = copy.deepcopy(record["info"])
        normalize = self.runtime["strip_none_values"]
        initial = normalize(info.get("initial_state", {}))
        info["assertions"] = [normalize(assertion) for assertion in info.get("assertions", [])]
        # Pydantic can share nested containers; upstream likewise grades against a deep copy of the initial state.
        world = self.runtime["WorldState"](**copy.deepcopy(initial))
        if self.protocol["version"] == "1.5":
            self.runtime["initialize_protected_rows"](world, info["assertions"])
        world.meta.allowed_services = self.runtime["compute_allowed_services"](
            initial, info["assertions"], info.get("zapier_tools", []),
        )
        allowed = self.tools.keys()
        schemas = self.schemas
        if self.mode in protocol.LIMITED_MODES:
            allowed = set(info.get("zapier_tools", []))
            unknown = allowed - self.tools.keys()
            if unknown:
                raise ValueError(f"Unknown tools specified in task: {sorted(unknown)}")
            schemas = [schema for schema in self.schemas if schema["function"]["name"] in allowed]
        session = uuid.uuid4().hex
        self.sessions[session] = {
            "world": world, "task": copy.deepcopy(task), "initial": initial, "info": info,
            "executed_calls": 0, "allowed_tools": frozenset(allowed),
        }
        return {"session": session, "tool_schemas": schemas}

    def call(self, session: str, calls: list[dict], allowed_tools: list[str]) -> list[str]:
        state = self.sessions[session]
        # As in 1.5 env_response, bind one scenario timestamp for the whole batch.
        clock = nullcontext()
        if self.protocol.get("version") == "1.5":
            clock = self.runtime["scenario_clock"](state["world"].meta.current_time)
        with clock:
            return self._call_tools(state, calls, allowed_tools)

    def _call_tools(self, state: dict, calls: list[dict], allowed_tools: list[str]) -> list[str]:
        allowed = set(allowed_tools) & state["allowed_tools"] & self.tools.keys()
        results = []
        for call in calls:
            name = call.get("name")
            try:
                # StatefulToolEnv parses arguments before looking up the tool; \ud800-style escapes must not reach it.
                arguments = _valid_unicode(json.loads(call.get("arguments")))
                if not isinstance(arguments, dict):
                    raise ValueError(
                        f"Expected tool arguments to be a dict, got {type(arguments).__name__}: {arguments}"
                    )
                # Match upstream AutomationBenchEnv.update_tool_args: empty
                # objects represent missing optional arguments; retain 0/False.
                arguments = {key: value for key, value in arguments.items() if not (isinstance(value, dict) and not value)}
                if name not in allowed:
                    raise KeyError(name)
                tool = self.tools[name]
                signature = inspect.signature(tool)
                if "world" in signature.parameters:
                    arguments["world"] = state["world"]
                state["executed_calls"] += 1
                result = tool(**arguments)
                results.append(result if isinstance(result, str) else json.dumps(result, ensure_ascii=False))
            except OfflineViolation:
                raise
            except Exception as exc:
                # Tool/user input failures are observations, matching upstream
                # StatefulToolEnv. RPC, protocol, and rubric failures propagate.
                results.append(str(exc))
        return results

    def close(self, session: str) -> dict:
        state = self.sessions.pop(session)
        # Grade the actual native object, just as upstream does. Tools may
        # mutate a typed list in place without Pydantic revalidating its items;
        # reconstructing that world would add a new validation rule and turn a
        # legitimate model outcome into an evaluator error.
        grading_state = {"world": state["world"], "info": state["info"], "initial_state": state["initial"]}
        rubric_errors = []

        def score(function: str) -> float:
            # As verifiers' Rubric does, a raising reward function scores 0.0 and the task stays graded.
            try:
                return float(self.runtime[function](grading_state))
            except Exception as exc:
                rubric_errors.append(f"{function}: {type(exc).__name__}: {exc}")
                return 0.0

        partial = score("partial_credit")
        strict = score("task_completed_correctly")
        native_grade = {
            "score": strict,
            "success": strict,
            "partial_credit": partial,
            "graded": 1,
            "task_completed_correctly": strict,
            "assertion_results": grading_state.get("_assertion_results", []),
        }
        if rubric_errors:
            native_grade["rubric_errors"] = rubric_errors
        terminal = {
            "world": grading_state.get("_end_state") or state["world"].model_dump(mode="json"),
            "task_key": state["task"]["task_key"],
            "task_contract_sha256": state["task"]["task_contract_sha256"],
            "protocol": copy.deepcopy(self.protocol),
            "executed_calls": state["executed_calls"],
            "native_grade": native_grade,
        }
        terminal["terminal_sha256"] = _terminal_digest(terminal)
        return terminal

    def grade(self, task: dict, final_state: dict) -> dict:
        self._record(task)
        if (
            final_state.get("task_key") != task["task_key"]
            or final_state.get("task_contract_sha256") != task["task_contract_sha256"]
            or final_state.get("protocol") != self.protocol
            or not isinstance(final_state.get("world"), dict)
        ):
            raise RuntimeError("AutomationBench terminal state is missing or belongs to another task/protocol")
        if final_state.get("terminal_sha256") != _terminal_digest(final_state):
            raise RuntimeError("AutomationBench terminal world or native grade digest does not match")
        grade = final_state.get("native_grade")
        if not isinstance(grade, dict):
            raise RuntimeError("AutomationBench terminal state has no native grade")
        partial, strict = grade.get("partial_credit"), grade.get("score")
        if (
            not isinstance(partial, (int, float)) or not math.isfinite(partial) or not 0 <= partial <= 1
            or strict not in (0.0, 1.0) or strict != float(partial == 1.0)
            or grade.get("success") != strict or grade.get("task_completed_correctly") != strict
            or grade.get("graded") != 1 or not isinstance(grade.get("assertion_results"), list)
        ):
            raise RuntimeError("AutomationBench terminal state has an invalid native grade")
        # This envelope is host-owned rollout metadata, never model output.
        # The digest detects accidental changes to the state and its result;
        # it is not an authentication boundary against the training host.
        return copy.deepcopy(grade)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--version", choices=protocol.RELEASES, required=True)
    args = parser.parse_args()
    wire = sys.stdout
    # Library progress/debug output must never corrupt the JSON-lines channel.
    sys.stdout = sys.stderr
    server = Server(_prepare(args.root.resolve(), args.version))
    methods = {name: getattr(server, name) for name in ("load", "create", "call", "close", "grade")}
    for line in sys.stdin:
        request = {}
        try:
            request = json.loads(line)
            command = request.pop("command")
            request_id = request.pop("id")
            result = methods[command](**request)
            response = {"id": request_id, "ok": True, "result": result}
        except Exception as exc:
            traceback.print_exc(file=sys.stderr)
            response = {"id": request.get("id", locals().get("request_id")), "ok": False, "error": f"{type(exc).__name__}: {exc}"}
        wire.write(json.dumps(response, ensure_ascii=False) + "\n")
        wire.flush()


if __name__ == "__main__":
    main()
