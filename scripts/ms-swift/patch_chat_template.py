"""Check or patch an explicitly selected model chat_template.jinja file.

Usage: python -m scripts.ms-swift.patch_chat_template /path/to/chat_template.jinja --write
Defaults to a read-only check. The training plugin patches the tokenizer in
memory; this command persists the same correction for an external serving model.
"""
import argparse
from pathlib import Path

from src.utils.qwen_tool_serialization import canonicalize_chat_template


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("template", type=Path)
    parser.add_argument("--write", action="store_true", help="Persist the corrected template")
    args = parser.parse_args(argv)
    path = args.template.resolve(strict=True)
    if not path.is_file() or path.suffix != ".jinja":
        parser.error("Select an existing .jinja file, not a directory or tokenizer config")
    text = path.read_text(encoding="utf-8")
    fixed = canonicalize_chat_template(text)
    if fixed == text:
        print(f"No known legacy Qwen scalar expression found (or already fixed): {path}")
        return 0
    if not args.write:
        print(f"Legacy Qwen null/bool rendering found; rerun with --write: {path}")
        return 1
    path.write_text(fixed, encoding="utf-8")
    print(f"Patched Qwen null/bool rendering: {path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
