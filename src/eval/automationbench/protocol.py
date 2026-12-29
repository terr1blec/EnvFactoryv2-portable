"""Dependency-free pins shared by Slime, the isolated worker and setup."""

import os
from dataclasses import dataclass
from types import SimpleNamespace


@dataclass(frozen=True)
class Release:
    version: str
    revision: str
    expected_public_tasks: int
    dataset_label: str
    directory: str


RELEASES = {
    "1.5": Release("1.5", "e1d85becb7390225abee492e154712c9a2566098", 30, "automationbench_v1_5", "AutomationBench-1.5"),
    "1.0": Release("1.0", "4a8e1061254004d9dac807054eed33fad7d1ff14", 600, "automationbench", "AutomationBench"),
}
PUBLIC_DOMAINS = ("sales", "marketing", "operations", "support", "finance", "hr")
DEFAULT_MODE = "limited_zapier"
LIMITED_MODES = {DEFAULT_MODE, "limited_zapier_drive"}
TOOL_MODES = LIMITED_MODES | {"zapier", "api"}


def release_for(args) -> Release:
    version = os.environ.get("AB_VERSION") or getattr(args, "eval_automationbench_version", None)
    version = "1.5" if version is None else str(version)
    if version not in RELEASES:
        raise ValueError("eval_automationbench_version must be 1.5 or 1.0")
    return RELEASES[version]


def task_info(info: dict, mode: str) -> dict:
    tools = info.get("zapier_tools", [])
    drive = "google_drive_find_multiple_files"
    if mode == "limited_zapier_drive" and "google_sheets_get_spreadsheet_by_id" in tools and drive not in tools:
        return {**info, "zapier_tools": [*tools, drive]}
    return info


def install_conversion_guard(google_ads):
    """Bench_Eval e4eaa89: skip malformed values only for value comparisons."""
    original = google_ads.google_ads_conversion_sent

    def valid_conversions(conversions):
        for conv in conversions:
            try:
                if conv.conversion_value:
                    float(conv.conversion_value)
            except (TypeError, ValueError):
                continue
            yield conv

    @google_ads.AssertionRegistry.register("google_ads_conversion_sent")
    def guarded(world, assertion):
        if assertion.get("value") is not None:
            # Give the pinned matcher a filtered view, never mutate the world.
            ads = SimpleNamespace(conversions=valid_conversions(world.google_ads.conversions))
            world = SimpleNamespace(google_ads=ads)
        return original(world, assertion)

    # The negative and alias assertions also call this module global.
    google_ads.google_ads_conversion_sent = guarded


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(add_help=False)
    parser.add_argument("--version", choices=RELEASES)
    version = parser.parse_args().version or os.environ.get("AB_VERSION", "1.5")
    if version not in RELEASES:
        parser.error("AB_VERSION must be 1.5 or 1.0")
    release = RELEASES[version]
    print(release.version, release.revision, release.directory)
