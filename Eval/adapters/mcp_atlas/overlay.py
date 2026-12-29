"""Publish the pinned mcp_atlas runtime overlay."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from lib.source import overlay


def refresh():
    return overlay("mcp-atlas", "mcp_atlas")


if __name__ == "__main__":
    print(refresh())
