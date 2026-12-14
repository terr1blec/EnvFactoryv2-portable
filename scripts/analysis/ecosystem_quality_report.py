"""Report member registration, current handoff receipts and source-bound rubric grades."""
import argparse
import hashlib
import json
from pathlib import Path
import sys
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from src.gen.eco_gen.grade import grade_inputs, matching_grades
from src.gen.eco_gen.registry import load_ecosystems, usable_ecosystems


def quality_rows(ecosystems, environments, library, *, interface_folder=None):
    config = SimpleNamespace(report_folder=library / "reports")
    interface_folder = library / "interface" if interface_folder is None else Path(interface_folder)
    rows = []
    for name, spec in ecosystems.items():
        entries = {m: environments.get(m) for m in spec["environments"]}
        snapshot = grade_inputs(spec, entries, library / "sketches", library / "judges",
                                library / "research", source_root=library.parent, interface_folder=interface_folder)
        hashes = {}
        for member, entry in entries.items():
            if entry is not None:
                source = snapshot.read(library.parent / entry["path"])
                if source is not None:
                    digest = hashlib.sha256(source).hexdigest()
                    if digest == entry.get("code_sha256"):
                        hashes[member] = digest
        ready = usable_ecosystems({name: spec}, list(hashes), len(entries), hashes)
        handoff = ("passed" if ready else "pending") if spec.get("handoffs") else "not required"
        latest = next(matching_grades(config, spec, snapshot.grade_key()), None)
        rows.append((name, sum(entry is not None for entry in entries.values()), len(entries),
                     handoff, latest[1]["status"] if latest else "unassessed"))
    return rows


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--ecosystem-config", type=Path, default=ROOT / "configs/ecosystem_config.json")
    parser.add_argument("--environment-config", type=Path, default=ROOT / "configs/environment_config.json")
    parser.add_argument("--envs-path", "--envs-new-path", dest="envs_path", type=Path, default=ROOT / "envs_verified")
    parser.add_argument("--interface-folder", type=Path, default=ROOT / "envs_verified/interface",
                        help="Published workflow guides; use the same folder as EcoGen.")
    parser.add_argument("--output", type=Path, default=ROOT / "reports/ecosystem_quality_report.md")
    args = parser.parse_args()
    rows = quality_rows(load_ecosystems(args.ecosystem_config), json.loads(args.environment_config.read_bytes()),
                        args.envs_path.resolve(), interface_folder=args.interface_folder.resolve())
    lines = ["# Ecosystem quality", "", "| Ecosystem | Registered / planned | Handoffs | Current grade |",
             "|---|---:|---|---|"]
    lines.extend(f"| {name} | {count}/{planned} | {handoff} | {grade} |"
                 for name, count, planned, handoff, grade in rows)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text("\n".join(lines) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
