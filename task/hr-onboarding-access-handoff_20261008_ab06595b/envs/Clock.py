"""World clock: the moment the environments stamp their records with."""

from datetime import datetime
from typing import List, Optional

from pydantic import BaseModel, Field

from src.utils.decorator import tool


def _parse(text) -> Optional[datetime]:
    """Read an ISO 8601 timestamp, or None when it cannot be read."""
    try:
        return datetime.fromisoformat(str(text).strip().replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None


class ClockState(BaseModel):
    """The current moment shared by every environment in the session."""

    current_time: str = Field(default="", description="The current time as an ISO 8601 timestamp; empty until first set.")


DATABASE_SCHEMA: List[type[BaseModel]] = [ClockState]


class Clock:
    """Move the shared world clock; every environment's clock follows it."""

    def __init__(self, config: dict) -> None:
        self.config = ClockState(**(config or {}))

    @tool
    def set_time(self, time: str) -> dict:
        """Set the current moment; records created afterwards are stamped with it.

        Set the clock BEFORE writing records that belong to a moment, and move it forward
        step by step: earliest history first, the present last. Time never goes backwards.

        Args:
            time: The new current moment, as an ISO 8601 timestamp, e.g. 2026-08-19T10:30:00-04:00.

        Returns:
            A dict with the new `time`, or an `error` when the clock cannot move there.
        """
        moment = _parse(time)
        if moment is None:
            return {"error": f"Cannot read '{time}' as a time. Use an ISO 8601 timestamp, e.g. 2026-08-19T10:30:00."}
        current = _parse(self.config.current_time)
        if current is not None and moment < current:
            return {"error": f"{moment.isoformat()} is earlier than the current time {self.config.current_time}; time never goes backwards."}
        self.config.current_time = moment.isoformat()
        return {"time": self.config.current_time}


TOOL_CLASS = Clock
