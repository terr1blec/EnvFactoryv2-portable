"""Descriptive opening-world metrics. Warnings are not acceptance criteria."""
from collections import defaultdict
import re


def _base_id(identity):
    return re.sub(r"[#@]v?\d+$", "", str(identity))


def assess_world_difficulty(state: dict) -> dict:
    sizes = []
    statuses = set()
    primary_envs = defaultdict(set)
    referenced_envs = defaultdict(set)
    versioned = 0
    for env, world in sorted(state.items()):
        if not isinstance(world, dict):
            continue
        for _, collection in sorted(world.items()):
            if isinstance(collection, dict):
                entries = sorted(collection.items())
            elif isinstance(collection, list):
                entries = ((None, row) for row in collection if isinstance(row, dict))
            else:
                continue
            size = 0
            variants = defaultdict(set)
            histories = set()
            for key, value in entries:
                rows = value if isinstance(value, list) else [value]
                records = [row for row in rows if isinstance(row, dict)]
                size += len(records)
                for row in records:
                    versions = row.get("versions")
                    versions = [v for v in versions if isinstance(v, dict)] if isinstance(versions, list) else []
                    for snapshot in (row, *versions):
                        statuses.update(snapshot[k] for k in ("status", "state", "stage")
                                        if isinstance(snapshot.get(k), str))
                        for field, val in snapshot.items():
                            if isinstance(field, str) and field.endswith("_id") and isinstance(val, str) and val.strip():
                                referenced_envs[_base_id(val)].add(env)
                    for primary in (key, row.get("id"), row.get("record_id")):
                        if isinstance(primary, (str, int)) and str(primary).strip():
                            primary_envs[_base_id(primary)].add(env)
                    identity = key if key is not None else row.get("id", row.get("record_id"))
                    if not isinstance(identity, (str, int)):
                        continue
                    identity = str(identity)
                    base = _base_id(identity)
                    variants[base].add(identity)
                    if len(records) >= 2 or len(versions) >= 2:
                        histories.add(base)
            versioned += len(histories | {base for base, ids in variants.items() if len(ids) >= 2})
            sizes.append(size)
    total = sum(sizes)
    largest = max(sizes, default=0)
    shared = sum(len(envs | referenced_envs.get(base, set())) >= 2 for base, envs in primary_envs.items())
    warnings = []
    if total < 16:
        warnings.append("Fewer than 16 records.")
    if largest < 8:
        warnings.append("No collection has eight records.")
    if len(state) >= 2 and not shared:
        warnings.append("No entity IDs shared across environments.")
    return dict(env_count=len(state), total_records=total, max_collection_size=largest,
                collections_ge_8=sum(n >= 8 for n in sizes), versioned_entities=versioned,
                distinct_status_values=len(statuses), cross_env_shared_keys=shared,
                hard_tier_warnings=warnings)
