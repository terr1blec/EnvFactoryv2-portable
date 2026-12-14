"""Serve the ecosystem atlas and inspect local or HPC4 EcoGen libraries."""
import argparse
import ast
from collections import Counter
import csv
from datetime import datetime, timezone
from functools import partial
import getpass
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import re
import shlex
import socket
import subprocess
import threading
import time
from urllib.parse import parse_qs, urlsplit

ROOT = Path(__file__).resolve().parents[2]
PAGE = Path(__file__).with_name("templates") / "ecosystem_atlas.html"
PLAN = "configs/gen/ecosystems_new.tsv"
DEFAULT_LIBRARY = "verified"
REMOTE = "/data/user/hxu827/Envfactory/ToolAgent"
ACTIVE = {"RUNNING", "COMPLETING", "SUSPENDED", "SIGNALING"}
WAITING = {"PENDING", "CONFIGURING", "REQUEUED", "RESIZING", "REQUEUE_HOLD"}
NAME = re.compile(r"[A-Za-z][A-Za-z0-9_-]*")


def read_object(path):
    with path.open(encoding="utf-8") as stream:
        obj = json.load(stream)
    if not isinstance(obj, dict):
        raise ValueError(f"Expected an object in {path.name}")
    return obj


def read_artifact(path, reader):
    try:
        return reader(path)
    except (OSError, ValueError):
        return None


def read_text(path):
    return path.read_text(encoding="utf-8")


def library_config(root, library):
    env_dir = root / f"envs_{library}"
    eco_cfg = root / f"configs/ecosystem_config_{library}.json"
    env_cfg = root / f"configs/environment_config_{library}.json"
    if not eco_cfg.exists() and library == DEFAULT_LIBRARY:
        eco_cfg = root / "configs/ecosystem_config.json"
    if not env_cfg.exists() and library == DEFAULT_LIBRARY:
        env_cfg = root / "configs/environment_config.json"
    return env_dir, read_object(eco_cfg), read_object(env_cfg)


def strings(value):
    if isinstance(value, str):
        return [value] if value.strip() else []
    if isinstance(value, dict):
        value = list(value.values())
    if not isinstance(value, list):
        return []
    result = []
    for item in value:
        if isinstance(item, dict):
            item = (item.get("guideline") or item.get("description") or item.get("text")
                    or json.dumps(item, ensure_ascii=False))
        if isinstance(item, str) and item.strip():
            result.append(item.strip())
    return result


def entities_list(value):
    if isinstance(value, dict):
        value = [{"description": item, "name": name} if not isinstance(item, dict)
                 else {**item, "name": name} for name, item in value.items()]
    if isinstance(value, str):
        value = [value]
    result = []
    for item in value if isinstance(value, list) else []:
        if isinstance(item, str) and item.strip():
            result.append(dict(name=item.strip(), description=""))
        elif isinstance(item, dict) and item.get("name"):
            description = item.get("description") or item.get("role")
            result.append(dict(name=str(item["name"]), description="\n\n".join(
                str(part) for part in (description, item.get("lifecycle")) if part)))
    return result


def artifact_path(env_dir, folder, name, extension):
    return env_dir / folder / (name + extension)


def environment_data(env_dir, name, registered):
    sketch = read_artifact(artifact_path(env_dir, "sketches", name, ".json"), read_object) or {}
    judge = read_artifact(artifact_path(env_dir, "judges", name, ".json"), read_object) or {}
    code = read_artifact(artifact_path(env_dir, "tools", name, ".py"), Path.read_bytes) or b""
    code_lines = (code.count(b"\n") + code.count(b"\r") - code.count(b"\r\n")
                  + int(bool(code) and not code.endswith((b"\n", b"\r"))))
    generation = {key: registered.get(key) for key in ("version", "mode", "admitted_at", "run_id", "code_sha256")}
    generation.update({key: judge.get(key) for key in ("iterations", "judge_rounds", "member_cases_used", "finished_at")})
    generation.update(code_lines=code_lines, judge_outcome=judge.get("outcome"),
                      scenarios_count=len(judge.get("scenarios") or []))
    return sketch, strings(judge.get("guidelines")), code, generation


def member_summary(env_dir, name, registered):
    sketch, guidelines, _, generation = environment_data(env_dir, name, registered)
    fields = ("version", "mode", "admitted_at", "code_sha256", "code_lines", "iterations",
              "judge_rounds", "scenarios_count", "judge_outcome")
    return dict(name=name, domain=sketch.get("domain"), **{key: generation[key] for key in fields},
                entity_count=len(entities_list(sketch.get("entities"))), guidelines_count=len(guidelines),
                tool_count=len(sketch.get("tools") or []))


def decorator_name(node):
    if isinstance(node, ast.Call):
        node = node.func
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        return node.attr
    return None


def signature_data(node, lines, method):
    def source(expr):
        if expr is None:
            return None
        start, end = expr.lineno - 1, expr.end_lineno - 1
        if start == end:
            return lines[start][expr.col_offset:expr.end_col_offset].decode()
        return b"\n".join([lines[start][expr.col_offset:], *lines[start + 1:end],
                           lines[end][:expr.end_col_offset]]).decode()

    params, parts = [], []

    def add(arg, default, kind, prefix=""):
        annotation, default = source(arg.annotation), source(default)
        params.append(dict(name=arg.arg, annotation=annotation, default=default, kind=kind))
        part = prefix + arg.arg
        if annotation is not None:
            part += ": " + annotation
        if default is not None:
            part += " = " + default
        parts.append(part)

    args = node.args
    posonly = len(args.posonlyargs)
    positional = args.posonlyargs + args.args
    defaults = [None] * (len(positional) - len(args.defaults)) + args.defaults
    skip = int(method and bool(positional) and
               not any(decorator_name(d) == "staticmethod" for d in node.decorator_list))
    for index in range(skip, len(positional)):
        add(positional[index], defaults[index], "positional_only" if index < posonly else "positional_or_keyword")
        if index + 1 == posonly:
            parts.append("/")
    if args.vararg:
        add(args.vararg, None, "var_positional", "*")
    elif args.kwonlyargs:
        parts.append("*")
    for arg, default in zip(args.kwonlyargs, args.kw_defaults):
        add(arg, default, "keyword_only")
    if args.kwarg:
        add(args.kwarg, None, "var_keyword", "**")
    returns = source(node.returns)
    signature = f"{node.name}({', '.join(parts)})"
    if returns is not None:
        signature += f" -> {returns}"
    return signature, params, returns


def public_tools(code, sketch):
    drafts = {item["name"]: item for item in sketch.get("tools", []) or []
              if isinstance(item, dict) and item.get("name")}
    try:
        source = code.decode("utf-8-sig") if code else None
        tree = ast.parse(source) if source is not None else None
    except (SyntaxError, UnicodeError, ValueError, RecursionError):
        tree = None
    if tree is None:
        return [dict(name=name, signature=None, params=[], returns=None, doc="",
                     goal=draft.get("goal") or "", behavior=draft.get("behavior") or "")
                for name, draft in drafts.items()]

    functions = (ast.FunctionDef, ast.AsyncFunctionDef)
    decorators = {"tool"}
    for node in tree.body:
        if isinstance(node, ast.ImportFrom):
            decorators.update(alias.asname for alias in node.names if alias.name == "tool" and alias.asname)
    # Guards in generated modules return tool(wrapper) or an imported alias of tool.
    for node in tree.body:
        if isinstance(node, functions) and any(
                isinstance(stmt, ast.Return) and isinstance(stmt.value, ast.Call)
                and decorator_name(stmt.value) in decorators for stmt in node.body):
            decorators.add(node.name)

    lines = source.replace("\r\n", "\n").replace("\r", "\n").encode().split(b"\n")
    tools = []
    scopes = [(False, tree.body)] + [(True, node.body) for node in tree.body if isinstance(node, ast.ClassDef)]
    for method, nodes in scopes:
        for node in nodes:
            if not isinstance(node, functions) or not any(
                    decorator_name(d) in decorators for d in node.decorator_list):
                continue
            signature, params, returns = signature_data(node, lines, method)
            doc = " ".join((ast.get_docstring(node) or "").split("\n\n", 1)[0].split())
            draft = drafts.get(node.name, {})
            tools.append(dict(name=node.name, signature=signature, params=params, returns=returns, doc=doc,
                              goal=draft.get("goal") or "", behavior=draft.get("behavior") or ""))
    return tools


def research_summary(markdown):
    headings = [re.sub(r"[ \t]+#+$", "", atx or numbered).strip()
                for atx, numbered in re.findall(
                    r"^ {0,3}(?:#{1,6}[ \t]+([^\n]+)|\d+[.)][ \t]+\*\*([^\n]+?)\*\*[.:]?[ \t]*)$",
                    markdown, re.MULTILINE)]
    limit = 1800
    excerpt = markdown[:limit].rstrip()
    if len(markdown) > limit:
        excerpt = excerpt.rsplit(maxsplit=1)[0] + " …"
    return dict(chars=len(markdown), headings=headings, excerpt=excerpt)


def ecosystem_detail(root, library, name):
    if not NAME.fullmatch(name):
        raise KeyError(name)
    env_dir, ecosystems, environments = library_config(root, library)
    spec = ecosystems[name]
    members = []
    for member, role in spec.get("environments", {}).items():
        if not NAME.fullmatch(member):
            continue
        sketch, guidelines, code, generation = environment_data(env_dir, member, environments.get(member, {}))
        research = read_artifact(artifact_path(env_dir, "research", member, ".md"), read_text) or ""
        members.append(dict(name=member, role=role, domain=sketch.get("domain"),
                            description=sketch.get("description") or "", generation=generation,
                            entities=entities_list(sketch.get("entities")), guidelines=guidelines,
                            research=research_summary(research), tools=public_tools(code, sketch)))
    workflow = read_artifact(artifact_path(env_dir, "interface", name, ".md"), read_text)
    return dict(name=name, description=spec.get("description") or "", keywords=strings(spec.get("keywords")),
                facts=spec.get("facts") or "", initial_time=spec.get("initial_time"), members=members,
                workflow=workflow if workflow is not None else spec.get("workflow") or "",
                workflow_grade=spec.get("workflow_grade") or {})


def tool_family(service, name, fields, writes):
    """One primary operation per public tool, using the Dec 12 comparison rules."""
    n = re.sub(r"([a-z0-9])([A-Z])", r"\1_\2", name).replace("-", "_").lower()
    verb = n.partition("_")[0]
    if service.lower() in {"memory", "memory_graph"} or n.startswith(
            ("core_memory_", "archival_memory_", "memory_")):
        return "memory"
    if service.lower() in {"workbench", "filesystem", "sandbox"} or n in {
            "execute_code", "run_command", "read_file", "write_file", "list_directory", "start_process"}:
        return "files"
    if verb in {"login", "logout", "authenticate"} or "login" in n.split("_") or n in {
            "grant_table_read_access", "revoke_table_read_access", "grant_autopay_permission",
            "revoke_autopay_permission", "record_sharing_authorization", "correct_sharing_authorization",
            "revoke_sharing_authorization", "record_identity_check", "start_channel_verification",
            "check_channel_verification", "verify_driving_credential", "record_recipient_access",
            "log_verification"} or "discoverable" in n:
        return "auth"
    if verb in {"import", "export", "mirror"} or n in {
            "send_acceptance_record", "receive_conversion_submission", "create_design_export_job",
            "send_offline_conversion", "download_pubmed_pdf", "push_files"}:
        return "transfer"
    if verb in {"calculate", "compute", "compare", "evaluate", "assess", "preflight", "preview",
                "recalculate", "validate", "revalidate", "verify", "check", "estimate", "recheck"} or n in {
            "convert_values", "run_grouped_aggregation", "run_question_frequency", "run_rating_summary",
            "run_zone_tabulation", "price_fund_transaction", "reprice_fund_transaction"}:
        return "compute"
    if verb in {"send", "resend", "notify", "share", "invite", "reply", "comment", "mention", "retweet"} or n in {
            "post_message", "post_tweet", "record_reply", "add_message", "create_ticket_message", "add_comment",
            "add_page_comment", "add_issue_comment", "add_review_comment", "add_comment_to_ticket", "card_comment",
            "relay_application_instruction", "publish_announcement", "publish_notice", "publish_notice_version",
            "republish_reminder", "create_share", "create_company_update", "create_post", "create_photo",
            "publish_photo", "like_tweet", "follow_user", "unfollow_user", "make_call", "email_invoice",
            "contact_customer_support", "publish", "add_to_queue", "create_conversation"}:
        return "message"
    if n.startswith("find_or_create_"):
        return "write"
    if n == "find_user_by_id":
        return "read"
    # A list that takes a search term is discovery. Pagination or status alone is browsing.
    if verb in {"search", "find", "lookup", "query", "grep", "filter", "whois", "geocode"} or n in {
            "resolve_author_name", "resolve_citation", "resolve_doi", "resolve_isbn", "resolve_name",
            "resolve_registration", "resolve_rule_version", "match_organization", "run_filtered_query",
            "run_table_query", "rerun_query", "kb_search", "contacts_search"} or (
            verb in {"get", "list", "read"} and any(f in {"q", "search", "query", "keyword", "keywords", "query_term"}
                or f.endswith(("_contains", "_prefix", "_query")) for f in fields)):
        return "search"
    if writes is False or verb in {"list", "get", "read", "describe", "retrieve", "view", "display", "fetch", "follow"} or n in {
            "job_history", "board_list", "open_packet_file", "open_passage", "open_source_anchor",
            "open_source_result", "inspect_artifact_object", "extract_public_record"}:
        return "read"
    if n in {"create_order", "create_bill_payment", "create_payment", "create_offer", "create_job",
             "update_job", "delete_job", "set_campaign_status", "create_meeting", "create_detailed_event",
             "mark_no_show", "move_card", "delete_event", "create_event", "create_meeting_registrant",
             "file_extension_request", "file_issue"}:
        return "workflow"
    if verb in {"add", "append", "attach", "capture", "catalog", "catalogue", "change", "clear", "correct",
                "create", "delete", "discard", "draft", "edit", "file", "index", "ingest", "link", "log",
                "manage", "merge", "move", "note", "pin", "put", "receive", "record", "register", "remove",
                "replace", "revise", "save", "set", "split", "tag", "unlink", "unmerge", "untag", "update",
                "upsert", "write", "amend", "mark", "hide", "bind", "cite", "stage", "unstage", "commit",
                "label"} or n in {"open_page_draft", "start_workbook_draft"} or n.endswith(("_create", "_update")):
        return "write"
    return "workflow" if writes is True else "unknown"


def catalog_tool(service, tool, writes):
    params = tool["params"]
    item = dict(name=tool["name"], signature=tool["signature"], summary=tool["doc"] or tool["goal"])
    if tool["signature"] is not None:
        item.update(family=tool_family(service, tool["name"], [p["name"] for p in params], writes),
                    arity=len(params), required=sum(p["default"] is None for p in params))
    return item


def catalog(root, library):
    env_dir, ecosystems, registered = library_config(root, library)
    memberships = {}
    for ecosystem, spec in ecosystems.items():
        for name, role in spec.get("environments", {}).items():
            memberships.setdefault(name, {})[ecosystem] = role
    environments = []
    for name in sorted(registered):
        if not NAME.fullmatch(name):
            continue
        roles = memberships.get(name, {})
        ecosystem = next(iter(roles), None)
        sketch, _, code, generation = environment_data(env_dir, name, registered[name])
        writes = {t["name"].removeprefix(name.lower() + "_"): t.get("writes")
                  for t in sketch.get("tools") or [] if isinstance(t, dict) and t.get("name")}
        tools = [catalog_tool(name, t, writes.get(t["name"])) for t in public_tools(code, sketch)]
        fields = ("version", "admitted_at", "code_lines", "iterations")
        environments.append(dict(name=name, ecosystem=ecosystem, ecosystems=list(roles),
                                 role=roles.get(ecosystem), domain=sketch.get("domain"),
                                 tool_count=len(tools), entity_count=len(entities_list(sketch.get("entities"))),
                                 tools=tools, **{key: generation[key] for key in fields}))
    return dict(library=f"envs_{library}", environments=environments, observed=datetime.now(timezone.utc).isoformat())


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


def source_hashes_match(receipt, members, envs):
    hashes = receipt.get("source_hashes") or {}
    return bool(members and set(hashes) == set(members)
                and all(hashes[m] and hashes[m] == envs.get(m, {}).get("code_sha256") for m in members))


def describe(name, spec, envs, build, job, warnings, grade_report=None):
    members = list(spec.get("environments", {}))
    admitted = [member for member in members if member in envs]
    contracts = len(spec.get("handoffs", []))
    receipt = spec.get("handoff_validation") or {}
    handoff_verified = bool(
        contracts and receipt.get("passed") is True and receipt.get("contract_hash")
        and source_hashes_match(receipt, members, envs)
        and (not build.get("contract_hash") or build["contract_hash"] == receipt["contract_hash"])
    )
    wg = spec.get("workflow_grade") or {}
    wg_hashes_match = bool(wg.get("contract_hash") and source_hashes_match(wg, members, envs))
    wg_verified = wg.get("passed") is True and wg_hashes_match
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
               description=str(spec.get("description") or ""), keywords=strings(spec.get("keywords")),
               facts=spec.get("facts") or "", initial_time=spec.get("initial_time"),
               contract_hash=wg.get("contract_hash") or receipt.get("contract_hash"),
               workflow_passed=wg.get("passed"), workflow_hashes_match=wg_hashes_match)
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


def average_iterations(members):
    values = [m["iterations"] for m in members if isinstance(m["iterations"], (int, float))]
    return round(sum(values) / len(values), 2) if values else None


def admission_dates(members):
    return sorted(m["admitted_at"] for m in members if m["admitted_at"])


def add_member_summaries(row, env_dir, spec, summaries):
    members = []
    for name, role in spec.get("environments", {}).items():
        if NAME.fullmatch(name):
            if name not in summaries:
                summaries[name] = member_summary(env_dir, name, {})
            members.append(dict(summaries[name], role=role))
    dates = admission_dates(members)
    row.update(member_summaries=members,
               **{field: sum(m[field] for m in members) for field in ("tool_count", "entity_count", "code_lines")},
               avg_iterations=average_iterations(members),
               admitted_earliest=dates[0] if dates else None, admitted_latest=dates[-1] if dates else None)


def library_summary(rows, environments, summaries):
    members = [summaries[name] for name in environments if name in summaries]
    tools = sum(m["tool_count"] for m in members)
    keywords = Counter(keyword for row in rows for keyword in dict.fromkeys(row["keywords"]))
    dates = Counter(value[:10] for value in admission_dates(members))
    return dict(ecosystem_count=len(rows), environment_count=len(environments),
                verified_count=sum(row["verified"] for row in rows),
                workflow_passed_count=sum(row["workflow_passed"] is True for row in rows),
                workflow_hash_verified_count=sum(row["workflow_hashes_match"] for row in rows),
                total_tools=tools, total_entities=sum(m["entity_count"] for m in members),
                total_code_lines=sum(m["code_lines"] for m in members),
                avg_tools_per_env=round(tools / len(members), 2) if members else None,
                avg_judge_iterations=average_iterations(members),
                mode_counts=dict(Counter(m["mode"] for m in members if m["mode"])),
                version_counts=dict(Counter(m["version"] for m in members if m["version"])),
                admission_by_date=[dict(date=date, count=count) for date, count in sorted(dates.items())],
                top_keywords=[dict(keyword=keyword, count=count) for keyword, count in
                              sorted(keywords.items(), key=lambda item: (-item[1], item[0]))[:12]])


def snapshot(root, library=DEFAULT_LIBRARY):
    env_dir, ecosystems, environments = library_config(root, library)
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
                if not NAME.fullmatch(name) or not description.strip() or name in names:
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
    summaries = {name: member_summary(env_dir, name, metadata) for name, metadata in environments.items()
                 if NAME.fullmatch(name)}
    rows = []
    for index, name in enumerate(names, 1):
        spec = ecosystems.get(name, {})
        eco_report_dir = env_dir / "reports/ecosystem" / name
        build = latest_build(eco_report_dir)
        grade_report = latest_grade(eco_report_dir)
        if direct is not None:
            worker = direct["rows"][name]
            status = worker["state"]
            uncertain = status in ACTIVE | WAITING and (warnings or direct.get("finished"))
            job = None if uncertain else (worker.get("pid"), status)
            row = describe(name, spec, environments, build, job, warnings, grade_report)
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
            add_delivery_progress(row, direct, worker, audit, root, spec, environments)
        else:
            job = jobs.get(index)
            row = describe(name, spec, environments, build, job, warnings, grade_report)
            row["job"] = f"{job[0]}_{index}" if job else ""
        if name in audit.get("ecosystems", {}):
            row["quality"] = dict(audit["ecosystems"][name], checked=audit["checked"])
        add_member_summaries(row, env_dir, spec, summaries)
        rows.append(row)
    mode = "direct" if direct else ("verified" if library == "verified" else "library")
    return dict(host=direct["host"] if direct else socket.gethostname(),
                library=f"envs_{library}",
                mode=mode, limit=direct["limit"] if direct else None,
                paused=paused, observed=datetime.now(timezone.utc).isoformat(),
                warnings=warnings, rows=rows, summary=library_summary(rows, environments, summaries))


class Progress:
    def __init__(self, root, host, library=DEFAULT_LIBRARY):
        self.root, self.host, self.library = root, host, library
        self.locks = {action: threading.Lock() for action in ("snapshot", "detail", "catalog")}
        self.values = {}

    def fetch(self, action, name):
        if self.host:
            args = [f"--{action}"] + ([name] if name is not None else []) + ["--library", self.library]
            if self.root is not None:
                args.extend(("--root", str(self.root)))
            command = (f"cd {shlex.quote(REMOTE)} && python3 src/analysis/ecosystem_atlas.py "
                       + " ".join(shlex.quote(arg) for arg in args))
            response = subprocess.run(["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=10",
                                       "-o", "ControlPersist=180", "--", self.host, command],
                                      capture_output=True, timeout=55 if action == "catalog" else 23)
            if action == "detail" and response.returncode == 4:
                raise KeyError(name)
            response.check_returncode()
            return json.loads(response.stdout)
        if action == "detail":
            return ecosystem_detail(self.root, self.library, name)
        if action == "catalog":
            return catalog(self.root, self.library)
        return snapshot(self.root, self.library)

    def read(self, action="snapshot", name=None, *, prefer_cached=False):
        key = (action, name)
        if prefer_cached and action == "catalog" and key in self.values:
            return self.values[key][0]
        with self.locks[action]:
            last, observed = self.values.get(key, (None, 0))
            ttl = 60
            if action == "snapshot":
                ttl = 30 if self.library == "verified" else 10
            if last is not None and time.monotonic() - observed < ttl:
                return last
            try:
                value = self.fetch(action, name)
            except (OSError, subprocess.SubprocessError, ValueError):
                if action != "snapshot" or last is None:
                    raise
                value = dict(last, stale=True)
            self.values[key] = (value, time.monotonic())
            return value


class Handler(BaseHTTPRequestHandler):
    def __init__(self, *args, progress, **kwargs):
        self.progress = progress
        super().__init__(*args, **kwargs)

    def do_GET(self):
        url = urlsplit(self.path)
        path = url.path
        if path in ("/", "/index.html"):
            data, content_type, status = PAGE.read_bytes(), "text/html", 200
        elif path in ("/api/progress", "/api/ecosystem", "/api/catalog"):
            action = {"/api/progress": "snapshot", "/api/ecosystem": "detail", "/api/catalog": "catalog"}[path]
            name = None
            try:
                if action == "detail":
                    names = parse_qs(url.query, keep_blank_values=True).get("name", [])
                    if len(names) != 1 or not NAME.fullmatch(names[0]):
                        raise KeyError("name")
                    name = names[0]
                if action == "catalog" and parse_qs(url.query).get("cached") == ["1"]:
                    body, status = self.progress.read(action, name, prefer_cached=True), 200
                else:
                    body, status = self.progress.read(action, name), 200
            except KeyError:
                if action != "detail":
                    raise
                body, status = {"error": "未找到该生态"}, 404
            except (OSError, subprocess.SubprocessError, ValueError) as exc:
                self.log_error("%s unavailable: %s", action, exc)
                body, status = {"error": "生态库记录暂时无法读取"}, 503
            data, content_type = json.dumps(body, ensure_ascii=False).encode(), "application/json"
        else:
            self.send_error(404)
            return
        self.send_response(status)
        self.send_header("Content-Type", content_type + "; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        if path.startswith("/api/") and self.headers.get("Origin") == "null":
            # A local copy of the HTML also reads the loopback-only API.
            self.send_header("Access-Control-Allow-Origin", "null")
        self.end_headers()
        self.wfile.write(data)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--ssh", help="Read the HPC4 checkout via this SSH alias")
    parser.add_argument("--root", type=Path, help="EcoGen checkout or data fixture on the selected host")
    parser.add_argument("--library", default=DEFAULT_LIBRARY, help="Library suffix (default: verified -> envs_verified)")
    output = parser.add_mutually_exclusive_group()
    output.add_argument("--snapshot", action="store_true", help="Print a single progress snapshot")
    output.add_argument("--detail", metavar="ECOSYSTEM", help="Print one ecosystem with its member environments and tools")
    output.add_argument("--catalog", action="store_true", help="Print the library-wide environment and tool index")
    parser.add_argument("--port", type=int, default=8765)
    args = parser.parse_args()
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]*", args.library):
        parser.error("invalid library suffix")
    root = args.root if args.ssh else (args.root or ROOT).resolve()
    progress = Progress(root, args.ssh, args.library)
    if args.snapshot or args.detail is not None or args.catalog:
        action = "snapshot" if args.snapshot else "catalog" if args.catalog else "detail"
        try:
            if action == "detail" and not NAME.fullmatch(args.detail):
                raise KeyError(args.detail)
            print(json.dumps(progress.read(action, args.detail), ensure_ascii=False))
        except KeyError:
            if action != "detail":
                raise
            print(json.dumps({"error": "未找到该生态"}, ensure_ascii=False))
            raise SystemExit(4)
        return
    handler = partial(Handler, progress=progress)
    with ThreadingHTTPServer(("127.0.0.1", args.port), handler) as server:
        print(f"http://127.0.0.1:{server.server_port}/", flush=True)
        server.serve_forever()


if __name__ == "__main__":
    main()
