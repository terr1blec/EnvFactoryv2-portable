"""Independent RL evaluation. Public async entry: await evaluate(export_path)."""


async def evaluate(input_path=None, **kwargs):
    from .run import evaluate as run_evaluation
    return await run_evaluation(input_path, **kwargs)
