"""RepoBench: the Trellis application maintainer's repository workbench.

Branches, working tree and index, staged/unstaged diffs, commits, and pull
requests that cite an issue reference plus a documentation version and pin one
head revision and one base revision as full commit SHAs.
"""

import difflib
import hashlib
import re
from datetime import datetime, timedelta, timezone
from typing import Dict, List, Literal, Optional, Tuple, Union
from zoneinfo import ZoneInfo

from pydantic import BaseModel, Field

from src.utils.decorator import tool

MAIN_TIP = "3f9a1c7d0b6e42a8c5d1e9f0a2b3c4d5e6f70819"
ROOT_REVISION = "b1c2d3e4f5a6b7c8d9e0f1a2b3c4d5e6f7a8b9c0"
MAINTAINER_NAME = "Trellis Maintainer"
MAINTAINER_EMAIL = "maintainer@arborline.software"
MAINTAINER_LOGIN = "maintainer"
FULL_NAME = "arborline-software/trellis"
OWNER = "arborline-software"

CHANGELOG_231 = (
    "# Trellis changelog\n"
    "\n"
    "## 2.3.1\n"
    "\n"
    "- Fix shift swap notifications.\n"
)
CHANGELOG_240 = (
    "# Trellis changelog\n"
    "\n"
    "## 2.4.0 (unreleased)\n"
    "\n"
    "- Development for the 2.4.0 release.\n"
    "\n"
    "## 2.3.1\n"
    "\n"
    "- Fix shift swap notifications.\n"
)
PACKAGE_231 = '{\n  "name": "trellis",\n  "version": "2.3.1",\n  "private": true\n}\n'
PACKAGE_240 = '{\n  "name": "trellis",\n  "version": "2.4.0",\n  "private": true\n}\n'
EXPORT_TS = (
    "// Trellis month-end shift roster export.\n"
    "export interface DateRange {\n"
    "  start: string;\n"
    "  end: string;\n"
    "}\n"
    "\n"
    "export function buildMonthEndRange(month: string): DateRange {\n"
    "  const firstOfMonth = startOfMonth(month);\n"
    "  const firstOfNextMonth = addMonths(firstOfMonth, 1);\n"
    "  return { start: firstOfMonth, end: firstOfNextMonth };\n"
    "}\n"
)
MONTH_END_TEST = (
    "import { buildMonthEndRange } from '../../src/export/shiftRosterExport';\n"
    "\n"
    "describe('month-end range', () => {\n"
    "  it('starts on the first calendar day of the month', () => {\n"
    "    expect(buildMonthEndRange('2026-01').start).toBe('2026-01-01');\n"
    "  });\n"
    "});\n"
)

TREE_231: Dict[str, str] = {
    "CHANGELOG.md": CHANGELOG_231,
    "package.json": PACKAGE_231,
    "src/export/shiftRosterExport.ts": EXPORT_TS,
    "tests/export/monthEnd.spec.ts": MONTH_END_TEST,
}
TREE_240: Dict[str, str] = {
    "CHANGELOG.md": CHANGELOG_240,
    "package.json": PACKAGE_240,
    "src/export/shiftRosterExport.ts": EXPORT_TS,
    "tests/export/monthEnd.spec.ts": MONTH_END_TEST,
}


class Maintainer(BaseModel):
    """Signed-in maintainer identity used for commits and pull requests."""

    name: str = Field(description="Display name recorded on commits, e.g. Trellis Maintainer.")
    email: str = Field(description="Email address recorded on commits.")
    login: str = Field(description="Repository login used on pull requests.")


class Repository(BaseModel):
    """Identity and reference data for the single Trellis working repository."""

    full_name: str = Field(description="Repository full name, arborline-software/trellis.")
    owner: str = Field(description="Repository owner, arborline-software.")
    private: bool = Field(description="Whether the repository is private; true here.")
    default_branch: str = Field(description="Default branch name, main.")
    main_tip_revision: str = Field(description="Full 40-hex SHA of the current main tip.")
    maintainer: Maintainer = Field(description="Fixed signed-in maintainer identity.")
    branch_name_convention: str = Field(description="Local branch naming convention fix/<issue-number>-<slug>.")
    commit_subject_convention: str = Field(description="Local commit subject convention fix(<scope>): <summary>.")
    issue_reference_format: str = Field(description="Display form of the peer-owned issue reference, #<number>.")
    timezone: str = Field(description="IANA time zone the operator clock is rendered in.")


class Branch(BaseModel):
    """Named ref pinning a head revision and the commit it was created from."""

    name: str = Field(description="Branch ref name satisfying git-check-ref-format.")
    head_revision: str = Field(description="Full 40-hex SHA of the branch tip.")
    base_revision: str = Field(description="Full 40-hex SHA of the commit the branch was created from.")
    base_branch: Optional[str] = Field(default=None, description="Start-point branch name, or null for a raw SHA.")
    created_at: str = Field(description="ISO 8601 timestamp when the branch was created.")
    created_by: str = Field(description="Name of the maintainer who created the branch.")


class CommitIdentity(BaseModel):
    """Author or committer of a commit."""

    name: str = Field(description="Name of the person.")
    email: str = Field(description="Email address of the person.")
    date: str = Field(description="ISO 8601 timestamp with offset.")


class ChangedFile(BaseModel):
    """One path changed by a commit, with numstat line counts."""

    path: str = Field(description="Repository-relative path.")
    status: Literal["A", "M", "D"] = Field(description="Change type: A added, M modified, D deleted.")
    additions: int = Field(ge=0, description="Number of added lines.")
    deletions: int = Field(ge=0, description="Number of deleted lines.")


class Commit(BaseModel):
    """Immutable revision object; never amended, rewritten or deleted."""

    sha: str = Field(description="Full 40-hex commit SHA assigned by the simulator.")
    parents: List[str] = Field(description="Parent SHAs; empty for a root commit.")
    message: str = Field(description="Full commit message, subject plus optional body.")
    subject: str = Field(description="First line of the message.")
    body: Optional[str] = Field(default=None, description="Remaining message after the first line, or null.")
    author: CommitIdentity = Field(description="Commit author.")
    committer: CommitIdentity = Field(description="Commit committer.")
    committed_at: str = Field(description="ISO 8601 timestamp when the commit was created.")
    branch: str = Field(description="Name of the branch the commit landed on.")
    files: List[ChangedFile] = Field(description="Changed files with status and line counts.")


class IndexEntry(BaseModel):
    """One staged path in the index."""

    operation: Literal["add", "modify", "delete"] = Field(description="Staged operation for the path.")
    content: Optional[str] = Field(default=None, description="Staged file body; null for a staged delete.")


class WorkingTree(BaseModel):
    """The single working tree and index for the checked-out branch."""

    current_branch: str = Field(description="Name of the checked-out branch.")
    files: Dict[str, str] = Field(description="Simulated file bodies in the working tree, keyed by path.")
    index: Dict[str, IndexEntry] = Field(description="Staged paths keyed by repository-relative path.")


class PullRequestEvent(BaseModel):
    """Append-only pull request history row."""

    event: Literal["opened", "head_revision_changed", "corrected", "closed"] = Field(
        description="Event kind."
    )
    created_at: str = Field(description="ISO 8601 timestamp of the event.")
    actor: str = Field(description="Maintainer name who caused the event.")
    reason: Optional[str] = Field(default=None, description="Caller reason for corrected and closed events.")
    previous_values: Optional[Dict[str, Union[str, int]]] = Field(
        default=None, description="Previous values of the changed fields."
    )
    new_values: Optional[Dict[str, Union[str, int]]] = Field(
        default=None, description="New values of the changed fields."
    )


class PullRequest(BaseModel):
    """Case record citing an issue reference and documentation version, pinning head and base SHAs."""

    number: int = Field(ge=1, description="Repository-scoped pull request number.")
    title: str = Field(description="Pull request title.")
    body: Optional[str] = Field(default=None, description="Pull request body text.")
    state: Literal["open", "closed"] = Field(description="open or closed; closed is terminal.")
    draft: bool = Field(default=False, description="Whether the pull request was opened as a draft.")
    issue_number: int = Field(ge=1, description="Peer-owned issue reference, stored verbatim.")
    documentation_version: str = Field(description="Peer-owned documentation version, stored verbatim.")
    documentation_note: Optional[str] = Field(default=None, description="Free-text documentation citation.")
    head_ref: str = Field(description="Head branch name.")
    head_sha: str = Field(description="Full 40-hex SHA last named as the head revision.")
    base_ref: str = Field(description="Base branch name.")
    base_sha: str = Field(description="Full 40-hex SHA keyed as the base revision.")
    head_revision_history: List[str] = Field(description="Append-only head SHAs, newest first.")
    merged: bool = Field(default=False, description="Always false; RepoBench never merges.")
    merge_commit_sha: Optional[str] = Field(default=None, description="Always null.")
    merged_at: Optional[str] = Field(default=None, description="Always null.")
    mergeable: Optional[bool] = Field(default=None, description="Always null; mergeability is not computed.")
    created_at: str = Field(description="ISO 8601 timestamp of creation.")
    updated_at: str = Field(description="ISO 8601 timestamp of the last change.")
    closed_at: Optional[str] = Field(default=None, description="ISO 8601 timestamp of closure, else null.")
    events: List[PullRequestEvent] = Field(description="Append-only event history, newest first.")


def _default_repository() -> Repository:
    return Repository(
        full_name=FULL_NAME,
        owner=OWNER,
        private=True,
        default_branch="main",
        main_tip_revision=MAIN_TIP,
        maintainer=Maintainer(name=MAINTAINER_NAME, email=MAINTAINER_EMAIL, login=MAINTAINER_LOGIN),
        branch_name_convention="fix/<issue-number>-<slug>",
        commit_subject_convention="fix(<scope>): <summary>",
        issue_reference_format="#<number>",
        timezone="America/Detroit",
    )


def _default_branches() -> Dict[str, Branch]:
    return {
        "main": Branch(
            name="main",
            head_revision=MAIN_TIP,
            base_revision=MAIN_TIP,
            base_branch=None,
            created_at="2026-07-13T09:15:00-04:00",
            created_by=MAINTAINER_NAME,
        )
    }


def _default_commits() -> Dict[str, Commit]:
    identity = CommitIdentity(
        name=MAINTAINER_NAME, email=MAINTAINER_EMAIL, date="2026-07-17T16:40:00-04:00"
    )
    root_identity = CommitIdentity(
        name=MAINTAINER_NAME, email=MAINTAINER_EMAIL, date="2026-07-10T11:05:00-04:00"
    )
    return {
        MAIN_TIP: Commit(
            sha=MAIN_TIP,
            parents=[ROOT_REVISION],
            message="chore: prepare 2.4.0 development",
            subject="chore: prepare 2.4.0 development",
            body=None,
            author=identity,
            committer=identity,
            committed_at="2026-07-17T16:40:00-04:00",
            branch="main",
            files=[
                ChangedFile(path="CHANGELOG.md", status="M", additions=4, deletions=0),
                ChangedFile(path="package.json", status="M", additions=1, deletions=1),
            ],
        ),
        ROOT_REVISION: Commit(
            sha=ROOT_REVISION,
            parents=[],
            message="chore: bootstrap Trellis 2.3.1 tree",
            subject="chore: bootstrap Trellis 2.3.1 tree",
            body=None,
            author=root_identity,
            committer=root_identity,
            committed_at="2026-07-10T11:05:00-04:00",
            branch="main",
            files=[
                ChangedFile(path="CHANGELOG.md", status="A", additions=5, deletions=0),
                ChangedFile(path="package.json", status="A", additions=5, deletions=0),
                ChangedFile(path="src/export/shiftRosterExport.ts", status="A", additions=11, deletions=0),
                ChangedFile(path="tests/export/monthEnd.spec.ts", status="A", additions=7, deletions=0),
            ],
        ),
    }


def _default_trees() -> Dict[str, Dict[str, str]]:
    return {
        MAIN_TIP: dict(TREE_240),
        ROOT_REVISION: dict(TREE_231),
    }


def _default_worktree() -> WorkingTree:
    return WorkingTree(current_branch="main", files=dict(TREE_240), index={})


class MainModel(BaseModel):
    """Complete RepoBench state."""

    current_time: str = Field(
        default="2026-07-20T14:00:00+00:00",
        description="Operator clock, ISO 8601; the only source of 'now'.",
    )
    repository: Repository = Field(default_factory=_default_repository, description="Repository identity.")
    branches: Dict[str, Branch] = Field(default_factory=_default_branches, description="Branches keyed by name.")
    commits: Dict[str, Commit] = Field(default_factory=_default_commits, description="Commits keyed by SHA.")
    trees: Dict[str, Dict[str, str]] = Field(
        default_factory=_default_trees, description="Simulated file bodies at each commit, keyed by SHA."
    )
    worktree: WorkingTree = Field(default_factory=_default_worktree, description="Working tree and index.")
    pull_requests: Dict[str, PullRequest] = Field(
        default_factory=dict, description="Pull requests keyed by stringified number."
    )


AUTHORING_POLICY = {
    "seed": [
        "/repository",
        "/branches",
        "/commits",
        "/trees",
        "/worktree",
        "/pull_requests",
    ],
    "advance": [],
    "protected": ["/current_time"],
    "collections": {
        "/branches": {"key": "name"},
        "/commits": {"key": "sha"},
        "/pull_requests": {"key": "number"},
    },
}


def _err(code: str, message: str, field: Optional[str] = None) -> dict:
    return {"error": {"code": code, "message": message, "field": field}}


def _blob_short(text: Optional[str]) -> str:
    if text is None:
        return "0000000"
    return hashlib.sha1(text.encode("utf-8")).hexdigest()[:7]


def _valid_path(path: object) -> bool:
    if not isinstance(path, str) or isinstance(path, bool):
        return False
    if path == "" or path.startswith("/") or "\\" in path:
        return False
    return all(part not in ("", ".", "..") for part in path.split("/"))


def _line_counts(patch_lines: List[str]) -> Tuple[int, int]:
    additions = 0
    deletions = 0
    for line in patch_lines:
        if line.startswith("+") and not line.startswith("+++"):
            additions += 1
        elif line.startswith("-") and not line.startswith("---"):
            deletions += 1
    return additions, deletions


def _file_patch(path: str, old: Optional[str], new: Optional[str]) -> Tuple[str, str, int, int]:
    """Build one file's unified patch; returns (patch, status, additions, deletions)."""
    if old is None and new is None:
        return "", "", 0, 0
    header: List[str] = [f"diff --git a/{path} b/{path}"]
    if old is None:
        status = "A"
        header.append("new file mode 100644")
        header.append(f"index 0000000..{_blob_short(new)} 100644")
        old_label, new_label = "/dev/null", f"b/{path}"
        old_lines, new_lines = [], (new or "").splitlines()
    elif new is None:
        status = "D"
        header.append("deleted file mode 100644")
        header.append(f"index {_blob_short(old)}..0000000 100644")
        old_label, new_label = f"a/{path}", "/dev/null"
        old_lines, new_lines = (old or "").splitlines(), []
    else:
        if old == new:
            return "", "", 0, 0
        status = "M"
        header.append(f"index {_blob_short(old)}..{_blob_short(new)} 100644")
        old_label, new_label = f"a/{path}", f"b/{path}"
        old_lines, new_lines = old.splitlines(), new.splitlines()
    hunk = list(
        difflib.unified_diff(
            old_lines, new_lines, fromfile=old_label, tofile=new_label, lineterm="", n=3
        )
    )
    additions, deletions = _line_counts(hunk)
    return "\n".join(header + hunk) + "\n", status, additions, deletions


def _stat_line(count: int, additions: int, deletions: int) -> str:
    if count == 0:
        return ""
    parts = [f"{count} file{'s' if count != 1 else ''} changed"]
    if additions:
        parts.append(f"{additions} insertion{'s' if additions != 1 else ''}(+)")
    if deletions:
        parts.append(f"{deletions} deletion{'s' if deletions != 1 else ''}(-)")
    return ", ".join(parts)


REF_FORBIDDEN = set(" ~^:?*[\\")
REF_FORBIDDEN_EXTRA = set("\x00\x01\x02\x03\x04\x05\x06\x07\x08\x09\x0a\x0b\x0c\x0d\x0e\x0f")


def _valid_ref_name(name: str) -> bool:
    if not isinstance(name, str) or name == "":
        return False
    if name == "@" or name.startswith("/") or name.endswith("/") or name.endswith("."):
        return False
    if ".." in name or "@{" in name or "//" in name:
        return False
    for char in name:
        if char in REF_FORBIDDEN or char in REF_FORBIDDEN_EXTRA:
            return False
        if ord(char) < 32 or ord(char) == 127:
            return False
    for part in name.split("/"):
        if part == "" or part.startswith(".") or part.endswith(".lock"):
            return False
    return True


class RepoBench:
    """The Trellis maintainer's repository workbench."""

    def __init__(self, config: dict):
        self.config = MainModel(**config)

    # ------------------------------------------------------------------ helpers
    def _now(self) -> str:
        try:
            moment = datetime.fromisoformat(self.config.current_time)
        except (TypeError, ValueError):
            moment = datetime(2026, 7, 20, 14, 0, tzinfo=timezone.utc)
        if moment.tzinfo is None:
            moment = moment.replace(tzinfo=timezone.utc)
        try:
            zone = ZoneInfo(self.config.repository.timezone)
        except Exception:
            zone = timezone(timedelta(hours=-4))
        return moment.astimezone(zone).isoformat()

    def _branch(self, name: str) -> Optional[Branch]:
        return self.config.branches.get(name)

    def _tree(self, sha: Optional[str]) -> Dict[str, str]:
        if sha is None:
            return {}
        return dict(self.config.trees.get(sha, {}))

    def _head_tree(self) -> Dict[str, str]:
        branch = self._branch(self.config.worktree.current_branch)
        return self._tree(branch.head_revision if branch else None)

    def _ancestors(self, sha: str) -> List[str]:
        chain: List[str] = []
        seen = set()
        current: Optional[str] = sha
        while current and current in self.config.commits and current not in seen:
            seen.add(current)
            chain.append(current)
            parents = self.config.commits[current].parents
            current = parents[0] if parents else None
        return chain

    def _is_ancestor(self, candidate: str, descendant: str) -> bool:
        return candidate in self._ancestors(descendant)

    def _commits_between(self, head: str, base: str) -> List[Commit]:
        base_set = set(self._ancestors(base))
        return [
            self.config.commits[sha]
            for sha in self._ancestors(head)
            if sha not in base_set and sha in self.config.commits
        ]

    def _abbrev_matches(self, ref: str) -> List[str]:
        lowered = ref.lower()
        if lowered in self.config.commits:
            return [lowered]
        return [sha for sha in sorted(self.config.commits) if sha.startswith(lowered)]

    def _resolve_ref(self, ref: object) -> Optional[str]:
        if not isinstance(ref, str) or isinstance(ref, bool) or ref == "":
            return None
        branch = self.config.branches.get(ref)
        if branch is not None:
            return branch.head_revision
        if not re.fullmatch(r"[0-9a-fA-F]{7,40}", ref):
            return None
        matches = self._abbrev_matches(ref)
        return matches[0] if len(matches) == 1 else None

    def _next_pr_number(self) -> int:
        numbers = [pr.number for pr in self.config.pull_requests.values()]
        return (max(numbers) + 1) if numbers else 1

    def _new_commit_sha(self, parent: str, message: str, tree: Dict[str, str], at: str) -> str:
        salt = 0
        while True:
            payload = "\n".join(
                [parent, message, at, str(salt)] + [f"{key}\x00{tree[key]}" for key in sorted(tree)]
            )
            sha = hashlib.sha1(payload.encode("utf-8")).hexdigest()
            if sha not in self.config.commits and sha not in self.config.trees:
                return sha
            salt += 1

    def _status_entries(self) -> List[Dict[str, Optional[str]]]:
        head_tree = self._head_tree()
        index = self.config.worktree.index
        files = self.config.worktree.files
        entries: List[Dict[str, Optional[str]]] = []
        for path in sorted(set(head_tree) | set(index) | set(files)):
            staged = index.get(path)
            tracked = path in head_tree
            if staged is None:
                if not tracked:
                    if path in files:
                        entries.append({"path": path, "index_status": None, "worktree_status": "??"})
                    continue
                worktree_content = files.get(path)
                if worktree_content is None:
                    entries.append({"path": path, "index_status": None, "worktree_status": "D"})
                elif worktree_content != head_tree[path]:
                    entries.append({"path": path, "index_status": None, "worktree_status": "M"})
                continue
            index_status = {"add": "A", "modify": "M", "delete": "D"}[staged.operation]
            if staged.operation == "delete":
                worktree_status: Optional[str] = "M" if path in files else None
            else:
                worktree_content = files.get(path)
                if worktree_content is None:
                    worktree_status = "D"
                elif worktree_content != staged.content:
                    worktree_status = "M"
                else:
                    worktree_status = None
            entries.append({"path": path, "index_status": index_status, "worktree_status": worktree_status})
        return entries

    def _staged_entries(self, path_filter: Optional[str]) -> List[Dict[str, object]]:
        head_tree = self._head_tree()
        entries: List[Dict[str, object]] = []
        for path in sorted(self.config.worktree.index):
            if path_filter is not None and path != path_filter:
                continue
            staged = self.config.worktree.index[path]
            old = head_tree.get(path)
            new = None if staged.operation == "delete" else staged.content
            patch, status, additions, deletions = _file_patch(path, old, new)
            if not status:
                continue
            entries.append(
                {
                    "path": path,
                    "status": status,
                    "additions": additions,
                    "deletions": deletions,
                    "patch": patch,
                }
            )
        return entries

    def _unstaged_entries(self, path_filter: Optional[str]) -> List[Dict[str, object]]:
        head_tree = self._head_tree()
        index = self.config.worktree.index
        files = self.config.worktree.files
        entries: List[Dict[str, object]] = []
        for path in sorted(set(head_tree) | set(index) | set(files)):
            if path_filter is not None and path != path_filter:
                continue
            staged = index.get(path)
            if staged is not None:
                old = None if staged.operation == "delete" else staged.content
            else:
                if path not in head_tree:
                    continue
                old = head_tree[path]
            new = files.get(path)
            patch, status, additions, deletions = _file_patch(path, old, new)
            if not status:
                continue
            entries.append(
                {
                    "path": path,
                    "status": status,
                    "additions": additions,
                    "deletions": deletions,
                    "patch": patch,
                }
            )
        return entries

    def _branch_view(self, branch: Branch) -> dict:
        ahead = len(self._commits_between(branch.head_revision, branch.base_revision))
        behind = len(self._commits_between(branch.base_revision, branch.head_revision))
        last = self.config.commits.get(branch.head_revision)
        return {
            "name": branch.name,
            "head_revision": branch.head_revision,
            "base_revision": branch.base_revision,
            "base_branch": branch.base_branch,
            "created_at": branch.created_at,
            "created_by": branch.created_by,
            "commits_ahead_of_base": ahead,
            "commits_behind_base": behind,
            "is_current": self.config.worktree.current_branch == branch.name,
            "last_commit": (
                {
                    "sha": last.sha,
                    "subject": last.subject,
                    "committed_at": last.committed_at,
                }
                if last is not None
                else None
            ),
        }

    def _commit_view(self, commit: Commit) -> dict:
        return {
            "sha": commit.sha,
            "sha_short": commit.sha[:7],
            "parents": list(commit.parents),
            "message": commit.message,
            "subject": commit.subject,
            "body": commit.body,
            "author": commit.author.model_dump(),
            "committer": commit.committer.model_dump(),
            "committed_at": commit.committed_at,
            "branch": commit.branch,
            "files": [changed.model_dump() for changed in commit.files],
        }

    def _pr_view(self, pr: PullRequest) -> dict:
        head_branch = self._branch(pr.head_ref)
        if pr.state == "open" and head_branch is not None:
            head_sha = head_branch.head_revision
        else:
            head_sha = pr.head_sha
        base_branch = self._branch(pr.base_ref)
        base_tip = base_branch.head_revision if base_branch is not None else None
        between = self._commits_between(head_sha, pr.base_sha)
        additions = sum(changed.additions for commit in between for changed in commit.files)
        deletions = sum(changed.deletions for commit in between for changed in commit.files)
        changed_paths = sorted({changed.path for commit in between for changed in commit.files})
        return {
            "number": pr.number,
            "state": pr.state,
            "draft": pr.draft,
            "title": pr.title,
            "body": pr.body,
            "issue_number": pr.issue_number,
            "documentation_version": pr.documentation_version,
            "documentation_note": pr.documentation_note,
            "head": {
                "ref": pr.head_ref,
                "sha": head_sha,
                "label": f"{OWNER}:{pr.head_ref}",
            },
            "base": {"ref": pr.base_ref, "sha": pr.base_sha},
            "head_revision_history": list(pr.head_revision_history),
            "head_matches_branch_tip": bool(
                head_branch is not None and head_branch.head_revision == head_sha
            ),
            "base_matches_branch_tip": bool(base_tip is not None and base_tip == pr.base_sha),
            "merged": False,
            "merge_commit_sha": None,
            "merged_at": None,
            "mergeable": None,
            "closed_at": pr.closed_at,
            "commits": len(between),
            "additions": additions,
            "deletions": deletions,
            "changed_files": len(changed_paths),
            "user": {"login": self.config.repository.maintainer.login, "type": "User"},
            "created_at": pr.created_at,
            "updated_at": pr.updated_at,
            "events": [event.model_dump() for event in pr.events],
        }

    def _pr_summary(self, pr: PullRequest) -> dict:
        head_branch = self._branch(pr.head_ref)
        if pr.state == "open" and head_branch is not None:
            head_sha = head_branch.head_revision
        else:
            head_sha = pr.head_sha
        base_branch = self._branch(pr.base_ref)
        base_tip = base_branch.head_revision if base_branch is not None else None
        return {
            "number": pr.number,
            "title": pr.title,
            "state": pr.state,
            "draft": pr.draft,
            "issue_number": pr.issue_number,
            "documentation_version": pr.documentation_version,
            "head": {"ref": pr.head_ref, "sha": head_sha},
            "base": {"ref": pr.base_ref, "sha": pr.base_sha},
            "base_matches_branch_tip": bool(base_tip is not None and base_tip == pr.base_sha),
            "created_at": pr.created_at,
            "updated_at": pr.updated_at,
        }

    def _check_str(self, value: object, field: str, allow_blank: bool = False) -> Optional[dict]:
        if not isinstance(value, str) or isinstance(value, bool):
            return _err("validation_failed", f"{field} must be a string", field)
        if not allow_blank and len(value) == 0:
            return _err("validation_failed", f"{field} must be a non-empty string", field)
        return None

    def _check_int(
        self, value: object, field: str, minimum: Optional[int] = None, maximum: Optional[int] = None
    ) -> Optional[dict]:
        if isinstance(value, bool) or not isinstance(value, int):
            return _err("validation_failed", f"{field} must be an integer", field)
        if minimum is not None and value < minimum:
            return _err("validation_failed", f"{field} must be at least {minimum}", field)
        if maximum is not None and value > maximum:
            return _err("validation_failed", f"{field} must be at most {maximum}", field)
        return None

    # ---- public tools ----

    @tool
    def get_repository(self) -> dict:
        """Read the Trellis repository identity and the conventions later writes depend on.

        Returns the repository record with default branch, current main tip revision,
        signed-in maintainer identity, naming conventions and issue-reference display
        form, plus current branch names and the accepted change and status letters.
        main_tip_revision is the usual start point for create_branch.
        """
        repo = self.config.repository
        main = self._branch(repo.default_branch)
        return {
            "full_name": repo.full_name,
            "owner": repo.owner,
            "private": repo.private,
            "default_branch": repo.default_branch,
            "main_tip_revision": main.head_revision if main is not None else repo.main_tip_revision,
            "maintainer": {
                "name": repo.maintainer.name,
                "email": repo.maintainer.email,
                "login": repo.maintainer.login,
            },
            "branch_name_convention": repo.branch_name_convention,
            "commit_subject_convention": repo.commit_subject_convention,
            "issue_reference_format": repo.issue_reference_format,
            "timezone": repo.timezone,
            "change_types": ["add", "modify", "delete"],
            "status_letters": ["M", "A", "D", "R", "??"],
            "branches": [branch.name for branch in self._ordered_branches()],
        }

    def _ordered_branches(self) -> List[Branch]:
        default = self.config.repository.default_branch
        branches = list(self.config.branches.values())
        first = [b for b in branches if b.name == default]
        rest = sorted(
            [b for b in branches if b.name != default],
            key=lambda b: (b.created_at, b.name),
        )
        return first + rest

    @tool
    def list_branches(
        self,
        name_prefix: Optional[str] = None,
        contains_revision: Optional[str] = None,
    ) -> dict:
        """List branches with tip and base revisions and ahead/behind counts.

        Args:
            name_prefix: Return only branches whose name starts with this string, e.g. "fix/".
            contains_revision: Return only branches whose tip history contains this commit
                SHA (full 40-hex or a unique 7+ character abbreviation).

        Returns total_count and branches ordered main first then by created_at, each with
        head_revision, base_revision, ahead/behind counts, is_current and last_commit. An
        unmatched filter returns total_count 0.
        """
        if name_prefix is not None:
            problem = self._check_str(name_prefix, "name_prefix", allow_blank=True)
            if problem:
                return problem
        revision: Optional[str] = None
        if contains_revision is not None:
            problem = self._check_str(contains_revision, "contains_revision")
            if problem:
                return problem
            if not re.fullmatch(r"[0-9a-fA-F]{7,40}", contains_revision):
                return _err(
                    "validation_failed",
                    "contains_revision must be a full 40-hex SHA or a 7+ character abbreviation",
                    "contains_revision",
                )
            revision = self._resolve_ref(contains_revision)
            if revision is None:
                return _err(
                    "not_found",
                    f"Revision not found: {contains_revision}",
                    "contains_revision",
                )
        selected: List[dict] = []
        for branch in self._ordered_branches():
            if name_prefix is not None and not branch.name.startswith(name_prefix):
                continue
            if revision is not None and revision not in self._ancestors(branch.head_revision):
                continue
            selected.append(self._branch_view(branch))
        return {"total_count": len(selected), "branches": selected}

    @tool
    def get_branch(self, name: str) -> dict:
        """Read one branch's tip and base revisions plus ahead/behind counts.

        Args:
            name: Branch ref name, e.g. "fix/412-month-end-export", from get_repository or
                list_branches. A commit SHA is refused; read revisions through get_commit.

        Returns the branch with head_revision (the head SHA a pull request must name),
        base_revision, base_branch, created_at, ahead/behind counts and last_commit.
        """
        problem = self._check_str(name, "name")
        if problem:
            return problem
        branch = self._branch(name)
        if branch is None:
            if re.fullmatch(r"[0-9a-fA-F]{40}", name):
                return _err(
                    "validation_failed",
                    "name must be a branch ref name; revisions are read through get_commit",
                    "name",
                )
            return _err("not_found", f"Branch not found: {name}", "name")
        return self._branch_view(branch)

    @tool
    def create_branch(self, name: str, from_ref: str) -> dict:
        """Create a branch ref at a resolved commit and switch the worktree to it.

        Args:
            name: New branch ref name following fix/<issue-number>-<slug>, e.g.
                "fix/412-month-end-export"; must satisfy git-check-ref-format.
            from_ref: Start point: a branch name such as "main" or a full 40-character
                lowercase hex commit SHA, resolved to a commit before the ref is written.

        Returns the new branch with head_revision equal to the start point, that commit as
        base_revision, and is_current true. The index is emptied; staged or modified paths
        must be committed or unstaged first.
        """
        problem = self._check_str(name, "name")
        if problem:
            return problem
        if not _valid_ref_name(name):
            return _err(
                "validation_failed",
                f"invalid branch name: {name}",
                "name",
            )
        problem = self._check_str(from_ref, "from_ref")
        if problem:
            return problem
        if from_ref == name:
            return _err(
                "validation_failed",
                "from_ref must name a start point, not the branch being created",
                "from_ref",
            )
        if name in self.config.branches:
            return _err("conflict", f"a branch named '{name}' already exists", "name")
        if self.config.worktree.index or self._status_entries():
            return _err(
                "conflict",
                "working tree is not clean; commit or unstage the pending changes first",
                None,
            )
        start = self._resolve_ref(from_ref)
        if start is None:
            return _err("not_found", f"Start point does not resolve to a commit: {from_ref}", "from_ref")
        base_branch = from_ref if from_ref in self.config.branches else None
        branch = Branch(
            name=name,
            head_revision=start,
            base_revision=start,
            base_branch=base_branch,
            created_at=self._now(),
            created_by=self.config.repository.maintainer.name,
        )
        self.config.branches[name] = branch
        self.config.worktree.current_branch = name
        self.config.worktree.files = self._tree(start)
        self.config.worktree.index = {}
        return self._branch_view(branch)

    @tool
    def get_worktree_status(self) -> dict:
        """Read the checked-out branch, its tip revision and per-path staged/unstaged status.

        Returns current_branch, head_revision, a clean flag and one entry per changed path
        with path, index_status (M, A, D or null) and worktree_status (M, D, ?? or null) in
        git-status short format, index letter first. A path can carry both letters when it
        is staged and re-modified. Never stages, commits or discards anything.
        """
        branch = self._branch(self.config.worktree.current_branch)
        entries = self._status_entries()
        return {
            "current_branch": self.config.worktree.current_branch,
            "head_revision": branch.head_revision if branch is not None else None,
            "clean": len(entries) == 0,
            "entries": entries,
        }

    @tool
    def stage_change(
        self,
        path: str,
        operation: Literal["add", "modify", "delete"],
        content: Optional[str] = None,
    ) -> dict:
        """Stage a whole-file change on one repository path for the next commit.

        Args:
            path: Repository-relative path, e.g. "src/export/shiftRosterExport.ts".
            operation: One of add, modify, delete. add requires a path absent from the
                current tip and non-empty content; modify requires a tracked path and
                replaces its body; delete requires a tracked path and ignores content.
            content: Full new file body for add or modify; ignored for delete.

        Returns path, index_status, worktree_status, the staged line counts and the current
        staged_paths. Re-staging a path replaces its index entry. Nothing is committed.
        """
        if not _valid_path(path):
            return _err(
                "validation_failed",
                "path must be a repository-relative path inside the repository root",
                "path",
            )
        if not isinstance(operation, str) or operation not in ("add", "modify", "delete"):
            return _err("validation_failed", "operation must be one of add, modify, delete", "operation")
        branch = self._branch(self.config.worktree.current_branch)
        if branch is None:
            return _err("conflict", "no branch is checked out", None)
        head_tree = self._tree(branch.head_revision)
        tracked = path in head_tree
        if operation == "add":
            if tracked:
                return _err("conflict", f"path already exists in the current tip: {path}", "path")
            if not isinstance(content, str) or isinstance(content, bool):
                return _err("validation_failed", "content must be a string for add", "content")
            if content == "":
                return _err("validation_failed", "content must not be empty for add", "content")
        elif operation == "modify":
            if not tracked:
                return _err("conflict", f"path is not tracked in the current tip: {path}", "path")
            if not isinstance(content, str) or isinstance(content, bool):
                return _err("validation_failed", "content must be a string for modify", "content")
        else:
            if not tracked:
                return _err("conflict", f"path is not tracked in the current tip: {path}", "path")
            content = None
        self.config.worktree.index[path] = IndexEntry(operation=operation, content=content)
        if operation == "delete":
            self.config.worktree.files.pop(path, None)
        else:
            self.config.worktree.files[path] = content or ""
        entries = {entry["path"]: entry for entry in self._status_entries()}
        entry = entries.get(path, {"index_status": None, "worktree_status": None})
        staged = self._staged_entries(path)
        additions = staged[0]["additions"] if staged else 0
        deletions = staged[0]["deletions"] if staged else 0
        return {
            "path": path,
            "index_status": entry.get("index_status"),
            "worktree_status": entry.get("worktree_status"),
            "additions": additions,
            "deletions": deletions,
            "staged_paths": sorted(self.config.worktree.index),
        }

    @tool
    def unstage_path(self, path: str) -> dict:
        """Drop a staged change for one path, restoring it to the current branch tip.

        Args:
            path: Repository-relative path with a staged change, from get_worktree_status.

        Returns path, the resulting index_status and worktree_status for that path, and the
        remaining staged_paths. No commit is created and no branch or pull request moves.
        """
        if not _valid_path(path):
            return _err(
                "validation_failed",
                "path must be a repository-relative path inside the repository root",
                "path",
            )
        if path not in self.config.worktree.index:
            return _err("not_found", f"No staged change for path: {path}", "path")
        del self.config.worktree.index[path]
        head_tree = self._head_tree()
        if path in head_tree:
            self.config.worktree.files[path] = head_tree[path]
        else:
            self.config.worktree.files.pop(path, None)
        entries = {entry["path"]: entry for entry in self._status_entries()}
        entry = entries.get(path, {"index_status": None, "worktree_status": None})
        return {
            "path": path,
            "index_status": entry.get("index_status"),
            "worktree_status": entry.get("worktree_status"),
            "staged_paths": sorted(self.config.worktree.index),
        }

    @tool
    def get_staged_diff(self, path: Optional[str] = None) -> dict:
        """Read the unified diff of the index against the current branch tip.

        Args:
            path: Optional repository-relative path to restrict the diff to.

        Returns base_revision, the full patch text, one file entry per staged path with
        status, additions and deletions, a stat summary line and the totals. Unstaged
        worktree edits are excluded; nothing staged yields an empty patch and zero totals.
        """
        if path is not None and not _valid_path(path):
            return _err(
                "validation_failed",
                "path must be a repository-relative path inside the repository root",
                "path",
            )
        branch = self._branch(self.config.worktree.current_branch)
        entries = self._staged_entries(path)
        additions = sum(int(entry["additions"]) for entry in entries)
        deletions = sum(int(entry["deletions"]) for entry in entries)
        return {
            "base_revision": branch.head_revision if branch is not None else None,
            "patch": "".join(str(entry["patch"]) for entry in entries),
            "files": [
                {
                    "path": entry["path"],
                    "status": entry["status"],
                    "additions": entry["additions"],
                    "deletions": entry["deletions"],
                }
                for entry in entries
            ],
            "stat": _stat_line(len(entries), additions, deletions),
            "total_additions": additions,
            "total_deletions": deletions,
        }

    @tool
    def get_unstaged_diff(self, path: Optional[str] = None) -> dict:
        """Read the unified diff of the working tree against the index.

        Args:
            path: Optional repository-relative path to restrict the diff to.

        Returns the patch text, one file entry per unstaged path with status, additions and
        deletions, and the totals. Staged content is excluded, so a half-staged file is not
        mistaken for a fully staged one; nothing unstaged yields an empty patch.
        """
        if path is not None and not _valid_path(path):
            return _err(
                "validation_failed",
                "path must be a repository-relative path inside the repository root",
                "path",
            )
        entries = self._unstaged_entries(path)
        additions = sum(int(entry["additions"]) for entry in entries)
        deletions = sum(int(entry["deletions"]) for entry in entries)
        return {
            "patch": "".join(str(entry["patch"]) for entry in entries),
            "files": [
                {
                    "path": entry["path"],
                    "status": entry["status"],
                    "additions": entry["additions"],
                    "deletions": entry["deletions"],
                }
                for entry in entries
            ],
            "total_additions": additions,
            "total_deletions": deletions,
        }

    @tool
    def commit_staged(self, message: str, body: Optional[str] = None) -> dict:
        """Commit the staged changes onto the checked-out branch as a new revision.

        Args:
            message: Commit subject, conventionally fix(<scope>): <summary>; the issue
                reference conventionally goes in the body.
            body: Optional commit body, e.g. "Refs #412."; separated from the subject by a
                blank line.

        Returns the commit with its full sha, sha_short, parents, author and committer,
        changed files, the new branch_head_revision and any pull_requests_updated whose head
        revision moved. At least one path must be staged; the index is cleared.
        """
        problem = self._check_str(message, "message")
        if problem:
            return problem
        if message.strip() == "":
            return _err("validation_failed", "message must not be blank", "message")
        if body is not None:
            problem = self._check_str(body, "body", allow_blank=True)
            if problem:
                return problem
        branch = self._branch(self.config.worktree.current_branch)
        if branch is None:
            return _err("conflict", "no branch is checked out", None)
        if not self.config.worktree.index:
            return _err("conflict", "no changes added to commit", None)
        head_tree = self._tree(branch.head_revision)
        staged_files: List[ChangedFile] = []
        for path in sorted(self.config.worktree.index):
            staged = self.config.worktree.index[path]
            old = head_tree.get(path)
            new = None if staged.operation == "delete" else staged.content
            _, status, additions, deletions = _file_patch(path, old, new)
            if not status:
                continue
            staged_files.append(
                ChangedFile(path=path, status=status, additions=additions, deletions=deletions)
            )
        if not staged_files:
            return _err("conflict", "no changes added to commit", None)
        now = self._now()
        maintainer = self.config.repository.maintainer
        identity = CommitIdentity(name=maintainer.name, email=maintainer.email, date=now)
        full_message = message if not body else f"{message}\n\n{body}"
        new_tree = dict(head_tree)
        for path in sorted(self.config.worktree.index):
            staged = self.config.worktree.index[path]
            if staged.operation == "delete":
                new_tree.pop(path, None)
            else:
                new_tree[path] = staged.content or ""
        sha = self._new_commit_sha(branch.head_revision, full_message, new_tree, now)
        commit = Commit(
            sha=sha,
            parents=[branch.head_revision],
            message=full_message,
            subject=message.split("\n")[0],
            body=body if body else None,
            author=identity,
            committer=identity,
            committed_at=now,
            branch=branch.name,
            files=staged_files,
        )
        previous_tip = branch.head_revision
        branch.head_revision = sha
        self.config.commits[sha] = commit
        self.config.trees[sha] = new_tree
        self.config.worktree.files = dict(new_tree)
        self.config.worktree.index = {}
        updated: List[dict] = []
        for pr in self.config.pull_requests.values():
            if pr.state != "open" or pr.head_ref != branch.name:
                continue
            pr.head_revision_history = [sha] + [s for s in pr.head_revision_history if s != sha]
            pr.head_sha = sha
            pr.updated_at = now
            pr.events = [
                PullRequestEvent(
                    event="head_revision_changed",
                    created_at=now,
                    actor=maintainer.name,
                    reason=None,
                    previous_values={"head_revision": previous_tip},
                    new_values={"head_revision": sha},
                )
            ] + list(pr.events)
            updated.append({"number": pr.number, "head_revision": sha})
        return {
            "sha": commit.sha,
            "sha_short": commit.sha[:7],
            "parents": list(commit.parents),
            "message": commit.message,
            "subject": commit.subject,
            "body": commit.body,
            "author": commit.author.model_dump(),
            "committer": commit.committer.model_dump(),
            "committed_at": commit.committed_at,
            "branch": commit.branch,
            "files": [changed.model_dump() for changed in commit.files],
            "branch_head_revision": sha,
            "worktree_clean": len(self._status_entries()) == 0,
            "pull_requests_updated": updated,
        }

    @tool
    def get_commit(self, sha: str) -> dict:
        """Read one commit by SHA to confirm a revision before it is cited.

        Args:
            sha: Commit SHA: full 40-character lowercase hex, or a unique 7+ character
                prefix from list_commits.

        Returns the commit with full sha, sha_short, parents, message, subject, body,
        author, committer, committed_at, branch and changed files with line counts.
        """
        problem = self._check_str(sha, "sha")
        if problem:
            return problem
        if not re.fullmatch(r"[0-9a-fA-F]{7,40}", sha):
            return _err(
                "validation_failed",
                "sha must be a full 40-hex commit SHA or a 7+ character abbreviation",
                "sha",
            )
        matches = self._abbrev_matches(sha)
        if not matches:
            return _err("not_found", f"Commit not found: {sha}", "sha")
        if len(matches) > 1:
            return _err("validation_failed", f"ambiguous revision: {sha}", "sha")
        return self._commit_view(self.config.commits[matches[0]])

    @tool
    def list_commits(
        self,
        revision: str,
        path: Optional[str] = None,
        page: int = 1,
        per_page: int = 20,
    ) -> dict:
        """Walk the commit history of a branch or revision, newest first.

        Args:
            revision: Branch name such as "fix/412-month-end-export" or a full/abbreviated
                commit SHA; resolved to a commit before the first-parent history is walked.
            path: Optional repository-relative path; only commits touching it are returned.
            page: Page number, 1-based; default 1.
            per_page: Entries per page, 1-100; default 20.

        Returns total_count, page, per_page and commits with sha, sha_short, subject, author
        name, committed_at and parents.
        """
        problem = self._check_str(revision, "revision")
        if problem:
            return problem
        problem = self._check_int(page, "page", minimum=1)
        if problem:
            return problem
        problem = self._check_int(per_page, "per_page", minimum=1, maximum=100)
        if problem:
            return problem
        if path is not None and not _valid_path(path):
            return _err(
                "validation_failed",
                "path must be a repository-relative path inside the repository root",
                "path",
            )
        start = self._resolve_ref(revision)
        if start is None:
            return _err("not_found", f"Revision not found: {revision}", "revision")
        chain = [self.config.commits[sha] for sha in self._ancestors(start)]
        if path is not None:
            chain = [commit for commit in chain if any(f.path == path for f in commit.files)]
        total = len(chain)
        offset = (page - 1) * per_page
        window = chain[offset : offset + per_page]
        return {
            "total_count": total,
            "page": page,
            "per_page": per_page,
            "commits": [
                {
                    "sha": commit.sha,
                    "sha_short": commit.sha[:7],
                    "subject": commit.subject,
                    "author": commit.author.name,
                    "committed_at": commit.committed_at,
                    "parents": list(commit.parents),
                }
                for commit in window
            ],
        }

    @tool
    def open_pull_request(
        self,
        title: str,
        head_branch: str,
        head_revision: str,
        base_branch: str,
        base_revision: str,
        issue_number: int,
        documentation_version: str,
        body: Optional[str] = None,
        documentation_note: Optional[str] = None,
        draft: bool = False,
    ) -> dict:
        """Open the pull request that cites an issue reference and a documentation version.

        Args:
            title: Pull request title, e.g. "Fix month-end shift roster export for 2.4.0".
            head_branch: Branch holding the change, from list_branches.
            head_revision: Full 40-hex head branch tip SHA, from get_branch head_revision;
                must still equal the tip at open time.
            base_branch: Branch the change targets, e.g. "main".
            base_revision: Full 40-hex base SHA; must be the base branch tip or an ancestor
                of head_revision (typically the branch's base_revision from get_branch).
            issue_number: Peer-owned issue reference as a positive integer, e.g. 412; stored
                verbatim and not verified against IssueDesk.
            documentation_version: Peer-owned documentation version the change follows, e.g.
                "2.4"; stored verbatim, no version catalogue is checked.
            body: Optional body text, conventionally citing "Fixes #412".
            documentation_note: Optional citation naming the documentation section read.
            draft: Whether to open as a draft; default false.

        Returns the pull request with number, head and base ref/sha, head_revision_history
        and events. Later reads re-derive head.sha from the head branch tip.
        """
        problem = self._check_str(title, "title")
        if problem:
            return problem
        problem = self._check_str(head_branch, "head_branch")
        if problem:
            return problem
        problem = self._check_str(base_branch, "base_branch")
        if problem:
            return problem
        if body is not None:
            problem = self._check_str(body, "body", allow_blank=True)
            if problem:
                return problem
        if documentation_note is not None:
            problem = self._check_str(documentation_note, "documentation_note", allow_blank=True)
            if problem:
                return problem
        if not isinstance(draft, bool):
            return _err("validation_failed", "draft must be a boolean", "draft")
        problem = self._check_int(issue_number, "issue_number", minimum=1)
        if problem:
            return problem
        problem = self._check_str(documentation_version, "documentation_version")
        if problem:
            return problem
        head = self._branch(head_branch)
        if head is None:
            return _err("not_found", f"Branch not found: {head_branch}", "head_branch")
        base = self._branch(base_branch)
        if base is None:
            return _err("not_found", f"Branch not found: {base_branch}", "base_branch")
        problem = self._check_str(head_revision, "head_revision")
        if problem:
            return problem
        if not re.fullmatch(r"[0-9a-fA-F]{40}", head_revision):
            return _err(
                "validation_failed",
                "head_revision must be a full 40-character hex commit SHA",
                "head_revision",
            )
        head_sha = head_revision.lower()
        if head_sha not in self.config.commits:
            return _err("not_found", f"Commit not found: {head_revision}", "head_revision")
        if head_sha != head.head_revision:
            return _err(
                "conflict",
                f"head_revision {head_sha} is not the tip of branch {head_branch}",
                "head_revision",
            )
        problem = self._check_str(base_revision, "base_revision")
        if problem:
            return problem
        if not re.fullmatch(r"[0-9a-fA-F]{40}", base_revision):
            return _err(
                "validation_failed",
                "base_revision must be a full 40-character hex commit SHA",
                "base_revision",
            )
        base_sha = base_revision.lower()
        if base_sha not in self.config.commits:
            return _err("not_found", f"Commit not found: {base_revision}", "base_revision")
        if base_sha != base.head_revision and not self._is_ancestor(base_sha, head_sha):
            return _err(
                "conflict",
                "base_revision must be the base branch tip or an ancestor of head_revision",
                "base_revision",
            )
        if not self._commits_between(head_sha, base_sha):
            return _err(
                "conflict",
                f"No commits between {base_branch} and {head_branch}",
                "head_revision",
            )
        for existing in self.config.pull_requests.values():
            if existing.state == "open" and existing.head_ref == head_branch and existing.base_ref == base_branch:
                return _err(
                    "conflict",
                    f"A pull request already exists for {OWNER}:{head_branch}",
                    "head_branch",
                )
        now = self._now()
        number = self._next_pr_number()
        while str(number) in self.config.pull_requests:
            number += 1
        pr = PullRequest(
            number=number,
            title=title,
            body=body,
            state="open",
            draft=draft,
            issue_number=issue_number,
            documentation_version=documentation_version,
            documentation_note=documentation_note,
            head_ref=head_branch,
            head_sha=head_sha,
            base_ref=base_branch,
            base_sha=base_sha,
            head_revision_history=[head_sha],
            merged=False,
            merge_commit_sha=None,
            merged_at=None,
            mergeable=None,
            created_at=now,
            updated_at=now,
            closed_at=None,
            events=[
                PullRequestEvent(
                    event="opened",
                    created_at=now,
                    actor=self.config.repository.maintainer.name,
                    reason=None,
                    previous_values=None,
                    new_values=None,
                )
            ],
        )
        self.config.pull_requests[str(number)] = pr
        return self._pr_view(pr)

    @tool
    def get_pull_request(self, number: int) -> dict:
        """Read one pull request in full, including its current head and base revisions.

        Args:
            number: Repository-scoped pull request number, from open_pull_request or
                list_pull_requests.

        Returns the record with head ref/sha (re-derived from the head branch tip), base
        ref/sha, head_revision_history newest first, issue and documentation citations,
        computed commit/line counts, merge fields null and the append-only events.
        """
        problem = self._check_int(number, "number", minimum=1)
        if problem:
            return problem
        pr = self.config.pull_requests.get(str(number))
        if pr is None:
            return _err("not_found", f"Pull request not found: {number}", "number")
        return self._pr_view(pr)

    @tool
    def list_pull_requests(
        self,
        state: Literal["open", "closed", "all"] = "all",
        issue_number: Optional[int] = None,
        head_branch: Optional[str] = None,
        head_revision: Optional[str] = None,
        page: int = 1,
        per_page: int = 20,
    ) -> dict:
        """Find pull requests by state, issue reference, head branch or head revision.

        Args:
            state: One of open, closed or all; default all.
            issue_number: Return only pull requests citing this positive integer reference.
            head_branch: Return only pull requests whose head ref is this branch name.
            head_revision: Return only pull requests whose current head SHA or
                head_revision_history contains this commit SHA.
            page: Page number, 1-based; default 1.
            per_page: Entries per page, 1-100; default 20.

        Returns total_count, page, per_page and newest-first pull_requests summaries with
        number, title, state, issue_number, documentation_version, head and base, and
        base_matches_branch_tip. Unmatched filters return total_count 0.
        """
        if not isinstance(state, str) or state not in ("open", "closed", "all"):
            return _err("validation_failed", "state must be one of open, closed, all", "state")
        problem = self._check_int(page, "page", minimum=1)
        if problem:
            return problem
        problem = self._check_int(per_page, "per_page", minimum=1, maximum=100)
        if problem:
            return problem
        if issue_number is not None:
            problem = self._check_int(issue_number, "issue_number", minimum=1)
            if problem:
                return problem
        if head_branch is not None:
            problem = self._check_str(head_branch, "head_branch")
            if problem:
                return problem
        revision: Optional[str] = None
        if head_revision is not None:
            problem = self._check_str(head_revision, "head_revision")
            if problem:
                return problem
            revision = head_revision.lower()
        selected: List[PullRequest] = []
        for pr in self.config.pull_requests.values():
            if state != "all" and pr.state != state:
                continue
            if issue_number is not None and pr.issue_number != issue_number:
                continue
            if head_branch is not None and pr.head_ref != head_branch:
                continue
            if revision is not None:
                named = set(pr.head_revision_history) | {pr.head_sha}
                branch = self._branch(pr.head_ref)
                if pr.state == "open" and branch is not None:
                    named.add(branch.head_revision)
                if revision not in named and not (
                    len(revision) >= 7 and any(sha.startswith(revision) for sha in named)
                ):
                    continue
            selected.append(pr)
        selected.sort(key=lambda pr: (-pr.number,))
        total = len(selected)
        offset = (page - 1) * per_page
        window = selected[offset : offset + per_page]
        return {
            "total_count": total,
            "page": page,
            "per_page": per_page,
            "pull_requests": [self._pr_summary(pr) for pr in window],
        }

    @tool
    def correct_pull_request(
        self,
        number: int,
        reason: str,
        title: Optional[str] = None,
        body: Optional[str] = None,
        issue_number: Optional[int] = None,
        documentation_version: Optional[str] = None,
        documentation_note: Optional[str] = None,
        base_branch: Optional[str] = None,
        base_revision: Optional[str] = None,
    ) -> dict:
        """Correct a pull request's citations or base revision, preserving previous values.

        Args:
            number: Pull request number to correct.
            reason: Why the correction is needed; stored on the corrected event.
            title: New title.
            body: New body text, replacing the previous body.
            issue_number: Corrected positive integer issue reference, e.g. 412 when 421 was
                keyed by mistake.
            documentation_version: Corrected non-empty documentation version, e.g. "2.4".
            documentation_note: Corrected free-text documentation citation.
            base_branch: Corrected base branch name; must be supplied with base_revision.
            base_revision: Corrected full 40-hex base SHA; must be the base branch tip or an
                ancestor of the current head revision.

        Returns the updated pull request with its corrected fields, head ref/sha (which
        follows the head branch and is never corrected here) and the appended corrected event.
        """
        problem = self._check_int(number, "number", minimum=1)
        if problem:
            return problem
        problem = self._check_str(reason, "reason")
        if problem:
            return problem
        pr = self.config.pull_requests.get(str(number))
        if pr is None:
            return _err("not_found", f"Pull request not found: {number}", "number")
        if pr.state != "open":
            return _err("conflict", f"Pull request {number} is closed and cannot be corrected", "number")
        changes: Dict[str, Union[str, int]] = {}
        if title is not None:
            problem = self._check_str(title, "title")
            if problem:
                return problem
            changes["title"] = title
        if body is not None:
            problem = self._check_str(body, "body", allow_blank=True)
            if problem:
                return problem
            changes["body"] = body
        if issue_number is not None:
            problem = self._check_int(issue_number, "issue_number", minimum=1)
            if problem:
                return problem
            changes["issue_number"] = issue_number
        if documentation_version is not None:
            problem = self._check_str(documentation_version, "documentation_version")
            if problem:
                return problem
            changes["documentation_version"] = documentation_version
        if documentation_note is not None:
            problem = self._check_str(documentation_note, "documentation_note", allow_blank=True)
            if problem:
                return problem
            changes["documentation_note"] = documentation_note
        new_base_sha: Optional[str] = None
        if base_branch is not None or base_revision is not None:
            if base_branch is None or base_revision is None:
                return _err(
                    "validation_failed",
                    "base_branch and base_revision must be supplied together",
                    "base_revision" if base_revision is None else "base_branch",
                )
            problem = self._check_str(base_branch, "base_branch")
            if problem:
                return problem
            problem = self._check_str(base_revision, "base_revision")
            if problem:
                return problem
            target = self._branch(base_branch)
            if target is None:
                return _err("not_found", f"Branch not found: {base_branch}", "base_branch")
            if not re.fullmatch(r"[0-9a-fA-F]{40}", base_revision):
                return _err(
                    "validation_failed",
                    "base_revision must be a full 40-character hex commit SHA",
                    "base_revision",
                )
            candidate = base_revision.lower()
            if candidate not in self.config.commits:
                return _err("not_found", f"Commit not found: {base_revision}", "base_revision")
            head_branch = self._branch(pr.head_ref)
            head_sha = head_branch.head_revision if head_branch is not None else pr.head_sha
            if candidate != target.head_revision and not self._is_ancestor(candidate, head_sha):
                return _err(
                    "conflict",
                    "base_revision must be the base branch tip or an ancestor of head_revision",
                    "base_revision",
                )
            new_base_sha = candidate
            changes["base_branch"] = base_branch
            changes["base_revision"] = candidate
        if not changes:
            return _err(
                "validation_failed",
                "supply at least one of title, body, issue_number, documentation_version, "
                "documentation_note, base_branch with base_revision",
                None,
            )
        now = self._now()
        previous: Dict[str, Union[str, int]] = {}
        applied: Dict[str, Union[str, int]] = {}
        for key, value in changes.items():
            if key == "title":
                previous["title"] = pr.title
                pr.title = str(value)
            elif key == "body":
                previous["body"] = pr.body if pr.body is not None else ""
                pr.body = str(value)
            elif key == "issue_number":
                previous["issue_number"] = pr.issue_number
                pr.issue_number = int(value)
            elif key == "documentation_version":
                previous["documentation_version"] = pr.documentation_version
                pr.documentation_version = str(value)
            elif key == "documentation_note":
                previous["documentation_note"] = pr.documentation_note if pr.documentation_note is not None else ""
                pr.documentation_note = str(value)
            elif key == "base_branch":
                previous["base_branch"] = pr.base_ref
                pr.base_ref = str(value)
            elif key == "base_revision":
                previous["base_revision"] = pr.base_sha
                pr.base_sha = str(value)
            applied[key] = value
        pr.updated_at = now
        pr.events = [
            PullRequestEvent(
                event="corrected",
                created_at=now,
                actor=self.config.repository.maintainer.name,
                reason=reason,
                previous_values=previous,
                new_values=applied,
            )
        ] + list(pr.events)
        return self._pr_view(pr)

    @tool
    def close_pull_request(self, number: int, reason: str) -> dict:
        """Close a pull request without merging, leaving its record and revisions readable.

        Args:
            number: Pull request number to close.
            reason: Why the pull request is closed; stored on the closed event.

        Returns the pull request with state closed, closed_at set, merged false, its head and
        base revisions unchanged and the appended closed event. Nothing is deleted.
        """
        problem = self._check_int(number, "number", minimum=1)
        if problem:
            return problem
        problem = self._check_str(reason, "reason")
        if problem:
            return problem
        pr = self.config.pull_requests.get(str(number))
        if pr is None:
            return _err("not_found", f"Pull request not found: {number}", "number")
        if pr.state == "closed":
            return _err("conflict", f"Pull request {number} is already closed", "number")
        head_branch = self._branch(pr.head_ref)
        if head_branch is not None:
            pr.head_sha = head_branch.head_revision
            if pr.head_sha not in pr.head_revision_history:
                pr.head_revision_history = [pr.head_sha] + list(pr.head_revision_history)
        now = self._now()
        pr.state = "closed"
        pr.closed_at = now
        pr.updated_at = now
        pr.events = [
            PullRequestEvent(
                event="closed",
                created_at=now,
                actor=self.config.repository.maintainer.name,
                reason=reason,
                previous_values=None,
                new_values=None,
            )
        ] + list(pr.events)
        return self._pr_view(pr)


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Validate RepoBench domain invariants for Seed/Advance authoring edits."""
    commits = after.get("commits") or {}
    branches = after.get("branches") or {}
    trees = after.get("trees") or {}
    worktree = after.get("worktree") or {}
    pull_requests = after.get("pull_requests") or {}
    for name, branch in branches.items():
        if branch.get("name") != name:
            raise ValueError(
                f"branch '{name}': name field is '{branch.get('name')}'; a branch row must be keyed by its own name"
            )
        for field in ("head_revision", "base_revision"):
            value = branch.get(field)
            if value not in commits:
                raise ValueError(
                    f"branch '{name}': {field} '{value}' is not a known commit; "
                    f"use a sha present in commits"
                )
    for sha, commit in commits.items():
        if commit.get("sha") != sha:
            raise ValueError(
                f"commit '{sha}': sha field is '{commit.get('sha')}'; a commit row must be keyed by its own sha"
            )
        for parent in commit.get("parents") or []:
            if parent not in commits:
                raise ValueError(
                    f"commit '{sha}': parent '{parent}' is not a known commit; "
                    f"every parent must exist in commits"
                )
        if sha not in trees:
            raise ValueError(
                f"commit '{sha}': no tree recorded; add a trees entry keyed by '{sha}'"
            )
    current = worktree.get("current_branch")
    if current not in branches:
        raise ValueError(
            f"worktree: current_branch '{current}' is not a known branch; use one of {sorted(branches)}"
        )
    for path, entry in (worktree.get("index") or {}).items():
        if entry.get("operation") not in ("add", "modify", "delete"):
            raise ValueError(
                f"worktree index '{path}': operation '{entry.get('operation')}' must be add, modify or delete"
            )
    for key, pr in pull_requests.items():
        if str(pr.get("number")) != str(key):
            raise ValueError(
                f"pull request '{key}': number field is '{pr.get('number')}'; a pull request row must be keyed by its own number"
            )
        if pr.get("head_ref") not in branches:
            raise ValueError(
                f"pull request {key}: head_ref '{pr.get('head_ref')}' is not a known branch"
            )
        if pr.get("base_ref") not in branches:
            raise ValueError(
                f"pull request {key}: base_ref '{pr.get('base_ref')}' is not a known branch"
            )
        if pr.get("base_sha") not in commits:
            raise ValueError(
                f"pull request {key}: base_sha '{pr.get('base_sha')}' is not a known commit"
            )
        history = pr.get("head_revision_history") or []
        if not history:
            raise ValueError(
                f"pull request {key}: head_revision_history is empty; keep at least the named head sha"
            )
        for sha in history:
            if sha not in commits:
                raise ValueError(
                    f"pull request {key}: head_revision_history entry '{sha}' is not a known commit"
                )
        if pr.get("head_sha") not in commits:
            raise ValueError(
                f"pull request {key}: head_sha '{pr.get('head_sha')}' is not a known commit"
            )
        if isinstance(pr.get("issue_number"), bool) or not isinstance(pr.get("issue_number"), int) or pr["issue_number"] < 1:
            raise ValueError(
                f"pull request {key}: issue_number must be a positive integer; got '{pr.get('issue_number')}'"
            )
        if not isinstance(pr.get("documentation_version"), str) or pr["documentation_version"] == "":
            raise ValueError(
                f"pull request {key}: documentation_version must be a non-empty string"
            )
    if mode == "advance":
        for field in ("commits", "branches", "trees"):
            old = before.get(field) or {}
            new = after.get(field) or {}
            for key, value in old.items():
                if key in new and new[key] != value:
                    raise ValueError(
                        f"{field} '{key}': committed history is append-only; existing rows cannot be changed"
                    )


DATABASE_SCHEMA = [
    Maintainer,
    Repository,
    Branch,
    CommitIdentity,
    ChangedFile,
    Commit,
    IndexEntry,
    WorkingTree,
    PullRequestEvent,
    PullRequest,
    MainModel,
]

TOOL_CLASS = RepoBench
