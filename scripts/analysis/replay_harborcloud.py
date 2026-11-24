"""Replay diagnostic HarborCloud cases through native tools without constructing agents."""

import argparse
import asyncio
from copy import deepcopy
import hashlib
import json
import os
from pathlib import Path
import socket
import sys
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[2]
MEMBERS = ("HarborDesk", "Shipyard", "Watchtower", "Covenant", "Ledgerline")


def no_network(*args, **kwargs):
    raise RuntimeError("Offline HarborCloud replay forbids network and model execution")


def original_scope(root):
    blocks, proofs = {}, {}
    registry = json.loads((root / "configs/environment_config.json").read_text())
    for name in MEMBERS:
        judge_path = root / "envs_new/judges" / f"{name}.json"
        judge = json.loads(judge_path.read_text())
        scenarios = judge.get("scenarios", [])
        for index, scenario in enumerate(scenarios):
            trajectory = scenario.get("trajectory", [])
            if not trajectory:
                continue
            text = trajectory[0].get("content", "")
            if "Ecosystem: HarborCloud" not in text or "\nBuild ONLY" not in text:
                raise ValueError(f"{name} available Judge trajectory lacks the original shared scope")
            blocks[f"{name}/scenarios/{index}"] = text[
                text.index("Ecosystem: HarborCloud"):text.index("\nBuild ONLY")].strip()
        entry = registry[name]
        source_path = Path(entry["path"])
        if not source_path.is_absolute():
            source_path = root / source_path
        digest = hashlib.sha256(source_path.read_bytes()).hexdigest()
        if digest != entry["code_sha256"] or digest != judge["code_sha256"]:
            raise ValueError(f"{name} source differs from its registered or saved Judge hash")
        if not any(scenario.get("decision") is True and scenario.get("code_hash") == digest
                   and scenario.get("tool_ledger") for scenario in scenarios):
            raise ValueError(f"{name} lacks a passing current source-bound Judge with native evidence")
        proofs[name] = {"source": str(source_path), "sha256": digest, "judge": str(judge_path),
                        "judge_scope_available": any(key.startswith(name + "/") for key in blocks)}
    ecosystem_path = root / "configs/ecosystem_config.json"
    registered = json.loads(ecosystem_path.read_text()).get("HarborCloud")
    saved_blocks = dict(blocks)
    if registered is not None:
        blocks["configs/ecosystem_config.json/HarborCloud/facts"] = registered["facts"]
    if not blocks or len(set(blocks.values())) != 1:
        raise ValueError("Available original shared scopes and registered HarborCloud facts disagree or are missing")
    block = next(iter(blocks.values()))
    handoffs = json.loads(next(line.split(": ", 1)[1] for line in block.splitlines()
                              if line.startswith("Shared handoff contracts ")))
    if registered is not None:
        keys = ("producer", "recipient", "produce_tool", "receive_tool", "payload_path", "payload")
        registered_handoffs = [{key: edge[key] for key in keys} for edge in registered["handoffs"]]
        if registered_handoffs != handoffs:
            raise ValueError("Registered HarborCloud handoffs disagree with the original six-field contracts")
    for proof in proofs.values():
        proof.update(shared_scope_sha256=hashlib.sha256(block.encode()).hexdigest(),
                     scope_sources=list(blocks), saved_original_scope_sources=list(saved_blocks),
                     scope_binding="registered facts and original handoffs" if registered is not None
                     else "available saved original Judge scopes")
    return block, handoffs, proofs


def candidate_spec(block, handoffs, cases):
    roles = dict(line[2:].split(": ", 1) for line in block.splitlines() if line.startswith("- "))
    keywords = next(line.removeprefix("Keywords: ").split(", ") for line in block.splitlines()
                    if line.startswith("Keywords: "))
    spec = {"name": "HarborCloud", "description": block.splitlines()[1],
            "environments": roles, "keywords": keywords,
            "initial_time": next(line.removeprefix("Shared initial_time: ").split(". Every", 1)[0]
                                 for line in block.splitlines() if line.startswith("Shared initial_time: ")),
            "facts": block, "handoffs": deepcopy(handoffs), "acceptance_cases": cases}
    return spec


def publication_hashes(root):
    paths = [root / "configs/environment_config.json", root / "configs/ecosystem_config.json",
             root / "envs_new/publication_manifest.json",
             *(root / "envs_new/verification").rglob("*")]
    return {str(path.relative_to(root)): hashlib.sha256(path.read_bytes()).hexdigest()
            for path in paths if path.is_file()}


def output_folder(path):
    output = path.resolve()
    forbidden = (ROOT, Path("/Users/terr1ble/Code/ToolAgent").resolve())
    if output.parent == output or any(output == root or root in output.parents for root in forbidden):
        raise ValueError("Output must be outside the repository and explicitly forbidden checkout")
    names = ("original-shared-scope.txt", "candidate-spec.DO-NOT-REGISTER.json",
             "diagnostic-spec.NOT-REGISTRABLE.json", "source-proof.json", "native-report.json", "summary.json")
    if any((output / name).is_symlink() for name in names):
        raise ValueError("Output artifacts must not be symlinks")
    if any((output / name).exists() for name in names):
        raise ValueError("Output artifacts already exist; choose a fresh output folder")
    return output


async def run(args):
    if Path.cwd().resolve() != ROOT:
        raise ValueError("Run the replay from the repository root")
    attempts = {"network": 0, "model": 0}

    def block_network(*args, **kwargs):
        attempts["network"] += 1
        no_network()

    def block_model(*args, **kwargs):
        attempts["model"] += 1
        no_network()

    socket.create_connection = block_network
    socket.socket.connect = block_network
    socket.socket.connect_ex = block_network
    socket.getaddrinfo = block_network
    socket.socket.sendto = block_network
    from src.gen.eco_gen import EcoGen
    from src.gen.eco_gen.repair_evidence import case_spec, validate_case_routes
    from src.gen.eco_gen.registry import handoff_fingerprint, validate_ecosystem

    root = ROOT
    output = output_folder(args.output_folder)
    cases = json.loads(args.cases.read_text())
    for case in cases:
        case_spec(case, members=MEMBERS)
    block, handoffs, proofs = original_scope(root)
    candidate = candidate_spec(block, handoffs, cases)
    validate_ecosystem(candidate)
    validate_case_routes(cases, handoffs)
    spec = candidate
    before = publication_hashes(root)
    output.mkdir(parents=True, exist_ok=True)
    (output / "original-shared-scope.txt").write_text(block + "\n")
    (output / "candidate-spec.DO-NOT-REGISTER.json").write_text(json.dumps(candidate, indent=2) + "\n")
    (output / "source-proof.json").write_text(json.dumps(proofs, indent=2) + "\n")
    generator = object.__new__(EcoGen)
    generator.config = SimpleNamespace(log_folder=output)
    generator.handoff_agent = SimpleNamespace(name="offline-no-agent")
    generator._run_stage = block_model
    generator._run_agent = block_model
    base = SimpleNamespace(environment_config_path=root / "configs/environment_config.json",
                           judge_folder=root / "envs_new/judges")
    report = await generator.audit_handoffs(SimpleNamespace(id="offline-harborcloud"), spec, base,
                                             report_path=output / "native-report.json", regression_cases=cases)
    rows = report.get("regressions", [])
    coverage = []
    for index, edge in enumerate(handoffs):
        checks = [row["checks"][index] for row in rows if len(row.get("checks", [])) > index]
        coverage.append({"producer": edge["producer"], "recipient": edge["recipient"],
                         "receive_tool": edge["receive_tool"],
                         "fresh_receipts": sum(c["fresh_receipts"] for c in checks),
                         "completed_receipts": sum(c["completed_receipts"] for c in checks),
                         "terminal_probes": sum(len(c.get("terminal_probes", [])) for c in checks),
                         "native_gate_passed_in_cases": [row["id"] for row in rows if len(row.get("checks", [])) > index and row["checks"][index]["passed"]],
                         "errors": sorted({error for c in checks for error in c["errors"]})})
    source_checks = report.get("source_checks", [])
    source_conflicts = [check for check in source_checks if check.get("status") not in {"compatible", "needs_evidence"}]
    status = "invalid_sources" if source_conflicts and report["status"] == "passed" else report["status"]
    after = publication_hashes(root)
    unchanged = before == after
    registered = "HarborCloud" in json.loads((root / "configs/ecosystem_config.json").read_text())
    summary = {"diagnostic_only": True, "registered": registered,
               "model_requests": 0 if not any(attempts.values()) else None,
               "blocked_execution_attempts": attempts, "publication_unchanged": unchanged,
               "publication_hashes_before": before, "publication_hashes_after": after,
               "candidate_contract_hash": handoff_fingerprint(candidate),
               "missing_coverage": ["Exhaustive engineering status combinations", "PARTIAL credit and amount-changing decision corrections", "Incident reopening", "Wrong-identity replacement business IDs", "Task-generation quality and training benefit"],
               "status": status, "native_regression_status": report["status"],
               "source_checks": source_checks, "cases": [{k: row[k] for k in ("id", "passed", "assertions", "observed", "native_errors", "unresolved_calls", "state_errors")} for row in rows],
               "coverage": coverage, "source_hashes": report["source_hashes"],
               "warning": "This command replays cases only. Formal admission requires guarded publication and a complete strict native replay."}
    (output / "summary.json").write_text(json.dumps(summary, indent=2) + "\n")
    print(json.dumps(summary, indent=2))
    if not unchanged or any(attempts.values()):
        return 2
    if status == "passed" and all(c["native_gate_passed_in_cases"] for c in coverage):
        return 0
    return 1 if status in {"defect", "invalid_sources"} else 2


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-folder", type=Path, default=Path("/tmp/harborcloud-offline-evidence"))
    parser.add_argument("--cases", type=Path, default=ROOT / "tests/fixtures/harborcloud/cases.json")
    args = parser.parse_args()
    os.environ["PYTHON_DOTENV_DISABLED"] = "1"
    os.environ["LITELLM_LOCAL_MODEL_COST_MAP"] = "True"
    os.environ["HF_HUB_OFFLINE"] = "1"
    sys.path.insert(0, str(ROOT))
    try:
        return asyncio.run(run(args))
    except (OSError, ValueError, RuntimeError) as problem:
        print(str(problem), file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
