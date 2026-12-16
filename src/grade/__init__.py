"""Task-quality filtering, independent of task generation and solver evaluation."""

TASK_GRADE_VERSION = 5


async def grade_paths(paths, **kwargs):
    """Judge committed task phases from one or more bundle folders."""
    from .report import grade_paths as run_grading

    return await run_grading(paths, **kwargs)
