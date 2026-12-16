"""Run the opt-in 0-null checks with no change to other Swift exports."""

import sys
from pathlib import Path

from scripts.sft.v12.native import run

if __name__ == "__main__":
    run(Path(sys.argv[1]), sys.argv[2], list(map(Path, sys.argv[3:])), opt1=True)
