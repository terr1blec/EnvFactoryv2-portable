"""Authoring writes: insert or replace one row in a bound environment table.

Only Seed and Advance see this environment. The Solve agent never does.
The runtime applies each upsert to the named sibling environment; this class
only declares the tool contract.
"""

from typing import Any, Dict, List

from pydantic import BaseModel, Field

from src.utils.decorator import tool


class AuthorState(BaseModel):
    """Authoring has no world of its own."""

    unused: str = Field(default="", description="Unused; authoring writes target a sibling environment.")


DATABASE_SCHEMA: List[type[BaseModel]] = [AuthorState]


class Author:
    """Schema-validated row upserts for world-authoring stages."""

    def __init__(self, config: dict) -> None:
        self.config = AuthorState(**(config or {}))

    @tool
    def upsert_row(self, env: str, table: str, id: str, record: Dict[str, Any]) -> dict:
        """Insert or replace one row in an existing table of a bound environment.

        Use this for facts the environment's user tools cannot write: a counterparty
        message, a newly opened lot or session, inbound mail, or history that already
        exists before the user's work. Do not use it to complete the current phase
        objective. Prefer a user tool when that tool can write the fact.

        The table must already exist. The record must match that table's schema.
        Give `id` as the table key (the row's `id`, `mid`, or `lot_id`).

        Args:
            env: Environment name, spelled exactly as bound.
            table: Top-level table name, e.g. listings, messages, students, auction_lots.
            id: Row key in that table. Must match the record's id / mid / lot_id when present.
            record: One complete row as a JSON object.

        Returns:
            A confirmation with env, table, id, and created or updated; or an error.
        """
        return {
            "env": env,
            "table": table,
            "id": id,
            "record": record,
            "status": "queued",
        }


TOOL_CLASS = Author
