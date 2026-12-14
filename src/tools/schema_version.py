"""Persisted task schema contract; unmarked historical tasks remain legacy."""
from .tool_schema import LEGACY_SCHEMA_EXPORTER_VERSION, validate_schema_exporter_version


def task_schema_exporter_version(task) -> int:
    construction = (task.get("construction") if isinstance(task, dict) else task.construction) or {}
    return validate_schema_exporter_version(
        construction.get("schema_exporter_version", LEGACY_SCHEMA_EXPORTER_VERSION)
    )
