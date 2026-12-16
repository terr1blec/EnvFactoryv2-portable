#!/usr/bin/env bash
# Set up pinned Claw-Eval (commit 5680b8b11ff2ee5dd2b07b89086a29a5c5c984d7) with group Bench_Eval
# protocol alignment patch (commit cbee656), pinned HuggingFace fixtures, and Docker/Apptainer sandbox.
set -euo pipefail
export PS1="${PS1:-}"

PROJECT_DIR=${PROJECT_DIR:-$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)}
CLAW_EVAL_ROOT=${CLAW_EVAL_ROOT:-$(dirname "$PROJECT_DIR")/claw-eval}
CLAW_EVAL_REPO=${CLAW_EVAL_REPO:-https://github.com/claw-eval/claw-eval.git}
CLAW_EVAL_COMMIT="5680b8b11ff2ee5dd2b07b89086a29a5c5c984d7"
CLAW_FIXTURES_REVISION=${CLAW_FIXTURES_REVISION:-ca978fd82edb77d52f26f4ccf3f9684a8df84341}
CLAW_PYTHON_BIN=${CLAW_PYTHON_BIN:-$(command -v python3)}
VENV_DIR=${VENV_DIR:-$CLAW_EVAL_ROOT/.venv}
PATCH_FILE="$PROJECT_DIR/scripts/eval/claw_eval_hpc4.patch"

FORCE_RESET_CLAW=${FORCE_RESET_CLAW:-0}
SKIP_FIXTURES=${SKIP_FIXTURES:-0}
SKIP_DOCKER_BUILD=${SKIP_DOCKER_BUILD:-0}
SANDBOX_RUNTIME=${SANDBOX_RUNTIME:-docker}
DOCKER_REGISTRY=${DOCKER_REGISTRY:-docker.io}
DOCKER_IMAGE=${DOCKER_IMAGE:-claw-eval-agent:latest}
MANAGED_MARKER="$CLAW_EVAL_ROOT/.portable_setup_managed"

"$CLAW_PYTHON_BIN" -c '
import sys
assert sys.version_info >= (3, 11), f"claw-eval requires Python >=3.11, got {sys.version}"
'

if [[ ! -d "$CLAW_EVAL_ROOT/.git" ]]; then
    if [[ -e "$CLAW_EVAL_ROOT" && -n "$(ls -A "$CLAW_EVAL_ROOT" 2>/dev/null || true)" ]]; then
        echo "ERROR: $CLAW_EVAL_ROOT exists and is not an empty or git directory." >&2
        exit 2
    fi
    mkdir -p "$(dirname "$CLAW_EVAL_ROOT")"
    git clone "$CLAW_EVAL_REPO" "$CLAW_EVAL_ROOT"
    touch "$MANAGED_MARKER"
elif [[ ! -f "$MANAGED_MARKER" && "$FORCE_RESET_CLAW" != "1" ]]; then
    # Protect developer checkouts from destructive reset.
    if [[ -n "$(git -C "$CLAW_EVAL_ROOT" status --porcelain)" ]]; then
        echo "ERROR: Refusing to reset unmanaged dirty checkout at $CLAW_EVAL_ROOT." >&2
        echo "       Pass a fresh CLAW_EVAL_ROOT or set FORCE_RESET_CLAW=1 to overwrite." >&2
        exit 2
    fi
    touch "$MANAGED_MARKER"
fi

git -C "$CLAW_EVAL_ROOT" fetch origin >/dev/null 2>&1 || true
git -C "$CLAW_EVAL_ROOT" checkout --force --detach "$CLAW_EVAL_COMMIT"
git -C "$CLAW_EVAL_ROOT" checkout -- .
rm -f "$CLAW_EVAL_ROOT/src/claw_eval/context_failure.py"

ACTUAL_COMMIT=$(git -C "$CLAW_EVAL_ROOT" rev-parse HEAD)
if [[ "$ACTUAL_COMMIT" != "$CLAW_EVAL_COMMIT" ]]; then
    echo "ERROR: Expected claw-eval commit $CLAW_EVAL_COMMIT, got $ACTUAL_COMMIT" >&2
    exit 1
fi

if [[ ! -x "$VENV_DIR/bin/python" ]]; then
    "$CLAW_PYTHON_BIN" -m venv "$VENV_DIR"
fi

"$VENV_DIR/bin/pip" install --upgrade pip setuptools wheel
"$VENV_DIR/bin/pip" install -e "$CLAW_EVAL_ROOT[mock,sandbox]" pillow huggingface_hub hf_transfer

# Extract pinned fixtures BEFORE applying patches so archive files can never overwrite patched graders.
FIXTURES_MARKER="$CLAW_EVAL_ROOT/.fixtures_extracted_${CLAW_FIXTURES_REVISION}"
if [[ "$SKIP_FIXTURES" != "1" && ! -f "$FIXTURES_MARKER" ]]; then
    echo "=== Downloading pinned Claw-Eval fixtures (rev=$CLAW_FIXTURES_REVISION, ~2.88 GB) ==="
    HF_HUB_ENABLE_HF_TRANSFER=1 "$VENV_DIR/bin/python" - "$CLAW_EVAL_ROOT" "$CLAW_FIXTURES_REVISION" <<'PY'
from pathlib import Path
import shutil
import sys
import tarfile
from huggingface_hub import hf_hub_download

root = Path(sys.argv[1])
revision = sys.argv[2]
archive_path = hf_hub_download(
    repo_id="claw-eval/Claw-Eval",
    repo_type="dataset",
    filename="data/fixtures.tar.gz",
    revision=revision,
)
print(f"Downloaded fixtures archive: {archive_path}", flush=True)

with tarfile.open(archive_path, "r:gz") as tf:
    names = [m.name.lstrip("./") for m in tf.getmembers() if m.name and m.name != "."]
    top_dirs = {n.split("/", 1)[0] for n in names if "/" in n}
    print(f"Archive top-level directories: {sorted(top_dirs)}", flush=True)
    if top_dirs == {"tasks"} or "tasks" in top_dirs:
        tf.extractall(path=root)
    elif top_dirs == {"fixtures"}:
        stage = root / ".fixtures_stage"
        if stage.exists():
            shutil.rmtree(stage)
        stage.mkdir(parents=True)
        tf.extractall(path=stage)
        src_tasks = stage / "fixtures/tasks"
        if src_tasks.is_dir():
            shutil.copytree(src_tasks, root / "tasks", dirs_exist_ok=True)
        else:
            shutil.copytree(stage / "fixtures", root, dirs_exist_ok=True)
        shutil.rmtree(stage)
    else:
        tf.extractall(path=root / "tasks")

(root / f".fixtures_extracted_{revision}").write_text(str(archive_path) + "\n")
print("Fixtures extracted OK", flush=True)
PY
else
    echo "=== Skipping fixtures download (already extracted for rev=$CLAW_FIXTURES_REVISION or SKIP_FIXTURES=1) ==="
fi

# Restore all git-tracked files (e.g. tasks/T001zh_email_triage/grader.py) before applying patch
# so fixtures extraction cannot silently clobber tracked code or cause patch conflicts.
git -C "$CLAW_EVAL_ROOT" checkout -- .

echo "=== Applying Bench_Eval protocol alignment patch ($PATCH_FILE) ==="
git -C "$CLAW_EVAL_ROOT" apply --check "$PATCH_FILE"
git -C "$CLAW_EVAL_ROOT" apply "$PATCH_FILE"

echo "=== Applying portable SGLang + judge-gateway + strict-retry compatibility layer ==="
"$VENV_DIR/bin/python" - "$CLAW_EVAL_ROOT" <<'PY'
from pathlib import Path
import py_compile
import sys

root = Path(sys.argv[1])

# 1. Extend context_failure.py to recognize BOTH vLLM and SGLang 400 context-overflow messages.
ctx_file = root / "src/claw_eval/context_failure.py"
ctx_file.write_text(
'''"""Recognize a candidate's terminal failure to fit the configured native service context."""
from datetime import datetime
import os

_SINGLE_CONTROLLER = datetime.fromisoformat("2026-11-30T04:08:00+08:00")


def task_with_context_failure(start, end):
    if not start or not end or start.get("trace_id") != end.get("trace_id"):
        return None
    if datetime.fromisoformat(start["timestamp"]) < _SINGLE_CONTROLLER:
        return None
    context = os.environ.get("CLAW_CONTEXT_LIMIT", "122880")
    for reason in end.get("failure_modes", []):
        if "Error code: 400" not in reason:
            continue
        if (f"maximum context length is {context} tokens" in reason
                and "requested 16384 output tokens" in reason):
            return start.get("task_id")
        if (f"context length ({context}" in reason
                or f"context length is {context}" in reason
                or (f"{context}" in reason and "longer than the model's context length" in reason)):
            return start.get("task_id")
    return None
''',
    encoding="utf-8",
)

# 2. Align _scan_completed_trials with finish_claw.collect() so traces with non-context
#    failure_modes are NOT counted as completed trials and WILL be retried on --continue.
cli_file = root / "src/claw_eval/cli.py"
cli_src = cli_file.read_text(encoding="utf-8")
old_scan = '''        elif not trajectories_only and grade and grade.get("task_id"):
            completed[grade["task_id"]] += 1'''
new_scan = '''        elif (not trajectories_only and start and end
              and start.get("trace_id") == end.get("trace_id")
              and not end.get("failure_modes")
              and grade and isinstance(grade.get("passed"), bool)
              and grade.get("task_id")):
            completed[grade["task_id"]] += 1'''
assert old_scan in cli_src, "Expected _scan_completed_trials block not found in cli.py"
cli_file.write_text(cli_src.replace(old_scan, new_scan, 1), encoding="utf-8")

# 3. In llm_judge.py:
#    - Only switch to native Gemini REST transport for Google's native Gemini endpoint (or explicit opt-in),
#      so Gemini models served behind OpenAI-compatible gateways use the standard OpenAI chat transport.
#    - Allow CLAW_JUDGE_EXTRA_BODY=none fallback when a strict OpenAI/Anthropic gateway rejects
#      vLLM/DeepSeek non-thinking extra_body fields; default ("vllm") preserves exact cbee656 behavior.
judge_file = root / "src/claw_eval/graders/llm_judge.py"
judge_src = judge_file.read_text(encoding="utf-8")
old_gemini = '        self._use_gemini = "gemini" in model_id.lower() and "openrouter.ai" not in base_url'
new_gemini = (
    '        self._use_gemini = ("gemini" in model_id.lower() and '
    '("generativelanguage.googleapis.com" in base_url or '
    '__import__("os").environ.get("CLAW_JUDGE_NATIVE_GEMINI") == "1"))'
)
assert old_gemini in judge_src, "Expected _use_gemini line not found in llm_judge.py"
judge_src = judge_src.replace(old_gemini, new_gemini, 1)

old_block = '''            def judge_create(*args, **kwargs):
                body = dict(kwargs.get("extra_body") or {})
                # The SDK merges extra_body last, so it must not override sampling.
                for key in ("temperature", "top_p", "presence_penalty"):
                    body.pop(key, None)
                template = dict(body.get("chat_template_kwargs") or {})
                template["enable_thinking"] = False
                body.update(repetition_penalty=1.0, chat_template_kwargs=template,
                            thinking={"type": "disabled"})
                kwargs.update(temperature=0.0, top_p=1.0, presence_penalty=0.0, extra_body=body)
                return create(*args, **kwargs)'''
new_block = '''            def judge_create(*args, **kwargs):
                import os as _os
                mode = _os.environ.get("CLAW_JUDGE_EXTRA_BODY", "vllm")
                if mode == "none":
                    kwargs.pop("extra_body", None)
                    kwargs.update(temperature=0.0, top_p=1.0, presence_penalty=0.0)
                    return create(*args, **kwargs)
                body = dict(kwargs.get("extra_body") or {})
                # The SDK merges extra_body last, so it must not override sampling.
                for key in ("temperature", "top_p", "presence_penalty"):
                    body.pop(key, None)
                template = dict(body.get("chat_template_kwargs") or {})
                template["enable_thinking"] = False
                body.update(repetition_penalty=1.0, chat_template_kwargs=template,
                            thinking={"type": "disabled"})
                kwargs.update(temperature=0.0, top_p=1.0, presence_penalty=0.0, extra_body=body)
                return create(*args, **kwargs)'''
assert old_block in judge_src, "Expected judge_create block not found in llm_judge.py"
judge_file.write_text(judge_src.replace(old_block, new_block, 1), encoding="utf-8")

ua_file = root / "src/claw_eval/runner/user_agent.py"
ua_src = ua_file.read_text(encoding="utf-8")
old_ua = '''                    temperature=0.0, top_p=1.0, presence_penalty=0.0,
                    extra_body={"repetition_penalty": 1.0, "chat_template_kwargs": {"enable_thinking": False}, "thinking": {"type": "disabled"}},
                    max_tokens=65536,'''
new_ua = '''                    temperature=0.0, top_p=1.0, presence_penalty=0.0,
                    **({} if __import__("os").environ.get("CLAW_JUDGE_EXTRA_BODY", "vllm") == "none"
                       else {"extra_body": {"repetition_penalty": 1.0, "chat_template_kwargs": {"enable_thinking": False}, "thinking": {"type": "disabled"}}}),
                    max_tokens=65536,'''
assert old_ua in ua_src, "Expected UserAgent request block not found in user_agent.py"
ua_file.write_text(ua_src.replace(old_ua, new_ua, 1), encoding="utf-8")

for f in (ctx_file, cli_file, judge_file, ua_file):
    py_compile.compile(str(f), doraise=True)
print("Portable claw-eval compatibility layer verified OK")
PY

if ! command -v ffmpeg >/dev/null 2>&1; then
    echo "WARNING: Host 'ffmpeg' not found in PATH. Some multimodal/media Claw-Eval tasks require host ffmpeg." >&2
    echo "         Install via: sudo apt-get install -y ffmpeg  (or: conda install -c conda-forge ffmpeg)" >&2
fi

if [[ "$SANDBOX_RUNTIME" == "docker" && "$SKIP_DOCKER_BUILD" != "1" ]]; then
    if command -v docker >/dev/null 2>&1 && docker info >/dev/null 2>&1; then
        echo "=== Building Docker sandbox image $DOCKER_IMAGE (REGISTRY=$DOCKER_REGISTRY) ==="
        (
            cd "$CLAW_EVAL_ROOT"
            docker build --build-arg "REGISTRY=$DOCKER_REGISTRY" -f Dockerfile.agent -t "$DOCKER_IMAGE" .
        )
    else
        echo "WARNING: Docker daemon not reachable; skipped building $DOCKER_IMAGE." >&2
        echo "         If using Docker, start Docker and run: (cd $CLAW_EVAL_ROOT && docker build --build-arg REGISTRY=$DOCKER_REGISTRY -f Dockerfile.agent -t $DOCKER_IMAGE .)" >&2
        echo "         If using Apptainer, set SANDBOX_RUNTIME=apptainer SANDBOX_IMAGE=/path/to/claw-eval.sif" >&2
    fi
fi

"$VENV_DIR/bin/python" - "$CLAW_EVAL_ROOT" <<'PY'
from pathlib import Path
import sys
import claw_eval
from claw_eval.config import JudgeConfig, SandboxConfig
from claw_eval.context_failure import task_with_context_failure

root = Path(sys.argv[1])
tasks = [d for d in (root / "tasks").iterdir() if d.is_dir() and (d / "task.yaml").exists()]
assert len(tasks) >= 139, f"Expected >=139 tasks in {root / 'tasks'}, got {len(tasks)}"
print(f"claw_eval setup OK: tasks_dir={len(tasks)}, sandbox_runtimes=docker|apptainer")
PY
