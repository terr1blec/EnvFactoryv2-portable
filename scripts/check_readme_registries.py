"""Check documented registry counts and example selection without models or GPUs.

Run from the repository root: python scripts/check_readme_registries.py
This loads local environment code; it does not run generation or native replay.
"""

from __future__ import annotations

import hashlib
import json
import random
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.gen import Gen
from src.gen.eco_gen import EcoGen
from src.gen.eco_gen.registry import load_ecosystems
from src.gen.env_gen import EnvGenConfig
from src.gen.scen_gen import ScenGenConfig
from src.tools.tool_manager import ToolManager


def check_profile(profile: str, suffix: str, example: str) -> None:
    config = Gen.load_config(EnvGenConfig, ROOT / f"configs/gen/env_gen{suffix}.yaml")
    environments = json.loads(config.environment_config_path.read_text(encoding="utf-8"))
    ecosystems = load_ecosystems(config.ecosystem_config_path)
    members = {member for spec in ecosystems.values() for member in spec["environments"]}
    missing = members - environments.keys()
    if missing:
        raise ValueError(f"{profile}: unregistered ecosystem members: {sorted(missing)}")
    print(f"{profile}: environments={len(environments)} ecosystems={len(ecosystems)} "
          f"unique_members={len(members)} standalone={len(environments.keys() - members)}")

    selected = {name: environments[name] for name in ecosystems[example]["environments"]}
    with tempfile.TemporaryDirectory(prefix="readme-registry-") as folder:
        path = Path(folder) / "environments.json"
        path.write_text(json.dumps(selected), encoding="utf-8")
        manager = ToolManager(str(path))
        try:
            unloaded = selected.keys() - set(manager.servers)
            if unloaded:
                raise ValueError(f"{profile}: example members failed to load: {sorted(unloaded)}")
            hashes = {name: hashlib.sha256(entry["source_code"]).hexdigest()
                      for name, entry in manager._servers.items()}
            spec, _ = EcoGen.select(
                ecosystems, manager.servers, max_envs=ScenGenConfig().max_ecosystem_envs,
                name=example, rng=random.Random(0), source_hashes=hashes,
            )
            print(f"{profile}: example={spec['name']} selected=yes "
                  f"loaded_members={len(selected)}/{len(selected)}")
        finally:
            manager.shutdown()


def main() -> None:
    if Path.cwd().resolve() != ROOT:
        raise SystemExit("Run this command from the repository root.")
    check_profile("canonical", "", "AirCapitalMRO")
    check_profile("xhy", "_xhy", "CarShare")
    print("PASS: local registry loading and example selection; no model calls or native replay.")


if __name__ == "__main__":
    main()
