"""Download and validate PersonaHub's short-persona split.

The source contains one JSON object per line with a single ``persona`` string.
Its concise role and preference descriptions are used as diversity seeds, not
as complete biographies or immutable scenario facts.

Source: https://huggingface.co/datasets/proj-persona/PersonaHub
License: CC-BY-NC-SA-4.0
"""

import argparse
import json
from pathlib import Path
from urllib.request import urlopen


DEFAULT_URL = (
    "https://huggingface.co/datasets/proj-persona/PersonaHub/"
    "resolve/main/persona.jsonl"
)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", default=DEFAULT_URL)
    parser.add_argument("--output-path", default="data/persona/persona.jsonl")
    parser.add_argument(
        "--limit",
        type=int,
        default=0,
        help="Cap total personas; 0 keeps all rows.",
    )
    parser.add_argument(
        "--max-chars",
        type=int,
        default=300,
        help="Discard unusually long entries so Plan receives short persona seeds.",
    )
    args = parser.parse_args()
    if args.limit < 0 or args.max_chars < 1:
        parser.error("--limit must be non-negative and --max-chars must be positive")

    output_path = Path(args.output_path)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    temporary_path = output_path.with_suffix(output_path.suffix + ".tmp")

    written = 0
    rejected = 0
    with urlopen(args.url, timeout=60) as response, temporary_path.open(
        "w", encoding="utf-8"
    ) as output:
        for raw_line in response:
            try:
                row = json.loads(raw_line)
            except (json.JSONDecodeError, UnicodeDecodeError):
                rejected += 1
                continue
            persona = row.get("persona") if isinstance(row, dict) else None
            if (
                not isinstance(persona, str)
                or not persona.strip()
                or len(persona.strip()) > args.max_chars
            ):
                rejected += 1
                continue
            output.write(
                json.dumps({"persona": persona.strip()}, ensure_ascii=False) + "\n"
            )
            written += 1
            if args.limit and written >= args.limit:
                break

    if not written:
        temporary_path.unlink(missing_ok=True)
        raise ValueError("PersonaHub download produced no valid persona rows.")
    temporary_path.replace(output_path)
    print(f"Wrote {written} short personas to {output_path}; rejected {rejected}.")


if __name__ == "__main__":
    main()
