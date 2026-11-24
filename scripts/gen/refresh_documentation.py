"""Refresh published documentation hashes offline; dry-run unless --write is set."""
import argparse
import importlib.util
import json
from pathlib import Path
import sys


ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("name", help="Published environment name")
    parser.add_argument("--baseline", required=True, help="Git revision of current publication evidence")
    parser.add_argument("--tests", required=True, help="Environment behavior tests in a repository tests/test_*.py file")
    parser.add_argument("--write", action="store_true", help="Commit refreshed metadata after passing checks")
    args = parser.parse_args()
    spec = importlib.util.spec_from_file_location(
        "documentation_revision", ROOT / "src/gen/env_gen/documentation_revision.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    try:
        result = module.refresh_documentation(ROOT, args.name, args.baseline, tests=args.tests, write=args.write)
    except (ValueError, KeyError, OSError, SyntaxError, TypeError) as exc:
        parser.exit(1, f"Documentation revision refused: {exc}\n")
    print(json.dumps(result, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
