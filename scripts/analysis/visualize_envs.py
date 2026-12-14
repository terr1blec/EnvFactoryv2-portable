"""Generate the environment PCA atlas, or keep it open while data changes."""

from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from src.analysis.visualize_envs import main


if __name__ == "__main__":
    main()
