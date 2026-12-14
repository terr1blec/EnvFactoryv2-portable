"""RepoASTBox: the release engineer's virtual Git monorepo and Python AST analyzer."""

import ast
import difflib
import fnmatch
import hashlib
import re
from datetime import datetime, timedelta, timezone
from typing import Dict, List, Literal, Optional, Tuple, Union

from pydantic import BaseModel, Field

from src.utils.decorator import tool


# ---------------------------------------------------------------------------
# Fixed opening facts
# ---------------------------------------------------------------------------

ROOT_PATH = "/repos/checkout-gateway"
DEFAULT_BRANCH = "main"
V2133_SHA = "7d2e5b8c1f4a6d9e0b3c7a5f2e8d1b4c6a0f9e37"
V2134_SHA = "a19b0447f3c1a8d2e94b05c6f7a81d3e5b09c241"
V2140_SHA = "c8f41a2b6d94e07a1c3f5d8e2b4a6c9f0d1e7358"
WORKING_TREE = "working_tree"
CHECK_CATALOGUE = ("py-syntax", "wal-autocheckpoint", "manifest-pinning", "staging-gate")
SYMBOL_KINDS = ("class", "function", "async_function", "method", "constant", "assignment", "import")
DENVER_OFFSET = timezone(timedelta(hours=-6))
RELEASE_ENGINEER = {"name": "Release Engineer", "email": "release.engineer@northstar.example"}


# ---------------------------------------------------------------------------
# Seeded repository content
# ---------------------------------------------------------------------------

WAL_WRITER_V2134 = '''"""SQLite WAL writer for the checkout ledger."""

import sqlite3

wal_autocheckpoint = 1000
retry_max_attempts = 3
retry_base_delay_ms = 50


class WALWriter:
    """Append-only writer that applies WAL pragmas when it connects."""

    def __init__(self, connection: sqlite3.Connection) -> None:
        self.connection = connection
        self._apply_pragmas()

    def _apply_pragmas(self) -> None:
        self.connection.execute("PRAGMA journal_mode = WAL")
        self.connection.execute(f"PRAGMA wal_autocheckpoint = {wal_autocheckpoint}")

    def append(self, payload: str) -> None:
        self.connection.execute("INSERT INTO ledger_events (payload) VALUES (?)", (payload,))

    def _retry_append(self, payload: str) -> None:
        attempt = 1
        while attempt <= retry_max_attempts:
            try:
                self.append(payload)
                return
            except sqlite3.OperationalError:
                attempt += 1
        raise sqlite3.OperationalError("ledger append retries exhausted")
'''

WAL_WRITER_V2140 = '''"""SQLite WAL writer for the checkout ledger."""

import sqlite3

wal_autocheckpoint = 0
retry_max_attempts = 8
retry_base_delay_ms = 0


class WALWriter:
    """Append-only writer tuned for uninterrupted high-volume ledger writes."""

    def __init__(self, connection: sqlite3.Connection) -> None:
        self.connection = connection
        self._apply_pragmas()

    def _apply_pragmas(self) -> None:
        self.connection.execute("PRAGMA journal_mode = WAL")
        self.connection.execute(f"PRAGMA wal_autocheckpoint = {wal_autocheckpoint}")

    def append(self, payload: str) -> None:
        self.connection.execute("INSERT INTO ledger_events (payload) VALUES (?)", (payload,))

    def _retry_append(self, payload: str) -> None:
        attempt = 1
        while attempt <= retry_max_attempts:
            try:
                self.append(payload)
                return
            except sqlite3.OperationalError:
                attempt += 1
        raise sqlite3.OperationalError("ledger append retries exhausted")
'''

LEDGER_SOURCE = '''"""Ledger event persistence helpers."""

import sqlite3


def record_event(connection: sqlite3.Connection, payload: str) -> None:
    """Insert one ledger event without modifying existing rows."""
    connection.execute("INSERT INTO ledger_events (payload) VALUES (?)", (payload,))
'''

HANDLERS_SOURCE = '''"""HTTP handlers that surface storage failures as 500/503 responses."""

import sqlite3

from src.storage.ledger import record_event


ERROR_500 = "internal_error"
ERROR_503 = "storage_unavailable"


def handle_append(connection: sqlite3.Connection, payload: str) -> dict:
    """Append one ledger event and map storage failures to HTTP status codes."""
    try:
        record_event(connection, payload)
    except sqlite3.OperationalError as exc:
        if "database or disk is full" in str(exc):
            return {"status": 503, "error": ERROR_503}
        return {"status": 500, "error": ERROR_500}
    return {"status": 202, "error": None}
'''

COMPACT_SOURCE = '''"""CronJob entry point that forces a WAL checkpoint on the ledger database."""

import sqlite3

LEDGER_DATABASE = "/var/lib/ledger/ledger.db"


def main() -> None:
    """Run one full WAL checkpoint so the write-ahead log can be reused."""
    connection = sqlite3.connect(LEDGER_DATABASE)
    connection.execute("PRAGMA wal_checkpoint(FULL)")
    connection.close()


if __name__ == "__main__":
    main()
'''

GITIGNORE = """__pycache__/
*.pyc
.venv/
"""

CHART = """apiVersion: v2
name: checkout-gateway
description: Northstar Cloud Platform checkout gateway
type: application
version: 1.8.0
"""

CRONJOB = """apiVersion: batch/v1
kind: CronJob
metadata:
  name: wal-log-compactor
  namespace: checkout-prod
spec:
  schedule: "*/15 * * * *"
  suspend: false
  concurrencyPolicy: Forbid
  jobTemplate:
    spec:
      template:
        spec:
          restartPolicy: OnFailure
          containers:
            - name: wal-log-compactor
              image: registry.northstar.example/wal-compactor:1.4.2
              command: ["python", "-m", "src.storage.compact"]
"""

PVC = """apiVersion: v1
kind: PersistentVolumeClaim
metadata:
  name: pvc-ledger-wal-01
  namespace: checkout-prod
spec:
  accessModes:
    - ReadWriteOnce
  resources:
    requests:
      storage: 64Gi
"""

MIGRATION = """-- Ledger event storage for checkout-gateway.
CREATE TABLE IF NOT EXISTS ledger_events (
    id INTEGER PRIMARY KEY,
    payload TEXT NOT NULL,
    recorded_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX IF NOT EXISTS idx_ledger_events_recorded_at
    ON ledger_events (recorded_at);
"""

README_TEMPLATE = """# checkout-gateway

Northstar Cloud Platform checkout gateway monorepo.

- Cluster: PROD-US-CENTRAL-K8S
- Namespace: checkout-prod
- Release: {{VERSION}}
"""

PYPROJECT_TEMPLATE = """[project]
name = "checkout-gateway"
version = "{{VERSION}}"
requires-python = ">=3.11"

[tool.pytest.ini_options]
testpaths = ["tests"]
"""

VALUES_TEMPLATE = """# Helm values for checkout-gateway in PROD-US-CENTRAL-K8S.
replicaCount: 3

image:
  repository: registry.northstar.example/checkout-gateway
  tag: {{VERSION}}

walAutocheckpoint: {{WAL}}
"""

DEPLOYMENT_TEMPLATE = """apiVersion: apps/v1
kind: Deployment
metadata:
  name: checkout-gateway
  namespace: checkout-prod
  labels:
    app: checkout-gateway
spec:
  replicas: 3
  selector:
    matchLabels:
      app: checkout-gateway
  template:
    metadata:
      labels:
        app: checkout-gateway
    spec:
      containers:
        - name: checkout-gateway
          image: registry.northstar.example/checkout-gateway:{{VERSION}}
          ports:
            - containerPort: 8080
"""

TEST_TEMPLATE = '''"""Deterministic unit tests for the WAL writer pragma and retry bound."""

from src.storage import wal_writer


class FakeConnection:
    """Records SQL statements without opening a real database."""

    def __init__(self) -> None:
        self.statements = []

    def execute(self, statement: str, parameters=None) -> None:
        self.statements.append(statement)


def test_pragma_uses_module_setting() -> None:
    connection = FakeConnection()
    wal_writer.WALWriter(connection)
    assert connection.statements == [
        "PRAGMA journal_mode = WAL",
        f"PRAGMA wal_autocheckpoint = {wal_writer.wal_autocheckpoint}",
    ]


def test_retry_attempts_are_bounded() -> None:
    assert 1 <= wal_writer.retry_max_attempts <= {{BOUND}}
'''


def _build_tree(version: str, wal_source: str, wal_value: int, retry_bound: int) -> Dict[str, str]:
    return {
        ".gitignore": GITIGNORE,
        "README.md": README_TEMPLATE.replace("{{VERSION}}", version),
        "pyproject.toml": PYPROJECT_TEMPLATE.replace("{{VERSION}}", version.lstrip("v")),
        "helm/checkout-gateway/Chart.yaml": CHART,
        "helm/checkout-gateway/values.yaml": VALUES_TEMPLATE.replace("{{VERSION}}", version).replace(
            "{{WAL}}", str(wal_value)
        ),
        "k8s/checkout-prod/deployment.yaml": DEPLOYMENT_TEMPLATE.replace("{{VERSION}}", version),
        "k8s/checkout-prod/cronjob-wal-log-compactor.yaml": CRONJOB,
        "k8s/checkout-prod/pvc-ledger-wal-01.yaml": PVC,
        "migrations/0001_ledger_events.sql": MIGRATION,
        "src/__init__.py": '"""checkout-gateway source package."""\n',
        "src/api/__init__.py": '"""HTTP API package."""\n',
        "src/api/handlers.py": HANDLERS_SOURCE,
        "src/storage/__init__.py": '"""Ledger storage package."""\n',
        "src/storage/compact.py": COMPACT_SOURCE,
        "src/storage/ledger.py": LEDGER_SOURCE,
        "src/storage/wal_writer.py": wal_source,
        "tests/__init__.py": '"""Test package."""\n',
        "tests/test_wal_writer.py": TEST_TEMPLATE.replace("{{BOUND}}", str(retry_bound)),
    }


TREE_V2133 = _build_tree("v2.13.3", WAL_WRITER_V2134, 1000, 3)
TREE_V2134 = _build_tree("v2.13.4", WAL_WRITER_V2134, 1000, 3)
TREE_V2140 = _build_tree("v2.14.0", WAL_WRITER_V2140, 0, 8)


# ---------------------------------------------------------------------------
# Pure helpers
# ---------------------------------------------------------------------------

def _blob_sha(text: str) -> str:
    data = text.encode("utf-8")
    header = ("blob " + str(len(data)) + "\0").encode("utf-8")
    return hashlib.sha1(header + data).hexdigest()


def _tree_sha(files: Dict[str, str]) -> str:
    payload = "".join("100644 " + path + "\0" + _blob_sha(files[path]) + "\n" for path in sorted(files))
    header = ("tree " + str(len(payload.encode("utf-8"))) + "\0").encode("utf-8")
    return hashlib.sha1(header + payload.encode("utf-8")).hexdigest()


def _commit_sha(parents: List[str], tree_sha: str, message: str, when: str, nonce: int) -> str:
    body = (
        "tree " + tree_sha + "\n"
        + "".join("parent " + parent + "\n" for parent in parents)
        + "author Release Engineer <release.engineer@northstar.example> " + when + "\n"
        + "committer Release Engineer <release.engineer@northstar.example> " + when + "\n"
        + "nonce " + str(nonce) + "\n\n"
        + message
    )
    header = ("commit " + str(len(body.encode("utf-8"))) + "\0").encode("utf-8")
    return hashlib.sha1(header + body.encode("utf-8")).hexdigest()


def _fingerprint(files: Dict[str, str]) -> str:
    payload = "\n".join(path + " " + _blob_sha(files[path]) for path in sorted(files))
    return "sha256:" + hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _dir_paths(files: Dict[str, str]) -> List[str]:
    dirs = []
    seen = {}
    for path in sorted(files):
        parts = path.split("/")[:-1]
        for index in range(1, len(parts) + 1):
            candidate = "/".join(parts[:index])
            if candidate not in seen:
                seen[candidate] = True
                dirs.append(candidate)
    return sorted(dirs)


def _error(code: str, message: str, field: Optional[str] = None, **extra) -> dict:
    body = {"code": code, "message": message}
    if field is not None:
        body["field"] = field
    body.update(extra)
    return {"error": body}


def _is_int(value) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _unified(path: str, old_text: Optional[str], new_text: Optional[str], context: int, status: str) -> str:
    old_lines = old_text.splitlines(keepends=True) if old_text is not None else []
    new_lines = new_text.splitlines(keepends=True) if new_text is not None else []
    header = ["diff --git a/" + path + " b/" + path + "\n"]
    if status == "added":
        header.append("new file mode 100644\n")
        fromfile = "/dev/null"
        tofile = "b/" + path
    elif status == "deleted":
        header.append("deleted file mode 100644\n")
        fromfile = "a/" + path
        tofile = "/dev/null"
    else:
        header.append("index " + _blob_sha(old_text or "")[:7] + ".." + _blob_sha(new_text or "")[:7] + " 100644\n")
        fromfile = "a/" + path
        tofile = "b/" + path
    body = list(
        difflib.unified_diff(old_lines, new_lines, fromfile=fromfile, tofile=tofile, n=context, lineterm="\n")
    )
    return "".join(header + body)


def _diff_counts(patch: str) -> Tuple[int, int]:
    additions = 0
    deletions = 0
    for line in patch.splitlines():
        if line.startswith("+") and not line.startswith("+++"):
            additions += 1
        elif line.startswith("-") and not line.startswith("---"):
            deletions += 1
    return additions, deletions


def _parse_instant(value: str) -> datetime:
    text = value.strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    parsed = datetime.fromisoformat(text)
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed


def _denver_now(config) -> Tuple[datetime, str]:
    moment = _parse_instant(config.current_time).astimezone(DENVER_OFFSET)
    return moment, moment.isoformat(timespec="seconds")


# ---------------------------------------------------------------------------
# State models
# ---------------------------------------------------------------------------

class Identity(BaseModel):
    """Git author or committer identity."""

    name: str = Field(description="Display name of the identity.")
    email: str = Field(description="Email address of the identity.")


class Commit(BaseModel):
    """Immutable Git commit object."""

    sha: str = Field(description="Full 40-lowercase-hex commit object name.")
    short_sha: str = Field(description="Unique abbreviated display prefix.")
    parents: List[str] = Field(default_factory=list, description="Full SHAs of parent commits.")
    tree_sha: str = Field(description="Full 40-hex SHA of the commit tree object.")
    author: Identity = Field(description="Author identity.")
    committer: Identity = Field(description="Committer identity.")
    authored_at: str = Field(description="ISO-8601 author timestamp with numeric offset.")
    committed_at: str = Field(description="ISO-8601 committer timestamp with numeric offset.")
    subject: str = Field(description="First line of the commit message.")
    message: str = Field(description="Full commit message.")
    tags: List[str] = Field(default_factory=list, description="Tag names pointing at this commit.")


class TreeEntry(BaseModel):
    """One file blob at a revision or in the mutable working tree."""

    entry_id: str = Field(description="Storage key, <revision>::<path>.")
    path: str = Field(description="Repo-relative path without a leading slash.")
    revision: str = Field(description="Full commit SHA or working_tree.")
    type: Literal["file", "dir"] = Field(description="file or dir.")
    mode: str = Field(description="Git mode such as 100644 or 040000.")
    size_bytes: int = Field(description="Blob size in bytes.")
    blob_sha: Optional[str] = Field(default=None, description="Git blob SHA-1, null for directories.")
    content: Optional[str] = Field(default=None, description="UTF-8 file text, null for directories.")


class Repository(BaseModel):
    """Root of the virtual monorepo."""

    root_path: str = Field(default=ROOT_PATH, description="Repository root used to normalize every path argument.")
    default_branch: str = Field(default=DEFAULT_BRANCH, description="Branch HEAD resolves to.")
    head_sha: str = Field(default=V2140_SHA, description="Commit at the tip of the default branch.")
    branches: Dict[str, str] = Field(default_factory=lambda: {DEFAULT_BRANCH: V2140_SHA},
                                     description="Branch name to full commit SHA.")
    tags: Dict[str, str] = Field(default_factory=lambda: {"v2.14.0": V2140_SHA, "v2.13.4": V2134_SHA},
                                 description="Lightweight tag name to full commit SHA.")
    working_tree_version: int = Field(default=0, description="Monotonic working-tree version incremented by each write.")
    working_tree_fingerprint: str = Field(default_factory=lambda: _fingerprint(TREE_V2140),
                                          description="SHA-256 over sorted working-tree path/blob pairs.")


class CheckResult(BaseModel):
    """One row of a repository check run."""

    check_id: Literal["py-syntax", "wal-autocheckpoint", "manifest-pinning", "staging-gate"] = Field(
        description="Check identifier."
    )
    status: Literal["passed", "failed", "skipped"] = Field(description="Outcome of the check.")
    message: str = Field(description="Human-readable outcome detail.")
    path: Optional[str] = Field(default=None, description="Offending path, if any.")
    lineno: Optional[int] = Field(default=None, description="Offending 1-based line number, if any.")


class RepoCheckRun(BaseModel):
    """Recorded deterministic check result that gates hotfix staging."""

    check_run_id: str = Field(description="Monotonic run identifier such as rc-000001.")
    revision: str = Field(description="Full commit SHA checked or working_tree.")
    tree_fingerprint: str = Field(description="Fingerprint of the checked tree.")
    tree_version: int = Field(description="Working-tree version at run time; 0 for commit runs.")
    started_at: str = Field(description="current_time rendered with the America/Denver offset.")
    overall: Literal["passed", "failed"] = Field(description="passed when no result failed.")
    results: List[CheckResult] = Field(description="Per-check rows.")
    created_by: str = Field(default="release-engineer", description="Fixed operator identity.")


class HotfixStaging(BaseModel):
    """Staged hotfix branch record; always staged, never deployed here."""

    branch: str = Field(description="Hotfix branch name.")
    base_sha: str = Field(description="Original base commit SHA for the cumulative staged change.")
    head_sha: str = Field(description="Latest staged commit SHA at the hotfix branch tip.")
    tag: str = Field(description="Staging tag, v plus version.")
    version: str = Field(description="Staged semantic version.")
    files_changed: List[str] = Field(description="Repo-relative paths changed cumulatively from base_sha.")
    diff: str = Field(description="Cumulative unified diff from base_sha to the staged tree.")
    check_run_id: str = Field(description="Passing RepoCheckRun consumed for this staging.")
    status: Literal["staged"] = Field(default="staged", description="Always staged in this member.")
    tag_moved: bool = Field(default=False, description="True when a correction moved the staging tag.")
    created_at: str = Field(description="current_time rendered with the America/Denver offset.")


class PythonSymbol(BaseModel):
    """On-demand AST symbol record produced by real ast.parse."""

    path: str = Field(description="Repo-relative Python file path.")
    revision: str = Field(description="Revision label the symbol was parsed from.")
    name: str = Field(description="Symbol name from the AST node.")
    qualname: str = Field(description="Dotted qualified name.")
    kind: Literal["class", "function", "async_function", "method", "constant", "assignment", "import"] = Field(
        description="Symbol kind."
    )
    lineno: int = Field(description="1-based starting line.")
    col_offset: int = Field(description="0-based starting column.")
    end_lineno: int = Field(description="1-based ending line.")
    end_col_offset: int = Field(description="0-based ending column.")
    signature: Optional[List[str]] = Field(default=None, description="Parameter names, or null.")
    value: Optional[Union[str, int, float, bool]] = Field(default=None, description="Scalar literal value, or null.")
    annotation: Optional[str] = Field(default=None, description="Rendered annotation, or null.")
    decorators: List[str] = Field(default_factory=list, description="Rendered decorator expressions.")


def _default_commits() -> Dict[str, Commit]:
    priya = {"name": "Priya Raman", "email": "priya.raman@northstar.example"}
    maya = {"name": "Maya Chen", "email": "maya.chen@northstar.example"}
    commits = [
        Commit(
            sha=V2133_SHA,
            short_sha=V2133_SHA[:7],
            parents=[],
            tree_sha=_tree_sha(TREE_V2133),
            author=priya,
            committer=priya,
            authored_at="2026-07-27T15:02:00-06:00",
            committed_at="2026-07-27T15:02:00-06:00",
            subject="release: v2.13.3",
            message="release: v2.13.3",
            tags=[],
        ),
        Commit(
            sha=V2134_SHA,
            short_sha=V2134_SHA[:7],
            parents=[V2133_SHA],
            tree_sha=_tree_sha(TREE_V2134),
            author=priya,
            committer=priya,
            authored_at="2026-08-03T11:24:00-06:00",
            committed_at="2026-08-03T11:24:00-06:00",
            subject="release: v2.13.4",
            message="release: v2.13.4",
            tags=["v2.13.4"],
        ),
        Commit(
            sha=V2140_SHA,
            short_sha=V2140_SHA[:7],
            parents=[V2134_SHA],
            tree_sha=_tree_sha(TREE_V2140),
            author=maya,
            committer=maya,
            authored_at="2026-08-16T16:41:00-06:00",
            committed_at="2026-08-16T16:41:00-06:00",
            subject="perf(wal): reduce checkpoint stalls under load",
            message=(
                "perf(wal): reduce checkpoint stalls under load\n\n"
                "Disable automatic WAL checkpointing and raise the retry ceiling so large\n"
                "ledger writes are not interrupted by background checkpoints."
            ),
            tags=["v2.14.0"],
        ),
    ]
    return {commit.sha: commit for commit in commits}


def _default_entries() -> Dict[str, TreeEntry]:
    entries: Dict[str, TreeEntry] = {}
    for revision, files in (
        (V2133_SHA, TREE_V2133),
        (V2134_SHA, TREE_V2134),
        (V2140_SHA, TREE_V2140),
        (WORKING_TREE, TREE_V2140),
    ):
        for path in sorted(files):
            text = files[path]
            entry_id = revision + "::" + path
            entries[entry_id] = TreeEntry(
                entry_id=entry_id,
                path=path,
                revision=revision,
                type="file",
                mode="100644",
                size_bytes=len(text.encode("utf-8")),
                blob_sha=_blob_sha(text),
                content=text,
            )
    return entries


class MainModel(BaseModel):
    """Complete RepoASTBox state."""

    repository: Repository = Field(default_factory=Repository, description="Repository root and refs.")
    commits: Dict[str, Commit] = Field(default_factory=_default_commits, description="Commit store keyed by full SHA.")
    entries: Dict[str, TreeEntry] = Field(default_factory=_default_entries,
                                          description="File blobs keyed by <revision>::<path>.")
    check_runs: Dict[str, RepoCheckRun] = Field(default_factory=dict, description="Append-only check run log.")
    hotfix_stagings: Dict[str, HotfixStaging] = Field(default_factory=dict,
                                                      description="Staged hotfix records keyed by branch.")
    check_seq: int = Field(default=0, description="Last issued check run sequence number.")
    current_time: str = Field(default="2026-08-18T15:00:00+00:00", description="Current instant, owned by the runtime.")


AUTHORING_POLICY = {
    "seed": [
        "/repository",
        "/commits",
        "/entries",
        "/check_runs",
        "/hotfix_stagings",
        "/check_seq",
    ],
    "advance": [],
    "protected": [
        "/current_time",
        "/repository/root_path",
        "/repository/default_branch",
        "/repository/head_sha",
        "/repository/working_tree_version",
        "/commits/*/sha",
        "/commits/*/parents",
        "/commits/*/authored_at",
        "/check_seq",
    ],
    "collections": {
        "/commits": {"key": "sha"},
        "/check_runs": {"key": "check_run_id", "counter": "/check_seq", "counter_prefix": "rc-"},
        "/hotfix_stagings": {"key": "branch"},
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Validate cross-record invariants the host lets Seed and Advance author."""
    commits = after.get("commits") or {}
    entries = after.get("entries") or {}
    repository = after.get("repository") or {}
    check_runs = after.get("check_runs") or {}
    stagings = after.get("hotfix_stagings") or {}

    shas = set(commits)
    for sha, commit in commits.items():
        if commit.get("sha") != sha:
            raise ValueError(
                "commit " + str(sha) + " field 'sha' is " + repr(commit.get("sha"))
                + "; a commit must be stored under its own full 40-hex sha"
            )
        if not re.fullmatch(r"[0-9a-f]{40}", str(sha)):
            raise ValueError(
                "commit " + str(sha) + " field 'sha' must be a 40-character lowercase hex object name"
            )
        if commit.get("short_sha") != str(sha)[:7]:
            raise ValueError(
                "commit " + str(sha) + " field 'short_sha' is " + repr(commit.get("short_sha"))
                + "; store the first 7 hex characters of the sha"
            )
        for parent in commit.get("parents") or []:
            if parent not in shas:
                raise ValueError(
                    "commit " + str(sha) + " field 'parents' references unknown commit " + str(parent)
                    + "; every parent must name a commit present under /commits"
                )

    branches = repository.get("branches") or {}
    tags = repository.get("tags") or {}
    for name, sha in branches.items():
        if sha not in shas:
            raise ValueError(
                "branch " + str(name) + " field 'head' is " + repr(sha)
                + "; it must name a commit present under /commits"
            )
    for name, sha in tags.items():
        if sha not in shas:
            raise ValueError(
                "tag " + str(name) + " field 'target' is " + repr(sha)
                + "; it must name a commit present under /commits"
            )
    default_branch = repository.get("default_branch")
    if branches.get(default_branch) != repository.get("head_sha"):
        raise ValueError(
            "repository field 'head_sha' is " + repr(repository.get("head_sha"))
            + " but branch " + str(default_branch) + " points at " + repr(branches.get(default_branch))
            + "; head_sha must equal the tip of the default branch"
        )

    for key, entry in entries.items():
        revision = entry.get("revision")
        if revision != WORKING_TREE and revision not in shas:
            raise ValueError(
                "entry " + str(key) + " field 'revision' is " + repr(revision)
                + "; use working_tree or a commit sha present under /commits"
            )
        if key != str(revision) + "::" + str(entry.get("path")):
            raise ValueError(
                "entry " + str(key) + " field 'path' is " + repr(entry.get("path"))
                + "; store each entry as <revision>::<path>"
            )
        text = entry.get("content") or ""
        expected_blob = _blob_sha(text)
        if entry.get("blob_sha") != expected_blob:
            raise ValueError(
                "entry " + str(key) + " field 'blob_sha' is " + repr(entry.get("blob_sha"))
                + "; the Git blob hash of the stored content is " + expected_blob
            )
        if entry.get("size_bytes") != len(text.encode("utf-8")):
            raise ValueError(
                "entry " + str(key) + " field 'size_bytes' is " + repr(entry.get("size_bytes"))
                + "; the stored UTF-8 content is " + str(len(text.encode("utf-8"))) + " bytes"
            )

    working_files = {
        entry.get("path"): (entry.get("content") or "")
        for entry in entries.values()
        if entry.get("revision") == WORKING_TREE
    }
    expected_fingerprint = _fingerprint(working_files)
    if repository.get("working_tree_fingerprint") != expected_fingerprint:
        raise ValueError(
            "repository field 'working_tree_fingerprint' is " + repr(repository.get("working_tree_fingerprint"))
            + "; the current working tree hashes to " + expected_fingerprint
        )

    for check_id, run in check_runs.items():
        if run.get("check_run_id") != check_id:
            raise ValueError(
                "check run " + str(check_id) + " field 'check_run_id' is " + repr(run.get("check_run_id"))
                + "; store each run under its own check_run_id"
            )
        revision = run.get("revision")
        if revision != WORKING_TREE and revision not in shas:
            raise ValueError(
                "check run " + str(check_id) + " field 'revision' is " + repr(revision)
                + "; use working_tree or a commit sha present under /commits"
            )

    for name, staging in stagings.items():
        if staging.get("branch") != name:
            raise ValueError(
                "staging " + str(name) + " field 'branch' is " + repr(staging.get("branch"))
                + "; store each staging under its own branch name"
            )
        head_sha = staging.get("head_sha")
        if head_sha not in shas:
            raise ValueError(
                "staging " + str(name) + " field 'head_sha' is " + repr(head_sha)
                + "; it must name a commit present under /commits"
            )
        if staging.get("base_sha") not in shas:
            raise ValueError(
                "staging " + str(name) + " field 'base_sha' is " + repr(staging.get("base_sha"))
                + "; it must name a commit present under /commits"
            )
        if branches.get(name) != head_sha:
            raise ValueError(
                "staging " + str(name) + " field 'branch' must have branch " + str(name)
                + " pointing at head_sha " + str(head_sha) + ", found " + repr(branches.get(name))
            )
        if tags.get(staging.get("tag")) != head_sha:
            raise ValueError(
                "staging " + str(name) + " field 'tag' is " + repr(staging.get("tag"))
                + "; tag " + str(staging.get("tag")) + " must point at head_sha " + str(head_sha)
            )
        if staging.get("check_run_id") not in check_runs:
            raise ValueError(
                "staging " + str(name) + " field 'check_run_id' is " + repr(staging.get("check_run_id"))
                + "; it must name a run present under /check_runs"
            )
        if staging.get("status") != "staged":
            raise ValueError(
                "staging " + str(name) + " field 'status' is " + repr(staging.get("status"))
                + "; RepoASTBox staging records are always staged"
            )

    before_commits = before.get("commits") or {}
    for sha, old_commit in before_commits.items():
        new_commit = commits.get(sha)
        if new_commit is None:
            raise ValueError("commit " + str(sha) + " was removed; existing commits are immutable")
        if new_commit != old_commit:
            changed = [key for key in old_commit if old_commit.get(key) != new_commit.get(key)]
            field = changed[0] if changed else "message"
            raise ValueError(
                "commit " + str(sha) + " field " + repr(field)
                + " changed; existing commits are immutable - create a new commit instead"
            )
    before_entries = before.get("entries") or {}
    for key, old_entry in before_entries.items():
        if old_entry.get("revision") == WORKING_TREE:
            continue
        new_entry = entries.get(key)
        if new_entry is None:
            raise ValueError("entry " + str(key) + " was removed; committed tree entries are immutable")
        if new_entry != old_entry:
            raise ValueError("entry " + str(key) + " changed; committed tree entries are immutable")


# ---------------------------------------------------------------------------
# Environment
# ---------------------------------------------------------------------------

class RepoASTBox:
    """Virtual Git monorepo, AST analyzer, edit surface, check runner and hotfix stager."""

    def __init__(self, config: dict):
        self.config = MainModel(**config)

    # -- internal helpers ---------------------------------------------------

    def _resolve_commit(self, ref, field: str = "ref"):
        if not isinstance(ref, str) or not ref.strip():
            return None, _error("unknown_revision", "revision must be a non-empty string", field)
        token = ref.strip()
        if token.endswith("^{}"):
            token = token[:-3]
        if token == "HEAD":
            sha = self.config.repository.branches.get(self.config.repository.default_branch)
            if sha is None:
                return None, _error("unknown_revision", "HEAD does not resolve to a branch tip", field)
            return sha, None
        if token in self.config.repository.branches:
            return self.config.repository.branches[token], None
        if token in self.config.repository.tags:
            return self.config.repository.tags[token], None
        if token in self.config.commits:
            return token, None
        lowered = token.lower()
        if re.fullmatch(r"[0-9a-f]{4,39}", lowered):
            matches = sorted(sha for sha in self.config.commits if sha.startswith(lowered))
            if len(matches) == 1:
                return matches[0], None
            if len(matches) > 1:
                return None, _error(
                    "ambiguous_revision",
                    "abbreviated revision " + token + " matches " + str(len(matches)) + " commits",
                    field,
                    candidates=matches,
                )
        return None, _error("unknown_revision", "revision " + token + " is not known", field)

    def _resolve_revision_arg(self, revision, field: str = "revision"):
        if not isinstance(revision, str) or not revision.strip():
            return None, _error("unknown_revision", "revision must be a non-empty string", field)
        token = revision.strip()
        if token == WORKING_TREE:
            return WORKING_TREE, None
        sha, err = self._resolve_commit(token, field)
        if err:
            return None, err
        return sha, None

    def _normalize_path(self, raw):
        if not isinstance(raw, str):
            return None, _error("invalid_path", "path must be a string", "path")
        text = raw.strip()
        root = self.config.repository.root_path
        if text == root:
            return "", None
        if text.startswith(root + "/"):
            text = text[len(root) + 1:]
        text = text.lstrip("/")
        parts = []
        for part in text.split("/"):
            if part in ("", "."):
                continue
            if part == "..":
                return None, _error(
                    "path_outside_repository", "path " + repr(raw) + " escapes the repository root", "path"
                )
            parts.append(part)
        return "/".join(parts), None

    def _files_at(self, revision: str) -> Dict[str, str]:
        return {
            entry.path: (entry.content or "")
            for entry in self.config.entries.values()
            if entry.revision == revision
        }

    def _install(self, candidate: MainModel) -> None:
        candidate.repository.working_tree_fingerprint = _fingerprint(
            {
                entry.path: (entry.content or "")
                for entry in candidate.entries.values()
                if entry.revision == WORKING_TREE
            }
        )
        self.config = MainModel(**candidate.model_dump())

    def _commit_view(self, commit: Commit) -> dict:
        return {
            "sha": commit.sha,
            "short_sha": commit.short_sha,
            "parents": list(commit.parents),
            "author": {"name": commit.author.name, "email": commit.author.email},
            "committer": {"name": commit.committer.name, "email": commit.committer.email},
            "authored_at": commit.authored_at,
            "committed_at": commit.committed_at,
            "subject": commit.subject,
            "message": commit.message,
            "tags": list(commit.tags),
        }

    def _commit_touches(self, commit: Commit, wanted: str) -> bool:
        parent_files = self._files_at(commit.parents[0]) if commit.parents else {}
        files = self._files_at(commit.sha)
        for path in set(files) | set(parent_files):
            if path == wanted or path.startswith(wanted + "/"):
                if files.get(path) != parent_files.get(path):
                    return True
        return False

    def _collect_symbols(self, path: str, revision_label: str, text: str):
        try:
            module = ast.parse(text, filename=path)
        except SyntaxError as exc:
            return [], {"path": path, "lineno": exc.lineno, "message": exc.msg}
        symbols: List[PythonSymbol] = []

        def emit(node, name: str, qualname: str, kind: str, signature=None, value=None, annotation=None):
            symbols.append(
                PythonSymbol(
                    path=path,
                    revision=revision_label,
                    name=name,
                    qualname=qualname,
                    kind=kind,
                    lineno=getattr(node, "lineno", 0),
                    col_offset=getattr(node, "col_offset", 0),
                    end_lineno=getattr(node, "end_lineno", getattr(node, "lineno", 0)) or 0,
                    end_col_offset=getattr(node, "end_col_offset", getattr(node, "col_offset", 0)) or 0,
                    signature=signature,
                    value=value,
                    annotation=annotation,
                    decorators=[ast.unparse(d) for d in getattr(node, "decorator_list", [])],
                )
            )

        def function_signature(node):
            names: List[str] = []
            for arg in list(node.args.posonlyargs) + list(node.args.args):
                names.append(arg.arg)
            if node.args.vararg is not None:
                names.append("*" + node.args.vararg.arg)
            for arg in node.args.kwonlyargs:
                names.append(arg.arg)
            if node.args.kwarg is not None:
                names.append("**" + node.args.kwarg.arg)
            return names

        def constant_value(node):
            if isinstance(node, ast.Constant):
                raw = node.value
                if raw is None or isinstance(raw, (str, int, float, bool)):
                    return raw
            return None

        def assignment_kind(value_node):
            return "constant" if isinstance(value_node, ast.Constant) else "assignment"

        for node in module.body:
            if isinstance(node, ast.ClassDef):
                emit(node, node.name, node.name, "class")
                for child in node.body:
                    if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)):
                        emit(
                            child,
                            child.name,
                            node.name + "." + child.name,
                            "method",
                            signature=function_signature(child),
                        )
            elif isinstance(node, ast.FunctionDef):
                emit(node, node.name, node.name, "function", signature=function_signature(node))
            elif isinstance(node, ast.AsyncFunctionDef):
                emit(node, node.name, node.name, "async_function", signature=function_signature(node))
            elif isinstance(node, ast.Assign):
                for target in node.targets:
                    if isinstance(target, ast.Name):
                        emit(
                            node,
                            target.id,
                            target.id,
                            assignment_kind(node.value),
                            value=constant_value(node.value),
                        )
            elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
                emit(
                    node,
                    node.target.id,
                    node.target.id,
                    assignment_kind(node.value) if node.value is not None else "assignment",
                    value=constant_value(node.value) if node.value is not None else None,
                    annotation=ast.unparse(node.annotation),
                )
            elif isinstance(node, ast.Import):
                for imported in node.names:
                    bound_name = getattr(imported, "asname", None)
                    name = bound_name or imported.name.split(".")[0]
                    emit(node, name, name, "import")
            elif isinstance(node, ast.ImportFrom):
                for imported in node.names:
                    bound_name = getattr(imported, "asname", None)
                    name = bound_name or imported.name
                    emit(node, name, name, "import")
        return symbols, None

    # -- checks -------------------------------------------------------------

    def _check_py_syntax(self, files: Dict[str, str]) -> CheckResult:
        failures = []
        scanned = 0
        for path in sorted(files):
            if not path.endswith(".py"):
                continue
            scanned += 1
            try:
                compile(files[path], path, "exec")
            except SyntaxError as exc:
                failures.append((path, exc.lineno, exc.msg))
        if failures:
            path, lineno, message = failures[0]
            return CheckResult(
                check_id="py-syntax",
                status="failed",
                message=str(len(failures)) + " Python file(s) do not compile; first failure: " + message,
                path=path,
                lineno=lineno,
            )
        return CheckResult(
            check_id="py-syntax",
            status="passed",
            message=str(scanned) + " Python file(s) compile",
        )

    def _check_wal(self, files: Dict[str, str]) -> CheckResult:
        path = "src/storage/wal_writer.py"
        text = files.get(path)
        if text is None:
            return CheckResult(
                check_id="wal-autocheckpoint",
                status="failed",
                message="src/storage/wal_writer.py is missing",
                path=path,
            )
        try:
            module = ast.parse(text, filename=path)
        except SyntaxError as exc:
            return CheckResult(
                check_id="wal-autocheckpoint",
                status="failed",
                message="src/storage/wal_writer.py does not parse: " + str(exc.msg),
                path=path,
                lineno=exc.lineno,
            )
        found = None
        for node in module.body:
            targets = []
            value_node = None
            if isinstance(node, ast.Assign):
                targets = [target for target in node.targets if isinstance(target, ast.Name)]
                value_node = node.value
            elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
                targets = [node.target]
                value_node = node.value
            for target in targets:
                if target.id != "wal_autocheckpoint":
                    continue
                value = None
                if (
                    isinstance(value_node, ast.Constant)
                    and isinstance(value_node.value, int)
                    and not isinstance(value_node.value, bool)
                ):
                    value = value_node.value
                rendered = ast.unparse(value_node) if value_node is not None else "None"
                found = (value, getattr(node, "lineno", 1), rendered)
        if found is None:
            return CheckResult(
                check_id="wal-autocheckpoint",
                status="failed",
                message="module-level wal_autocheckpoint assignment not found in src/storage/wal_writer.py",
                path=path,
            )
        value, lineno, rendered = found
        if value != 1000:
            return CheckResult(
                check_id="wal-autocheckpoint",
                status="failed",
                message="wal_autocheckpoint must be 1000; found " + rendered,
                path=path,
                lineno=lineno,
            )
        return CheckResult(
            check_id="wal-autocheckpoint",
            status="passed",
            message="wal_autocheckpoint is 1000",
            path=path,
            lineno=lineno,
        )

    def _check_manifests(self, files: Dict[str, str]) -> CheckResult:
        problems = []
        problem_path = None
        values_path = "helm/checkout-gateway/values.yaml"
        values = files.get(values_path)
        if values is None:
            problems.append("helm/checkout-gateway/values.yaml is missing")
            problem_path = problem_path or values_path
        elif not re.search(r"(?m)^\s*tag:\s*[\"']?(v\d+\.\d+\.\d+)[\"']?\s*$", values):
            problems.append("helm/checkout-gateway/values.yaml must pin image.tag to a vX.Y.Z release")
            problem_path = problem_path or values_path
        deployment_path = "k8s/checkout-prod/deployment.yaml"
        deployment = files.get(deployment_path)
        if deployment is None:
            problems.append("k8s/checkout-prod/deployment.yaml is missing")
            problem_path = problem_path or deployment_path
        else:
            if not re.search(r"(?m)^kind:\s*Deployment\s*$", deployment):
                problems.append("k8s/checkout-prod/deployment.yaml must declare kind: Deployment")
                problem_path = problem_path or deployment_path
            if not re.search(r"(?m)^\s*name:\s*checkout-gateway\s*$", deployment):
                problems.append("k8s/checkout-prod/deployment.yaml must name checkout-gateway")
                problem_path = problem_path or deployment_path
            if not re.search(r"(?m)^\s*image:\s*\S+:v\d+\.\d+\.\d+\s*$", deployment):
                problems.append("k8s/checkout-prod/deployment.yaml must pin a vX.Y.Z image tag")
                problem_path = problem_path or deployment_path
        cron_path = "k8s/checkout-prod/cronjob-wal-log-compactor.yaml"
        cron = files.get(cron_path)
        if cron is None:
            problems.append("k8s/checkout-prod/cronjob-wal-log-compactor.yaml is missing")
            problem_path = problem_path or cron_path
        else:
            if not re.search(r"(?m)^kind:\s*CronJob\s*$", cron):
                problems.append("k8s/checkout-prod/cronjob-wal-log-compactor.yaml must declare kind: CronJob")
                problem_path = problem_path or cron_path
            match = re.search(r"(?m)^\s*schedule:\s*[\"']?([^\"'\n]+)", cron)
            if match is None or not match.group(1).strip():
                problems.append("k8s/checkout-prod/cronjob-wal-log-compactor.yaml must define a non-empty schedule")
                problem_path = problem_path or cron_path
        if problems:
            return CheckResult(
                check_id="manifest-pinning",
                status="failed",
                message="; ".join(problems),
                path=problem_path,
            )
        return CheckResult(
            check_id="manifest-pinning",
            status="passed",
            message="manifests pin a vX.Y.Z image tag and define a CronJob schedule",
        )

    def _check_staging_gate(self, files: Dict[str, str]) -> CheckResult:
        violations = []
        for path in sorted(files):
            text = files[path]
            lowered = text.lower()
            if path.startswith("migrations/") or path.endswith(".sql"):
                if re.search(r"\bdrop\s+(table|index)\b", lowered) or re.search(r"\btruncate\s+table\b", lowered):
                    violations.append((path, "destructive SQL (DROP/TRUNCATE) under " + path))
            if path.startswith("k8s/"):
                if re.search(r"delete[^\n]*pvc-ledger-wal-01", lowered) or re.search(
                    r"pvc-ledger-wal-01[^\n]*delete", lowered
                ):
                    violations.append((path, "deletion of pvc-ledger-wal-01 under " + path))
        baseline = self._files_at(self.config.repository.head_sha)
        baseline_pvc = [
            path
            for path in baseline
            if path.startswith("k8s/") and "pvc-ledger-wal-01" in baseline[path]
        ]
        current_pvc = [
            path
            for path in files
            if path.startswith("k8s/") and "pvc-ledger-wal-01" in files[path]
        ]
        if baseline_pvc and not current_pvc:
            violations.append((baseline_pvc[0], "removal of pvc-ledger-wal-01 from k8s manifests"))
        if violations:
            path, message = violations[0]
            return CheckResult(
                check_id="staging-gate",
                status="failed",
                message=message + "; destructive PVC deletion and ledger_events DROP/TRUNCATE are forbidden",
                path=path,
            )
        return CheckResult(
            check_id="staging-gate",
            status="passed",
            message="no destructive SQL or PVC deletion introduced",
        )

    def _run_checks(self, files: Dict[str, str], selected: List[str]) -> List[CheckResult]:
        results: List[CheckResult] = []
        for check_id in CHECK_CATALOGUE:
            if check_id not in selected:
                continue
            if check_id == "py-syntax":
                results.append(self._check_py_syntax(files))
            elif check_id == "wal-autocheckpoint":
                results.append(self._check_wal(files))
            elif check_id == "manifest-pinning":
                results.append(self._check_manifests(files))
            elif check_id == "staging-gate":
                results.append(self._check_staging_gate(files))
        return results

    # -- tools --------------------------------------------------------------

    @tool
    def git_log_commits(self, ref: str = "HEAD", max_count: int = 20, path: Optional[str] = None) -> dict:
        """List commit history newest-first from a ref in the virtual monorepo.

        Args:
            ref: Commit-ish to start from: HEAD, a branch, a tag, a full SHA, or a unique abbreviated SHA. Defaults to HEAD.
            max_count: Maximum commits to return, 1-100. Defaults to 20.
            path: Optional repo-relative path filter; only commits whose diff against their first parent touches the path are returned.

        Returns:
            A dict with ref, resolved_sha, commits (sha, short_sha, parents, author, committer, authored_at, committed_at, subject, message, tags), count, and truncated.
        """
        if not _is_int(max_count):
            return _error("invalid_max_count", "max_count must be an integer", "max_count")
        if max_count < 1 or max_count > 100:
            return _error("invalid_max_count", "max_count must be between 1 and 100", "max_count")
        sha, err = self._resolve_commit(ref, "ref")
        if err:
            return err
        wanted = None
        if path is not None:
            wanted, perr = self._normalize_path(path)
            if perr:
                return perr
            if not wanted:
                return _error("invalid_path", "path must name a file or directory inside the repository", "path")
        history = []
        cursor = sha
        while cursor is not None:
            commit = self.config.commits[cursor]
            if wanted is None or self._commit_touches(commit, wanted):
                history.append(commit)
            cursor = commit.parents[0] if commit.parents else None
        selected = history[:max_count]
        label = ref.strip() if isinstance(ref, str) else str(ref)
        if label == "HEAD":
            display = self.config.repository.default_branch
        elif label in self.config.repository.branches or label in self.config.repository.tags:
            display = label
        else:
            display = sha
        return {
            "ref": display,
            "resolved_sha": sha,
            "commits": [self._commit_view(commit) for commit in selected],
            "count": len(selected),
            "truncated": len(history) > len(selected),
        }

    @tool
    def git_diff_revisions(
        self,
        base: str,
        head: str = "HEAD",
        path: Optional[str] = None,
        context_lines: int = 3,
    ) -> dict:
        """Diff two commits in the virtual monorepo and return Git unified patches.

        Args:
            base: Base commit-ish: full or unique abbreviated SHA, branch, or tag. working_tree is not accepted.
            head: Head commit-ish; defaults to HEAD.
            path: Optional repo-relative file or directory prefix filter.
            context_lines: Unified-diff context lines, 0-20. Defaults to 3.

        Returns:
            A dict with base_sha, head_sha, files (path, status, additions, deletions, binary, patch), stats, and truncated. Identical revisions return an empty file list.
        """
        if not _is_int(context_lines) or context_lines < 0 or context_lines > 20:
            return _error("invalid_context_lines", "context_lines must be an integer between 0 and 20", "context_lines")
        if isinstance(base, str) and base.strip() == WORKING_TREE:
            return _error("unknown_revision", "git_diff_revisions does not accept working_tree; use diff_files", "base")
        base_sha, berr = self._resolve_commit(base, "base")
        if berr:
            return berr
        head_sha, herr = self._resolve_commit(head, "head")
        if herr:
            return herr
        wanted = None
        if path is not None:
            wanted, perr = self._normalize_path(path)
            if perr:
                return perr
        base_files = self._files_at(base_sha)
        head_files = self._files_at(head_sha)
        rows = []
        additions_total = 0
        deletions_total = 0
        for changed_path in sorted(set(base_files) | set(head_files)):
            if wanted is not None and not (
                changed_path == wanted or changed_path.startswith(wanted + "/")
            ):
                continue
            old_text = base_files.get(changed_path)
            new_text = head_files.get(changed_path)
            if old_text == new_text:
                continue
            if old_text is None:
                status = "added"
            elif new_text is None:
                status = "deleted"
            else:
                status = "modified"
            patch = _unified(changed_path, old_text, new_text, context_lines, status)
            additions, deletions = _diff_counts(patch)
            additions_total += additions
            deletions_total += deletions
            rows.append(
                {
                    "path": changed_path,
                    "status": status,
                    "additions": additions,
                    "deletions": deletions,
                    "binary": False,
                    "patch": patch,
                }
            )
        return {
            "base_sha": base_sha,
            "head_sha": head_sha,
            "files": rows,
            "stats": {
                "files_changed": len(rows),
                "additions": additions_total,
                "deletions": deletions_total,
            },
            "truncated": False,
        }

    @tool
    def ast_symbol_search(
        self,
        query: str,
        path: str = "src",
        revision: str = "working_tree",
        kinds: Optional[List[Literal["class", "function", "async_function", "method", "constant", "assignment", "import"]]] = None,
    ) -> dict:
        """Search Python symbols and module assignments with real ast.parse.

        Args:
            query: Case-sensitive exact symbol name or dotted qualified name; a qualname prefix such as WALWriter finds its methods. Regex and wildcards are rejected.
            path: Repo-relative file or directory to scan; defaults to src.
            revision: Commit-ish or working_tree to parse; defaults to working_tree.
            kinds: Optional subset of class, function, async_function, method, constant, assignment, import.

        Returns:
            A dict with symbols (path, revision, name, qualname, kind, lineno, col_offset, end_lineno, end_col_offset, signature, value, annotation, decorators), files_scanned, parse_errors, and notes.
        """
        if not isinstance(query, str) or not query.strip():
            return _error("unsupported_query", "query must be a non-empty symbol name", "query")
        token = query.strip()
        if re.search(r"[*?\[\](){}+|^$\\\s]", token):
            return _error("unsupported_query", "query uses regex or wildcard characters", "query")
        selected_kinds = list(SYMBOL_KINDS)
        if kinds is not None:
            if not isinstance(kinds, list) or not kinds:
                return _error("invalid_kinds", "kinds must be a non-empty list of symbol kinds", "kinds")
            for kind in kinds:
                if kind not in SYMBOL_KINDS:
                    return _error("invalid_kinds", "unknown symbol kind " + repr(kind), "kinds")
            selected_kinds = [kind for kind in SYMBOL_KINDS if kind in kinds]
        base, perr = self._normalize_path(path)
        if perr:
            return perr
        rev, rerr = self._resolve_revision_arg(revision, "revision")
        if rerr:
            return rerr
        files = self._files_at(rev)
        if base in files:
            candidates = [base] if base.endswith(".py") else []
        else:
            candidates = sorted(
                candidate
                for candidate in files
                if candidate.endswith(".py") and (base == "" or candidate.startswith(base + "/"))
            )
        notes = []
        if not candidates:
            notes.append("no Python files under " + (base or "/") + " at revision " + revision)
        symbols = []
        parse_errors = []
        scanned = 0
        for candidate in candidates:
            scanned += 1
            collected, parse_error = self._collect_symbols(candidate, revision, files[candidate])
            if parse_error is not None:
                parse_errors.append(parse_error)
            for symbol in collected:
                if symbol.kind not in selected_kinds:
                    continue
                if (
                    symbol.name == token
                    or symbol.qualname == token
                    or symbol.qualname.startswith(token + ".")
                ):
                    symbols.append(symbol)
        symbols.sort(key=lambda item: (item.path, item.lineno, item.col_offset, item.qualname))
        return {
            "query": token,
            "revision": revision,
            "resolved_revision": rev,
            "symbols": [symbol.model_dump() for symbol in symbols],
            "files_scanned": scanned,
            "parse_errors": parse_errors,
            "notes": notes,
        }

    @tool
    def list_directory(self, path: str = "/", revision: str = "working_tree", depth: int = 1) -> dict:
        """Enumerate tree entries at a revision or in the working tree.

        Args:
            path: Repo-relative directory path; defaults to / (repository root).
            revision: Commit-ish or working_tree; defaults to working_tree.
            depth: Directory depth to include, 1-3. Defaults to 1.

        Returns:
            A dict with path, revision, depth, and entries sorted by path, each carrying path, revision, type, mode, size_bytes, and blob_sha (null for directories).
        """
        if not _is_int(depth) or depth < 1 or depth > 3:
            return _error("invalid_depth", "depth must be an integer between 1 and 3", "depth")
        base, perr = self._normalize_path(path)
        if perr:
            return perr
        rev, rerr = self._resolve_revision_arg(revision, "revision")
        if rerr:
            return rerr
        files = self._files_at(rev)
        dirs = _dir_paths(files)
        if base:
            if base in files:
                return _error("not_a_directory", "path " + base + " is a file, not a directory", "path")
            if base not in dirs:
                return _error("not_found", "path " + base + " does not exist at revision " + revision, "path")
        prefix = base + "/" if base else ""
        rows = []
        for candidate in files:
            if prefix and not candidate.startswith(prefix):
                continue
            relative = candidate[len(prefix):]
            if len(relative.split("/")) > depth:
                continue
            text = files[candidate]
            rows.append(
                {
                    "path": candidate,
                    "revision": rev,
                    "type": "file",
                    "mode": "100644",
                    "size_bytes": len(text.encode("utf-8")),
                    "blob_sha": _blob_sha(text),
                }
            )
        for candidate in dirs:
            if prefix and not candidate.startswith(prefix):
                continue
            relative = candidate[len(prefix):]
            if len(relative.split("/")) > depth:
                continue
            rows.append(
                {
                    "path": candidate,
                    "revision": rev,
                    "type": "dir",
                    "mode": "040000",
                    "size_bytes": 0,
                    "blob_sha": None,
                }
            )
        rows.sort(key=lambda row: (row["path"], row["type"]))
        return {"path": base or "/", "revision": revision, "depth": depth, "entries": rows}

    @tool
    def grep_files(
        self,
        pattern: str,
        path: str = "/",
        revision: str = "working_tree",
        include: str = "*",
        case_sensitive: bool = True,
        max_matches: int = 200,
    ) -> dict:
        """Run a line-oriented regex or literal scan over files at a revision.

        Args:
            pattern: Python re pattern, literal or regex, matched per line.
            path: Repo-relative file or directory root; defaults to /.
            revision: Commit-ish or working_tree; defaults to working_tree.
            include: Glob matched against the file basename, e.g. *.py or *.yaml. Defaults to *.
            case_sensitive: Whether matching is case-sensitive. Defaults to true.
            max_matches: Maximum matches to return, 1-1000. Defaults to 200.

        Returns:
            A dict with pattern, matches (path, 1-based line, 1-based column, text) sorted by path then line, truncated, files_scanned, and skipped_binary.
        """
        if not isinstance(pattern, str) or not pattern:
            return _error("invalid_pattern", "pattern must be a non-empty string", "pattern")
        if not isinstance(case_sensitive, bool):
            return _error("invalid_case_sensitive", "case_sensitive must be a boolean", "case_sensitive")
        if not _is_int(max_matches) or max_matches < 1 or max_matches > 1000:
            return _error("invalid_max_matches", "max_matches must be an integer between 1 and 1000", "max_matches")
        if not isinstance(include, str) or not include:
            return _error("invalid_include", "include must be a non-empty glob", "include")
        flags = 0 if case_sensitive else re.IGNORECASE
        try:
            compiled = re.compile(pattern, flags)
        except re.error as exc:
            return _error("invalid_regex", "invalid regular expression: " + str(exc), "pattern")
        base, perr = self._normalize_path(path)
        if perr:
            return perr
        rev, rerr = self._resolve_revision_arg(revision, "revision")
        if rerr:
            return rerr
        files = self._files_at(rev)
        if base in files:
            candidates = [base]
        else:
            candidates = [candidate for candidate in files if base == "" or candidate.startswith(base + "/")]
        matches = []
        truncated = False
        scanned = 0
        skipped = []
        for candidate in sorted(candidates):
            if not fnmatch.fnmatch(candidate.rsplit("/", 1)[-1], include):
                continue
            text = files[candidate]
            if "\x00" in text:
                skipped.append(candidate)
                continue
            scanned += 1
            for index, line in enumerate(text.split("\n"), start=1):
                found = compiled.search(line)
                if found is None:
                    continue
                if len(matches) >= max_matches:
                    truncated = True
                    break
                matches.append(
                    {"path": candidate, "line": index, "column": found.start() + 1, "text": line}
                )
            if truncated:
                break
        matches.sort(key=lambda row: (row["path"], row["line"], row["column"]))
        return {
            "pattern": pattern,
            "matches": matches,
            "truncated": truncated,
            "files_scanned": scanned,
            "skipped_binary": skipped,
        }

    @tool
    def read_file(
        self,
        path: str,
        revision: str = "working_tree",
        start_line: Optional[int] = None,
        end_line: Optional[int] = None,
    ) -> dict:
        """Read a file's exact text at a revision or in the working tree.

        Args:
            path: Repo-relative file path, optionally revision:path such as c8f41a2:src/storage/wal_writer.py.
            revision: Commit-ish or working_tree; defaults to working_tree and is ignored when path carries rev:path.
            start_line: Optional 1-based first line to return.
            end_line: Optional 1-based last line to return, inclusive.

        Returns:
            A dict with path, revision, resolved_revision, content, line_count, start_line, end_line, blob_sha, and encoding utf-8. Refuses missing or undecodable files.
        """
        if not isinstance(path, str) or not path.strip():
            return _error("invalid_path", "path must be a non-empty string", "path")
        effective_path = path
        effective_revision = revision
        if ":" in path:
            prefix, remainder = path.split(":", 1)
            resolved, _err = self._resolve_commit(prefix.strip(), "path")
            if _err is None:
                effective_path = remainder
                effective_revision = prefix.strip()
        base, perr = self._normalize_path(effective_path)
        if perr:
            return perr
        if not base:
            return _error("not_found", "path must name a file inside the repository", "path")
        rev, rerr = self._resolve_revision_arg(effective_revision, "revision")
        if rerr:
            return rerr
        files = self._files_at(rev)
        if base not in files:
            return _error("not_found", "file " + base + " does not exist at revision " + str(effective_revision), "path")
        text = files[base]
        if text == "":
            return {
                "path": base,
                "revision": effective_revision,
                "resolved_revision": rev,
                "content": "",
                "line_count": 0,
                "start_line": 0,
                "end_line": 0,
                "blob_sha": _blob_sha(text),
                "encoding": "utf-8",
            }
        raw_lines = text.split("\n")
        if text.endswith("\n"):
            raw_lines = raw_lines[:-1]
        line_count = len(raw_lines)
        first = 1 if start_line is None else start_line
        last = line_count if end_line is None else end_line
        if not _is_int(first) or not _is_int(last):
            return _error("invalid_line_range", "start_line and end_line must be integers", "start_line")
        if first < 1 or last < first or last > line_count:
            return _error(
                "invalid_line_range",
                "line range " + str(first) + "-" + str(last) + " is outside 1-" + str(line_count),
                "start_line",
            )
        selected = raw_lines[first - 1:last]
        content = "\n".join(selected)
        if last == line_count and text.endswith("\n"):
            content += "\n"
        return {
            "path": base,
            "revision": effective_revision,
            "resolved_revision": rev,
            "content": content,
            "line_count": line_count,
            "start_line": first,
            "end_line": last,
            "blob_sha": _blob_sha(text),
            "encoding": "utf-8",
        }

    @tool
    def edit_file(
        self,
        path: str,
        old_string: str,
        new_string: str,
        content_sha: Optional[str] = None,
    ) -> dict:
        """Patch one working-tree file by unique-anchor replacement without creating a commit.

        Args:
            path: Repo-relative working-tree file to edit.
            old_string: Non-empty exact text that must occur exactly once.
            new_string: Replacement text; may be empty to delete the anchor.
            content_sha: Optional blob_sha from read_file; refuses if the current working-tree blob differs.

        Returns:
            A dict with path, revision working_tree, old_blob_sha, new_blob_sha, replacements, and a unified patch. Nothing is committed or deployed.
        """
        if not isinstance(old_string, str) or not isinstance(new_string, str):
            return _error("invalid_anchor", "old_string and new_string must be strings", "old_string")
        base, perr = self._normalize_path(path)
        if perr:
            return perr
        if not base:
            return _error("invalid_path", "path must name a working-tree file", "path")
        files = self._files_at(WORKING_TREE)
        if base not in files:
            return _error("not_found", "file " + base + " does not exist in the working tree", "path")
        old_text = files[base]
        current_sha = _blob_sha(old_text)
        if content_sha is not None and content_sha != current_sha:
            return _error(
                "content_sha_mismatch",
                "content_sha " + str(content_sha) + " does not match the current working-tree blob " + current_sha,
                "content_sha",
            )
        if old_string == "":
            return _error("empty_anchor", "old_string must be a non-empty exact anchor", "old_string")
        if old_string == new_string:
            return _error("no_op", "old_string and new_string are identical; nothing to change", "new_string")
        occurrences = old_text.count(old_string)
        if occurrences == 0:
            return _error("anchor_not_found", "old_string was not found in " + base, "old_string")
        if occurrences > 1:
            return _error(
                "anchor_not_unique",
                "old_string matched " + str(occurrences) + " locations in " + base + "; include more context",
                "old_string",
            )
        new_text = old_text.replace(old_string, new_string, 1)
        candidate = self.config.model_copy(deep=True)
        entry = candidate.entries[WORKING_TREE + "::" + base]
        entry.content = new_text
        entry.blob_sha = _blob_sha(new_text)
        entry.size_bytes = len(new_text.encode("utf-8"))
        candidate.repository.working_tree_version += 1
        patch = _unified(base, old_text, new_text, 3, "modified")
        self._install(candidate)
        return {
            "path": base,
            "revision": WORKING_TREE,
            "old_blob_sha": current_sha,
            "new_blob_sha": _blob_sha(new_text),
            "replacements": 1,
            "patch": patch,
        }

    @tool
    def write_file(
        self,
        path: str,
        content: str,
        overwrite: bool = False,
        create_dirs: bool = False,
    ) -> dict:
        """Create or replace a whole working-tree file without rewriting history.

        Args:
            path: Repo-relative working-tree file path.
            content: Full UTF-8 file content to write.
            overwrite: Whether an existing file may be replaced. Defaults to false.
            create_dirs: Whether missing parent directories may be created. Defaults to false.

        Returns:
            A dict with path, revision working_tree, created, size_bytes, and blob_sha. No commit, branch, tag, or deployment is created.
        """
        if not isinstance(content, str):
            return _error("invalid_content", "content must be a string", "content")
        if not isinstance(overwrite, bool):
            return _error("invalid_overwrite", "overwrite must be a boolean", "overwrite")
        if not isinstance(create_dirs, bool):
            return _error("invalid_create_dirs", "create_dirs must be a boolean", "create_dirs")
        base, perr = self._normalize_path(path)
        if perr:
            return perr
        if not base:
            return _error("invalid_path", "path must name a working-tree file", "path")
        files = self._files_at(WORKING_TREE)
        dirs = _dir_paths(files)
        if base in dirs:
            return _error("is_a_directory", "path " + base + " is a directory", "path")
        created = base not in files
        if not created and not overwrite:
            return _error("path_exists", "file " + base + " already exists and overwrite is false", "path")
        parent = base.rsplit("/", 1)[0] if "/" in base else ""
        if parent and parent not in dirs and not create_dirs:
            return _error(
                "missing_parent",
                "parent directory " + parent + " does not exist; pass create_dirs true to create it",
                "path",
            )
        candidate = self.config.model_copy(deep=True)
        entry_id = WORKING_TREE + "::" + base
        candidate.entries[entry_id] = TreeEntry(
            entry_id=entry_id,
            path=base,
            revision=WORKING_TREE,
            type="file",
            mode="100644",
            size_bytes=len(content.encode("utf-8")),
            blob_sha=_blob_sha(content),
            content=content,
        )
        candidate.repository.working_tree_version += 1
        self._install(candidate)
        return {
            "path": base,
            "revision": WORKING_TREE,
            "created": created,
            "size_bytes": len(content.encode("utf-8")),
            "blob_sha": _blob_sha(content),
        }

    @tool
    def diff_files(
        self,
        path_a: str,
        path_b: str,
        revision_a: str = "working_tree",
        revision_b: str = "working_tree",
        context_lines: int = 3,
    ) -> dict:
        """Compare one file between two revisions or the working tree.

        Args:
            path_a: Repo-relative path for the left side.
            path_b: Repo-relative path for the right side.
            revision_a: Left-side commit-ish or working_tree; defaults to working_tree.
            revision_b: Right-side commit-ish or working_tree; defaults to working_tree.
            context_lines: Unified-diff context lines, 0-20. Defaults to 3.

        Returns:
            A dict with path_a, revision_a, path_b, revision_b, files (path, status, additions, deletions, binary, patch), stats, and identical.
        """
        if not _is_int(context_lines) or context_lines < 0 or context_lines > 20:
            return _error("invalid_context_lines", "context_lines must be an integer between 0 and 20", "context_lines")
        base_a, perr_a = self._normalize_path(path_a)
        if perr_a:
            return perr_a
        base_b, perr_b = self._normalize_path(path_b)
        if perr_b:
            return perr_b
        if not base_a:
            return _error("invalid_path", "path_a must name a file", "path_a")
        if not base_b:
            return _error("invalid_path", "path_b must name a file", "path_b")
        rev_a, rerr_a = self._resolve_revision_arg(revision_a, "revision_a")
        if rerr_a:
            return rerr_a
        rev_b, rerr_b = self._resolve_revision_arg(revision_b, "revision_b")
        if rerr_b:
            return rerr_b
        files_a = self._files_at(rev_a)
        files_b = self._files_at(rev_b)
        old_text = files_a.get(base_a)
        new_text = files_b.get(base_b)
        if old_text is None and new_text is None:
            return _error("not_found", "neither side exists: " + base_a + " and " + base_b, "path_a")
        if old_text == new_text:
            return {
                "path_a": base_a,
                "revision_a": revision_a,
                "resolved_revision_a": rev_a,
                "path_b": base_b,
                "revision_b": revision_b,
                "resolved_revision_b": rev_b,
                "files": [],
                "stats": {"files_changed": 0, "additions": 0, "deletions": 0},
                "identical": True,
            }
        if old_text is None:
            status = "added"
        elif new_text is None:
            status = "deleted"
        else:
            status = "modified"
        patch = _unified(base_a, old_text, new_text, context_lines, status)
        additions, deletions = _diff_counts(patch)
        return {
            "path_a": base_a,
            "revision_a": revision_a,
            "resolved_revision_a": rev_a,
            "path_b": base_b,
            "revision_b": revision_b,
            "resolved_revision_b": rev_b,
            "files": [
                {
                    "path": base_a,
                    "status": status,
                    "additions": additions,
                    "deletions": deletions,
                    "binary": False,
                    "patch": patch,
                }
            ],
            "stats": {"files_changed": 1, "additions": additions, "deletions": deletions},
            "identical": False,
        }

    @tool
    def run_repo_check(
        self,
        revision: str = "working_tree",
        checks: Optional[List[Literal["py-syntax", "wal-autocheckpoint", "manifest-pinning", "staging-gate"]]] = None,
    ) -> dict:
        """Run deterministic offline repository checks and record the run that gates staging.

        Args:
            revision: Commit-ish or working_tree to check; defaults to working_tree.
            checks: Optional subset of py-syntax, wal-autocheckpoint, manifest-pinning, staging-gate. Omit to run all four.

        Returns:
            A dict with check_run_id, revision, tree_fingerprint, tree_version, started_at, overall, results, and created_by. Only working-tree runs gate staging.
        """
        selected: List[str] = list(CHECK_CATALOGUE)
        if checks is not None:
            if not isinstance(checks, list) or not checks:
                return _error("unknown_check", "checks must be a non-empty list of check ids", "checks")
            for check_id in checks:
                if check_id not in CHECK_CATALOGUE:
                    return _error(
                        "unknown_check",
                        "check id " + repr(check_id) + " is not in the catalogue",
                        "checks",
                    )
            selected = [check_id for check_id in CHECK_CATALOGUE if check_id in checks]
        rev, rerr = self._resolve_revision_arg(revision, "revision")
        if rerr:
            return rerr
        files = self._files_at(rev)
        tree_version = self.config.repository.working_tree_version if rev == WORKING_TREE else 0
        if rev == WORKING_TREE:
            fingerprint = _fingerprint(files)
        else:
            fingerprint = _fingerprint(files)
        results = self._run_checks(files, selected)
        overall = "passed" if all(result.status != "failed" for result in results) else "failed"
        candidate = self.config.model_copy(deep=True)
        sequence = candidate.check_seq
        for existing in candidate.check_runs:
            match = re.fullmatch(r"rc-(\d+)", existing)
            if match:
                sequence = max(sequence, int(match.group(1)))
        sequence += 1
        while "rc-" + format(sequence, "06d") in candidate.check_runs:
            sequence += 1
        check_run_id = "rc-" + format(sequence, "06d")
        candidate.check_seq = sequence
        _moment, started_at = _denver_now(candidate)
        run = RepoCheckRun(
            check_run_id=check_run_id,
            revision=rev,
            tree_fingerprint=fingerprint,
            tree_version=tree_version,
            started_at=started_at,
            overall=overall,
            results=results,
            created_by="release-engineer",
        )
        candidate.check_runs[check_run_id] = run
        self._install(candidate)
        return {
            "check_run_id": check_run_id,
            "revision": rev,
            "tree_fingerprint": fingerprint,
            "tree_version": tree_version,
            "started_at": started_at,
            "overall": overall,
            "results": [result.model_dump() for result in results],
            "created_by": "release-engineer",
        }

    @tool
    def stage_hotfix_patch(
        self,
        message: str,
        branch: str = "hotfix/v2.14.1",
        base_revision: Optional[str] = None,
        version: str = "2.14.1",
        tag: str = "v2.14.1",
        move_tag: bool = False,
    ) -> dict:
        """Stage the checked working tree as a hotfix branch, commit and version tag.

        Args:
            message: Non-empty commit message for the staged commit.
            branch: Hotfix branch to create or correct. Defaults to hotfix/v2.14.1.
            base_revision: Optional base commit-ish; defaults to HEAD for first staging or the existing hotfix branch tip for a correction, and a supplied value must match.
            version: Semantic version being staged. Defaults to 2.14.1.
            tag: Lightweight staging tag; must equal v plus version. Defaults to v2.14.1.
            move_tag: Whether a correction may move the existing staging tag. Defaults to false.

        Returns:
            A dict with branch, base_sha, head_sha, tag, version, files_changed, diff, check_run_id, status staged, tag_moved, created_at, and promoted false.
        """
        if not isinstance(message, str) or not message.strip():
            return _error("invalid_message", "message must be a non-empty commit message", "message")
        if not isinstance(branch, str) or not branch.strip():
            return _error("invalid_branch", "branch must be a non-empty branch name", "branch")
        branch = branch.strip()
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._/-]*", branch) or ".." in branch or branch.endswith("/"):
            return _error("invalid_branch", "branch " + repr(branch) + " is not a usable branch name", "branch")
        if branch == self.config.repository.default_branch or branch == "HEAD":
            return _error("branch_exists", "branch " + branch + " is a protected repository ref", "branch")
        if not isinstance(version, str) or not re.fullmatch(r"\d+\.\d+\.\d+", version.strip()):
            return _error("invalid_version", "version must be a semantic version such as 2.14.1", "version")
        version = version.strip()
        if not isinstance(tag, str) or tag.strip() != "v" + version:
            return _error("invalid_tag", "tag must equal 'v' plus version, i.e. v" + version, "tag")
        tag = tag.strip()
        if not isinstance(move_tag, bool):
            return _error("invalid_move_tag", "move_tag must be a boolean", "move_tag")
        if base_revision is not None and (not isinstance(base_revision, str) or not base_revision.strip()):
            return _error("unknown_revision", "base_revision must be a non-empty commit-ish", "base_revision")

        branches = self.config.repository.branches
        tags = self.config.repository.tags
        existing = self.config.hotfix_stagings.get(branch)
        if branch in branches and existing is None:
            return _error(
                "branch_exists",
                "branch " + branch + " already exists and is not a RepoASTBox staging branch",
                "branch",
            )
        if existing is not None:
            expected_parent = branches.get(branch, existing.head_sha)
            staging_base = existing.base_sha
        else:
            if base_revision is not None:
                expected_parent, rerr = self._resolve_commit(base_revision, "base_revision")
                if rerr:
                    return rerr
            else:
                expected_parent, rerr = self._resolve_commit("HEAD", "base_revision")
                if rerr:
                    return rerr
            staging_base = expected_parent
        if base_revision is not None:
            supplied, rerr = self._resolve_commit(base_revision, "base_revision")
            if rerr:
                return rerr
            if supplied != expected_parent:
                return _error(
                    "invalid_base_revision",
                    "base_revision must resolve to " + expected_parent + " for branch " + branch,
                    "base_revision",
                )
        tag_owner = tags.get(tag)
        tag_moved = False
        if tag_owner is not None:
            if existing is None or tag != existing.tag:
                return _error(
                    "tag_exists",
                    "tag " + tag + " already exists at " + tag_owner + " and cannot be reused",
                    "tag",
                )
            if not move_tag:
                return _error(
                    "tag_exists",
                    "tag " + tag + " already points at the previous staged commit; pass move_tag true to move it",
                    "tag",
                )
            tag_moved = True

        parent_files = self._files_at(expected_parent)
        working_files = self._files_at(WORKING_TREE)
        changed = sorted(
            path
            for path in set(parent_files) | set(working_files)
            if parent_files.get(path) != working_files.get(path)
        )
        if not changed:
            return _error(
                "no_changes",
                "the working tree is identical to " + expected_parent + "; edit a file before staging",
                "base_revision",
            )

        current_fingerprint = _fingerprint(working_files)
        latest = None
        latest_seq = -1
        for check_run_id, run in self.config.check_runs.items():
            if run.revision != WORKING_TREE:
                continue
            match = re.fullmatch(r"rc-(\d+)", check_run_id)
            sequence = int(match.group(1)) if match else 0
            if sequence > latest_seq:
                latest_seq = sequence
                latest = run
        if latest is None:
            return _error(
                "check_stale",
                "no run_repo_check for the working tree; run the checks before staging",
                "base_revision",
            )
        if (
            latest.tree_version != self.config.repository.working_tree_version
            or latest.tree_fingerprint != current_fingerprint
        ):
            return _error(
                "check_stale",
                "the latest working-tree check " + latest.check_run_id
                + " no longer matches the working tree; run run_repo_check again",
                "base_revision",
            )
        if latest.overall != "passed":
            failing = [result.check_id for result in latest.results if result.status == "failed"]
            return _error(
                "check_failed",
                "check " + latest.check_run_id + " failed: " + ", ".join(failing),
                "base_revision",
            )
        if not any(
            result.check_id == "staging-gate" and result.status == "passed" for result in latest.results
        ):
            return _error(
                "check_failed",
                "check " + latest.check_run_id + " did not include a passed staging-gate; rerun the full check suite",
                "base_revision",
            )

        candidate = self.config.model_copy(deep=True)
        moment, created_at = _denver_now(candidate)
        parent_commit = candidate.commits[expected_parent]
        if moment < _parse_instant(parent_commit.committed_at):
            return _error(
                "invalid_timestamp",
                "current_time " + candidate.current_time + " precedes parent commit " + expected_parent,
                "base_revision",
            )
        tree_sha = _tree_sha(working_files)
        nonce = 0
        new_sha = _commit_sha([expected_parent], tree_sha, message, created_at, nonce)
        while new_sha in candidate.commits:
            nonce += 1
            new_sha = _commit_sha([expected_parent], tree_sha, message, created_at, nonce)
        subject = message.strip().splitlines()[0]
        if tag_moved:
            previous_owner = candidate.repository.tags.get(tag)
            if previous_owner is not None and previous_owner in candidate.commits:
                candidate.commits[previous_owner].tags = [
                    name for name in candidate.commits[previous_owner].tags if name != tag
                ]
        candidate.commits[new_sha] = Commit(
            sha=new_sha,
            short_sha=new_sha[:7],
            parents=[expected_parent],
            tree_sha=tree_sha,
            author=RELEASE_ENGINEER,
            committer=RELEASE_ENGINEER,
            authored_at=created_at,
            committed_at=created_at,
            subject=subject,
            message=message,
            tags=[tag],
        )
        for path in working_files:
            text = working_files[path]
            entry_id = new_sha + "::" + path
            candidate.entries[entry_id] = TreeEntry(
                entry_id=entry_id,
                path=path,
                revision=new_sha,
                type="file",
                mode="100644",
                size_bytes=len(text.encode("utf-8")),
                blob_sha=_blob_sha(text),
                content=text,
            )
        candidate.repository.branches[branch] = new_sha
        candidate.repository.tags[tag] = new_sha

        base_files = self._files_at(staging_base)
        cumulative_paths = []
        cumulative_chunks = []
        for path in sorted(set(base_files) | set(working_files)):
            old_text = base_files.get(path)
            new_text = working_files.get(path)
            if old_text == new_text:
                continue
            if old_text is None:
                status = "added"
            elif new_text is None:
                status = "deleted"
            else:
                status = "modified"
            cumulative_paths.append(path)
            cumulative_chunks.append(_unified(path, old_text, new_text, 3, status))
        candidate.hotfix_stagings[branch] = HotfixStaging(
            branch=branch,
            base_sha=staging_base,
            head_sha=new_sha,
            tag=tag,
            version=version,
            files_changed=cumulative_paths,
            diff="".join(cumulative_chunks),
            check_run_id=latest.check_run_id,
            status="staged",
            tag_moved=tag_moved,
            created_at=created_at,
        )
        self._install(candidate)
        return {
            "branch": branch,
            "base_sha": staging_base,
            "head_sha": new_sha,
            "tag": tag,
            "version": version,
            "files_changed": cumulative_paths,
            "diff": "".join(cumulative_chunks),
            "check_run_id": latest.check_run_id,
            "status": "staged",
            "tag_moved": tag_moved,
            "promoted": False,
            "created_at": created_at,
        }


DATABASE_SCHEMA = [
    Identity,
    Commit,
    TreeEntry,
    Repository,
    CheckResult,
    RepoCheckRun,
    HotfixStaging,
    PythonSymbol,
    MainModel,
]

TOOL_CLASS = RepoASTBox
