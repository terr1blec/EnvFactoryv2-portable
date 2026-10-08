"""Contracts for runtime-intercepted author-only tools; no domain state of its own."""

from typing import List

from pydantic import BaseModel, Field

from src.utils.decorator import tool


class AuthorState(BaseModel):
    """Authoring has no world of its own."""

    unused: str = Field(default="", description="Unused; authoring writes target a sibling environment.")


DATABASE_SCHEMA: List[type[BaseModel]] = [AuthorState]


class Author:
    """Pure inspection and atomic state edits, restricted by the environment policy."""

    def __init__(self, config: dict) -> None:
        self.config = AuthorState(**(config or {}))

    @tool
    def inspect_state(self, env: str, path: str = "", offset: int = 0, limit: int = 20,
                      snapshot: str = "candidate") -> dict:
        """Read exact state without tool side effects. Large values require child paths.

        Args:
            env: Readable environment name.
            path: JSON pointer, e.g. /application/applicant_snapshot; empty for root.
            offset: Collection offset (character offset for strings).
            limit: Collection page size, 1 to 50. Strings use 4000-character pages.
            snapshot: candidate or baseline.

        Returns:
            Value and pagination information, or an error.
        """
        return {"error": "Only available inside the world-authoring runtime."}

    @tool
    def apply_changes(self, edits: list) -> dict:
        """Apply an atomic batch under the current mode's declared permissions.

        Args:
            edits: 1-50 objects with env, op, path, value. op=replace changes an
                existing field at a JSON pointer. op=upsert writes a complete row
                to a declared collection and additionally requires key. Include
                every linked effect in the same batch. Counters are runtime-owned.

        Returns:
            Applied confirmation or validation error; failures change nothing.
        """
        return {"error": "Only available inside the world-authoring runtime."}


TOOL_CLASS = Author
