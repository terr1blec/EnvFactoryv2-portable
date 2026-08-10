"""Build data/persona/persona.jsonl from Nemotron-Personas-USA parquet shards.

Each output line is one persona pool entry:
- "persona": composed text fed to ScenGen's PlanAgent — summary + professional persona
  + career goals + 2 seeded-random lifestyle facets + a demographics line. The facet
  sampling keeps entries varied without ballooning every entry to all 23 source fields.
- structured keys (uuid/sex/age/occupation/...) kept for stratified sampling and debugging.

Download shards first:
  curl -L -C - -o data/persona/nemotron_personas_usa.part0.parquet \
    "https://hf-mirror.com/datasets/nvidia/Nemotron-Personas-USA/resolve/main/data/train-00000-of-00011.parquet"

Requires pyarrow (system python3 has it; the toolagent env does not).
"""

import argparse
import json
import random
from pathlib import Path

import pyarrow.parquet as pq

LIFESTYLE_FACETS = [
    "sports_persona",
    "arts_persona",
    "travel_persona",
    "culinary_persona",
    "hobbies_and_interests",
    "cultural_background",
]

STRUCTURED_KEYS = [
    "uuid", "sex", "age", "marital_status", "education_level",
    "bachelors_field", "occupation", "city", "state", "country",
]


def _clean(value: object) -> str:
    return str(value or "").replace("_", " ").strip()


def compose_persona(row: dict, rng: random.Random) -> str:
    facets = [row[name] for name in rng.sample(LIFESTYLE_FACETS, 2) if row.get(name)]
    demographics = (
        f"Demographics: {row['age']}-year-old {_clean(row['sex']).lower()}, "
        f"{_clean(row['marital_status'])}, education: {_clean(row['education_level'])}, "
        f"occupation: {_clean(row['occupation'])}, located in {row['city']}, {row['state']}, {row['country']}."
    )
    blocks = [
        row.get("persona"),
        row.get("professional_persona"),
        row.get("career_goals_and_ambitions"),
        *facets,
        demographics,
    ]
    return "\n\n".join(str(block).strip() for block in blocks if block)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--shards", nargs="+", default=["data/persona/nemotron_personas_usa.part0.parquet"])
    parser.add_argument("--output-path", default="data/persona/persona.jsonl")
    parser.add_argument("--seed", type=int, default=0)
    parser.add_argument("--limit", type=int, default=0, help="Cap total personas; 0 keeps every row.")
    args = parser.parse_args()

    rng = random.Random(args.seed)
    output_path = Path(args.output_path)
    output_path.parent.mkdir(parents=True, exist_ok=True)

    written = 0
    with output_path.open("w", encoding="utf-8") as f:
        for shard in args.shards:
            for batch in pq.ParquetFile(shard).iter_batches(batch_size=2048):
                for row in batch.to_pylist():
                    entry = {"persona": compose_persona(row, rng)}
                    entry.update({key: row.get(key) for key in STRUCTURED_KEYS})
                    f.write(json.dumps(entry, ensure_ascii=False) + "\n")
                    written += 1
                    if args.limit and written >= args.limit:
                        break
                if args.limit and written >= args.limit:
                    break
            if args.limit and written >= args.limit:
                break

    print(f"Wrote {written} personas to {output_path}")


if __name__ == "__main__":
    main()
