"""Replay saved Review outputs offline without modifying the source evidence file."""
import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src.gen.query_gen.value_grounding import value_grounding_feedback
from src.utils.decorator import ModelOutputValidationError


def replay(data):
    results = []
    for index, review in enumerate(data["reviews"], 1):
        payload = json.loads(review["output"].split("<review>", 1)[1].split("</review>", 1)[0])
        invalid = []
        for item in payload["value_grounding"]:
            assertion = next(a for a in data["evidence"][item["check_id"]]["binding"]["assertions"]
                             if a["id"] == item["assertion_id"])
            sources = item["sources"]
            if (any(type(i) is not int or not 0 <= i < len(assertion["sources"]) for i in sources)
                    or item["classification"] in {"unique_derivation", "multiple_supported", "reasoning_disagreement"}
                    and not sources):
                invalid.append((item["check_id"], item["assertion_id"], item["row"], item["field"]))
        try:
            feedback = value_grounding_feedback(payload["value_grounding"], data["evidence"])
        except ModelOutputValidationError as exc:
            error = str(exc)
            results.append({"attempt": index, "invalid_citation_cells": len(invalid),
                            "format_valid": False, "error": error,
                            "all_invalid_cells_diagnosed": all(repr(cell) in error for cell in invalid)})
        else:
            results.append({"attempt": index, "invalid_citation_cells": len(invalid),
                            "format_valid": True, "feedback": feedback})
    return results


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", type=Path)
    args = parser.parse_args()
    print(json.dumps(replay(json.loads(args.input.read_text())), ensure_ascii=False, indent=2))
