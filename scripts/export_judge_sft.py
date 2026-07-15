#!/usr/bin/env python3
import argparse
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from src.data.judge_sft import export_judge_sft


def parse_args():
    parser = argparse.ArgumentParser(
        description="Export AgentJudgeTeacher trajectories as tool-use SFT JSONL.",
    )
    parser.add_argument("--raw-data-folder", default="data/queries_v1")
    parser.add_argument("--output-dir", default="data/sft/judge")
    parser.add_argument("--train-ratio", type=float, default=0.9)
    parser.add_argument("--shuffle", action="store_true")
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument(
        "--environment-config-path",
        default="configs/environment_config.json",
        help="Used to recover tool schemas from legacy samples without judge_config.",
    )
    return parser.parse_args()


def main():
    args = parse_args()
    stats = export_judge_sft(
        args.raw_data_folder,
        args.output_dir,
        train_ratio=args.train_ratio,
        shuffle=args.shuffle,
        seed=args.seed,
        environment_config_path=args.environment_config_path,
    )
    print(json.dumps(stats, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
