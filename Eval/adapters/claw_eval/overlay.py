"""Publish the pinned claw_eval runtime overlay."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from lib.source import overlay


def refresh():
    return overlay("claw-eval", "claw_eval")


if __name__ == "__main__":
    print(refresh())
