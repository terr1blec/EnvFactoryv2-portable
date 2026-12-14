"""Serve the ecosystem atlas and read progress from the HPC4 EcoGen batch."""
import argparse
import csv
from datetime import datetime, timezone
from functools import partial
import getpass
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import re
import socket
import subprocess
import threading
import time
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[2]
PAGE = Path(__file__).with_name("templates") / "ecosystem_atlas.html"
PLAN = "configs/gen/ecosystems_new.tsv"
DEFAULT_LIBRARY = "verified"
REMOTE = "/data/user/hxu827/Envfactory/ToolAgent"
ACTIVE = {"RUNNING", "COMPLETING", "SUSPENDED", "SIGNALING"}
WAITING = {"PENDING", "CONFIGURING", "REQUEUED", "RESIZING", "REQUEUE_HOLD"}


def read_object(path):
    with path.open(encoding="utf-8") as stream:
        obj = json.load(stream)
    if not isinstance(obj, dict):
        raise ValueError(f"Expected an object in {path.name}")
    return obj


def array_jobs(root, since):
    """Accounting keeps terminal jobs. The live queue takes precedence for the same attempt."""
    user = getpass.getuser()
    commands = [
        ("sacct", ["sacct", "-X", "-n", "-P", "-u", user, "--name=ecogen-new", "-S", since,
                   "-o", "JobID,State,WorkDir"]),
        ("squeue", ["squeue", "-h", "-r", "-u", user, "-n", "ecogen-new", "-o", "%i|%T|%Z"]),
    ]
    latest, warnings = {}, []
    for source, command in commands:
        try:
            output = subprocess.run(command, check=True, capture_output=True, text=True, timeout=5).stdout
        except (OSError, subprocess.SubprocessError):
            warnings.append(source)
            continue
        for line in output.splitlines():
            parts = line.strip().split("|")
            if len(parts) != 3 or parts[2] != str(root):
                continue
            match = re.fullmatch(r"(\d+)_(\d+)", parts[0])
            if match:
                job, index = map(int, match.groups())
                if index not in latest or job >= latest[index][0]:
                    latest[index] = (job, parts[1].split()[0].rstrip("+"))
    return latest, warnings


def latest_build(folder):
    # spec.json is written once at the start of each build, including retries.
    attempts = folder.glob("*/spec.json")
    spec = max(attempts, key=lambda p: p.stat().st_mtime_ns, default=None)
    if spec is None:
        return {}
    path = spec.with_name("build.json")
    return read_object(path) if path.exists() else {}


def latest_grade(folder):
    if not folder.is_dir():
        return {}
    grades = list(folder.glob("*/grade.json"))
    latest = max(grades, key=lambda p: p.stat().st_mtime_ns, default=None)
    return read_object(latest) if latest is not None else {}


def describe(name, spec, envs, build, job, warnings, grade_report=None):
    members = list(spec.get("environments", {}))
    admitted = [member for member in members if member in envs]
    contracts = len(spec.get("handoffs", []))
    receipt = spec.get("handoff_validation") or {}
    hashes = receipt.get("source_hashes") or {}
    handoff_verified = bool(
        contracts and receipt.get("passed") is True and receipt.get("contract_hash")
        and set(hashes) == set(members)
        and all(hashes[m] and hashes[m] == envs.get(m, {}).get("code_sha256") for m in members)
        and (not build.get("contract_hash") or build["contract_hash"] == receipt["contract_hash"])
    )
    wg = spec.get("workflow_grade") or {}
    wg_hashes = wg.get("source_hashes") or {}
    wg_verified = bool(
        members and wg.get("passed") is True and wg.get("contract_hash")
        and set(wg_hashes) == set(members)
        and all(wg_hashes[m] and wg_hashes[m] == envs.get(m, {}).get("code_sha256") for m in members)
    )
    verified = wg_verified or handoff_verified
    full = bool(members and len(admitted) == len(members))
    finished = full and (verified if (contracts or wg) else "handoff_checks" in build and not build.get("error"))
    slurm = job[1] if job else ""
    state_detail = ""
    grade_state = None
    if slurm in WAITING:
        state = "queued"
    elif slurm in ACTIVE:
        state = "checking" if full else ("building" if members else "designing")
    elif slurm and slurm != "COMPLETED":
        state = "failed"
    elif build.get("error"):
        state = "failed"
    elif wg_verified and full:
        state = "complete"
        state_detail = "graded"
        grade_state = "PASSED"
    elif finished:
        state = "complete"
    elif members or build or slurm == "COMPLETED":
        state = "partial"
    else:
        state = "unknown" if warnings else "planned"
    if not wg_verified and full and grade_report:
        gstatus = grade_report.get("status")
        if gstatus == "passed":
            verified = True
            state, state_detail, grade_state = "complete", "graded", "PASSED"
        elif gstatus == "failed":
            state, state_detail, grade_state = "failed", "grade_failed", "FAILED"
        elif gstatus == "incomplete":
            state, state_detail, grade_state = "partial", "grade_incomplete", "INCOMPLETE"
    audit = build.get("handoff_audit") or {}
    handoff_failed = bool(
        state == "failed" and not verified and contracts and full
        and audit.get("status") in {"invalid_sources", "defect"}
        and audit.get("contract_hash") and audit["contract_hash"] == build.get("contract_hash")
        and audit.get("source_hashes") == {member: envs[member].get("code_sha256") for member in members}
    )
    row = dict(name=name, state=state, members=members, admitted=admitted, contracts=contracts,
               verified=verified, handoff_failed=handoff_failed,
               slurm=slurm, error=str(build.get("error") or "")[:250] if state == "failed" else "",
               description=str(spec.get("description") or ""))
    if state_detail:
        row["state_detail"] = state_detail
    if grade_state:
        row["grade_state"] = grade_state
    return row


def add_delivery_progress(row, direct, worker, audit, root, spec, environments):
    """Show generation, joint handoff and independent grading as distinct gates."""
    name = row["name"]
    repairs = []
    for key, slot in direct.items():
        if not key.endswith("_repair") or not isinstance(slot, dict):
            continue
        for attempt in [*slot.get("history", []), slot]:
            if attempt.get("ecosystem") == name and attempt.get("state"):
                repairs.append(attempt)
    repair = max(repairs, key=lambda v: (v["state"] in ("RUNNING", "QUEUED"),
                                         v.get("finished") or v.get("started") or ""), default={})
    if repair:
        label = {"output": "AnalysisBench · 输出确定性", "function": "AnalysisBench · 函数显示",
                 "advice_member_repairs": "PreferenceBook / ShiftLog"}.get(repair.get("purpose"), repair.get("member") or name)
        probes = {"advice_member_repairs": ["PreferenceBook · 停用历史", "ShiftLog · 预约时间", "ShiftLog · 重送时间"],
                  "ecosystem_repair": []}.get(repair.get("purpose"), [repair.get("probe") or label])
        checks = [audit.get("probes", {}).get(key, {}) for key in probes]
        row["repair"] = dict(member=label, state=repair["state"], review_retry=bool(repair.get("resume_review")),
                             replay="passed" if checks and all(c.get("status") == "passed" for c in checks) else None,
                             reason=next((c["reason"] for c in checks if c.get("reason")), ""))
    if row["state"] in ("paused", "unknown") or worker["state"] not in ("FAILED", "COMPLETED"):
        return
    if repair.get("state") in ("QUEUED", "RUNNING"):
        row.update(state="queued" if repair["state"] == "QUEUED" else "checking",
                   state_detail="repair_queued" if repair["state"] == "QUEUED" else "repairing",
                   job=str(repair.get("pid") or "") if repair["state"] == "RUNNING" else "")
        return
    if row["state"] != "complete":
        return
    grade = worker.get("grade_state")
    if grade == "PASSED":
        path = worker.get("grade_artifact")
        receipt = read_object(root / path) if path and (root / path).is_file() else {}
        hashes = {n: environments[n].get("code_sha256") for n in row["admitted"]}
        if (receipt.get("status") == "passed" and receipt.get("ecosystem") == name
                and receipt.get("source_hashes") == hashes
                and (not row["contracts"] or receipt.get("contract_hash") == spec["handoff_validation"]["contract_hash"])):
            row.update(state_detail="graded", job="")
            return
        row["grade_state"] = "UNVERIFIED"
        grade = None
    state, detail = {"RUNNING": ("checking", "grading"), "QUEUED": ("queued", "grade_queued"),
                     "FAILED": ("failed", "grade_failed"), "INCOMPLETE": ("partial", "grade_incomplete"),
                     "CANCELLED": ("partial", "grade_cancelled")}.get(grade, ("partial", "awaiting_grade"))
    row.update(state=state, state_detail=detail, job=str(worker.get("grade_pid") or "") if grade == "RUNNING" else "")
    if grade == "RUNNING" and worker.get("grade_log"):
        row["activity"] = last_activity(root / worker["grade_log"])


def last_activity(path):
    """Return the most recent native stage or transport retry without exposing model content."""
    if not path.is_file():
        return None
    with path.open("rb") as stream:
        stream.seek(max(0, path.stat().st_size - 65536))
        lines = stream.read().decode(errors="replace").splitlines()
    latest = None
    for line in reversed(lines):
        if not re.match(r"\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2} \| (?:INFO|WARNING) \|", line):
            continue
        mode = re.search(r"🔄 Iter: \d+ \| State: (research|draft|code|judge) \| Mode: \w+(?: \| Member: (\w+))?", line)
        if mode:
            if latest:
                if latest["stage"] == mode[1]:
                    latest["member"] = mode[2]
                return latest
            return dict(stage=mode[1], member=mode[2], event="stage", time=line[:19])
        if latest:
            continue
        agent = re.search(r"(🔌|🤖) (Research|Draft|Code|Judge|Design|(?:Environment)?Grade|Review)Agent\b", line)
        if agent:
            event = "response"
            if agent[1] == "🔌":
                event = "retry" if re.search(r"BadGatewayError|RateLimitError|APIConnectionError|Timeout|ServiceUnavailable", line) else "stage_retry"
            latest = dict(stage=agent[2].removeprefix("Environment").lower(), member=None, event=event, time=line[:19])
            if latest["stage"] in ("design", "grade", "review"):
                return latest
    return latest


def process_stopped(pid):
    try:
        return Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()[0] in ("T", "t")
    except FileNotFoundError:
        return False


def snapshot(root, library=DEFAULT_LIBRARY):
    env_dir = root / f"envs_{library}"
    eco_cfg = root / f"configs/ecosystem_config_{library}.json"
    env_cfg = root / f"configs/environment_config_{library}.json"
    if not eco_cfg.exists() and library == DEFAULT_LIBRARY:
        eco_cfg = root / "configs/ecosystem_config.json"
    if not env_cfg.exists() and library == DEFAULT_LIBRARY:
        env_cfg = root / "configs/environment_config.json"
    ecosystems = read_object(eco_cfg)
    environments = read_object(env_cfg)
    audit_path = env_dir / "logs/direct/quality.json"
    audit = read_object(audit_path) if audit_path.exists() else {}
    status_path = env_dir / "logs/direct/status.json"
    direct = read_object(status_path) if status_path.exists() else None
    plan = root / PLAN
    if library == "new" and plan.is_file():
        with plan.open(encoding="utf-8", newline="") as stream:
            rows_in = csv.reader(stream, delimiter="\t")
            if next(rows_in, None) != ["name", "description"]:
                raise ValueError("Expected name and description in the batch plan")
            names = []
            for name, description in rows_in:
                if not re.fullmatch(r"[A-Za-z][A-Za-z0-9_-]*", name) or not description.strip() or name in names:
                    raise ValueError(f"Invalid batch plan row {len(names) + 2}")
                names.append(name)
    else:
        names = sorted(ecosystems.keys())
    paused = bool(direct and not direct.get("finished") and direct["host"] == socket.gethostname()
                  and process_stopped(direct["pid"]))
    if direct is None:
        if library == "new" and plan.is_file():
            since = datetime.fromtimestamp(plan.stat().st_mtime).strftime("%Y-%m-%d")
            jobs, warnings = array_jobs(root, since)
        else:
            jobs, warnings = {}, []
    else:
        if list(direct.get("rows", {})) != names:
            raise ValueError("Direct scheduler and plan do not match")
        age = time.time() - datetime.fromisoformat(direct["heartbeat"]).timestamp()
        warnings = ["直接调度心跳"] if age > 90 and not direct.get("finished") and not paused else []
    rows = []
    for index, name in enumerate(names, 1):
        eco_report_dir = env_dir / "reports/ecosystem" / name
        build = latest_build(eco_report_dir)
        grade_report = latest_grade(eco_report_dir)
        if direct is not None:
            worker = direct["rows"][name]
            status = worker["state"]
            uncertain = status in ACTIVE | WAITING and (warnings or direct.get("finished"))
            job = None if uncertain else (worker.get("pid"), status)
            row = describe(name, ecosystems.get(name, {}), environments, build, job, warnings, grade_report)
            if uncertain:
                row["state"] = "unknown"
            row.update(job="" if status in WAITING else str(worker.get("pid") or ""), slurm="", worker=status,
                       api_events=worker.get("api_events", 0), exit_code=worker.get("exit_code"),
                       grade_state=worker.get("grade_state"), grade_pid=worker.get("grade_pid"))
            if not uncertain and status == "RUNNING" and worker.get("log"):
                row["activity"] = last_activity(root / worker["log"])
                if paused and process_stopped(worker["pid"]):
                    row.update(state="paused", worker="PAUSED")
            if paused and worker.get("grade_state") == "RUNNING" and process_stopped(worker["grade_pid"]):
                row.update(state="paused", grade_state="PAUSED", job="")
            add_delivery_progress(row, direct, worker, audit, root, ecosystems.get(name, {}), environments)
        else:
            job = jobs.get(index)
            row = describe(name, ecosystems.get(name, {}), environments, build, job, warnings, grade_report)
            row["job"] = f"{job[0]}_{index}" if job else ""
        if name in audit.get("ecosystems", {}):
            row["quality"] = dict(audit["ecosystems"][name], checked=audit["checked"])
        rows.append(row)
    mode = "direct" if direct else ("verified" if library == "verified" else "library")
    return dict(host=direct["host"] if direct else socket.gethostname(),
                library=f"envs_{library}",
                mode=mode, limit=direct["limit"] if direct else None,
                paused=paused, observed=datetime.now(timezone.utc).isoformat(),
                warnings=warnings, rows=rows)


class Progress:
    def __init__(self, root, host, library=DEFAULT_LIBRARY):
        self.root, self.host, self.library = root, host, library
        self.lock = threading.Lock()
        self.value, self.time = None, 0

    def read(self):
        with self.lock:
            if self.value is None or time.monotonic() - self.time >= 10:
                try:
                    if self.host:
                        command = f"cd {REMOTE} && python3 src/analysis/ecosystem_atlas.py --snapshot --library {self.library}"
                        response = subprocess.run(["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=6",
                                                   "-o", "ControlPersist=60", self.host, command],
                                                  capture_output=True, timeout=23, check=True)
                        self.value = json.loads(response.stdout)
                    else:
                        self.value = snapshot(self.root, self.library)
                except (OSError, subprocess.SubprocessError, ValueError):
                    if self.value is None:
                        raise
                    # Keep the original observation time when serving the last good sample.
                    self.value = dict(self.value, stale=True)
                self.time = time.monotonic()
            return self.value


class Handler(BaseHTTPRequestHandler):
    def __init__(self, *args, progress, **kwargs):
        self.progress = progress
        super().__init__(*args, **kwargs)

    def do_GET(self):
        path = urlsplit(self.path).path
        if path in ("/", "/index.html"):
            data, content_type, status = PAGE.read_bytes(), "text/html", 200
        elif path == "/api/progress":
            try:
                body, status = self.progress.read(), 200
            except (OSError, subprocess.SubprocessError, ValueError) as exc:
                self.log_error("progress unavailable: %s", exc)
                body, status = {"error": "生成记录暂时无法读取"}, 503
            data, content_type = json.dumps(body, ensure_ascii=False).encode(), "application/json"
        else:
            self.send_error(404)
            return
        self.send_response(status)
        self.send_header("Content-Type", content_type + "; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        if path == "/api/progress" and self.headers.get("Origin") == "null":
            # A local copy of the HTML also reads this loopback-only endpoint.
            self.send_header("Access-Control-Allow-Origin", "null")
        self.end_headers()
        self.wfile.write(data)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--ssh", help="Read the HPC4 checkout via this SSH alias")
    parser.add_argument("--root", type=Path, default=ROOT, help="Local EcoGen checkout or fixture")
    parser.add_argument("--library", default=DEFAULT_LIBRARY, help="Library suffix (default: verified -> envs_verified)")
    parser.add_argument("--snapshot", action="store_true", help="Print a single local snapshot")
    parser.add_argument("--port", type=int, default=8765)
    args = parser.parse_args()
    if args.snapshot:
        print(json.dumps(snapshot(args.root.resolve(), args.library), ensure_ascii=False))
        return
    handler = partial(Handler, progress=Progress(args.root.resolve(), args.ssh, args.library))
    with ThreadingHTTPServer(("127.0.0.1", args.port), handler) as server:
        print(f"http://127.0.0.1:{server.server_port}/", flush=True)
        server.serve_forever()


if __name__ == "__main__":
    main()
