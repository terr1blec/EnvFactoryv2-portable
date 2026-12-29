"""Invocation shared with isolated benchmark workers. Contains only public parameters."""
import json
import os
from pathlib import Path


def job():
    return json.loads(os.environ["BENCH_JOB"])


def source():
    return Path(os.environ["BENCH_SOURCE"])


def output():
    return Path(job()["run_dir"])
