"""Public QueryGen entry points."""

__all__ = [
    "QueryGen",
    "QueryGenConfig",
    "QueryGenContext",
]


def __getattr__(name: str):
    if name in __all__:
        from .run import QueryGen, QueryGenConfig, QueryGenContext

        return {
            "QueryGen": QueryGen,
            "QueryGenConfig": QueryGenConfig,
            "QueryGenContext": QueryGenContext,
        }[name]
    raise AttributeError(name)
