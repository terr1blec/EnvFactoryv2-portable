"""Paths shared by environment and ecosystem diagnostics, separate from agent logs."""

from pathlib import Path
import re


def report_root(config):
    if getattr(config, "report_folder", None) is not None:
        return Path(config.report_folder)
    for field in ("tool_folder", "sketch_folder"):
        if getattr(config, field, None) is not None:
            return Path(getattr(config, field)).parent / "reports"
    return Path(config.log_folder) / "reports"


def operation_folder(config, domain, name, identifier):
    # Names may come from a failed model output; never let diagnostics escape root.
    for component in (domain, name, identifier):
        if not isinstance(component, str) or not re.fullmatch(r"[A-Za-z0-9_-]+", component):
            raise ValueError(f"Invalid artifact path component: {component!r}")
    return report_root(config) / domain / name / identifier


def audit_reference(report):
    """Keep evidence in handoff.json; callers persist just its scope and outcome."""
    return {key: report.get(key) for key in (
        "artifact", "status", "contract_hash", "source_hashes", "rounds", "round_limit", "error", "usage",
        "context_id", "log_folder")}


def evolution_artifact(relative):
    """Evolution must not cite its own diagnostics as independent task evidence."""
    parts = Path(relative).parts
    return "EnvEvo" in parts or (parts and parts[0] == "reports") or parts[:2] == ("logs", "environments")
