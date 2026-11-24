"""Run the configured generation pipeline through benchmark's local internal gateway."""
import asyncio
import json
import os
import sys
from pathlib import Path

root = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(root))
sys.path.insert(0, os.environ.get("BENCHMARK_ROOT", str(root.parent / "benchmark")))

from scripts.gen.run_gen import main, parser


def run():
    args = parser().parse_args()
    from benchmark.runtime import internal_gateway

    model_id = os.environ.get("INTERNAL_MODEL_ID", "internal/gpt-6.1-sol")
    # Read the same catalogue directly to avoid importing benchmark's web UI
    # and its Harbor dependencies into the generation environment.
    catalogue = Path(internal_gateway.__file__).resolve().parents[1] / "inventory/internal-models.json"
    model = next((item for item in json.loads(catalogue.read_text())["models"]
                  if item["id"].lower() == model_id.lower()), None)
    if model is None:
        cache = internal_gateway.RUNTIME / "cli" / "models_cache.json"
        name = model_id.removeprefix("internal/").lower()
        cached = next((item for item in json.loads(cache.read_text())["models"]
                       if name in {item["slug"].lower(), item.get("config_name", "").lower()}), None)
        if cached is None:
            raise ValueError(f"Internal model is absent from the host catalogue and cache: {model_id}")
        model = {
            "id": model_id,
            "name": cached.get("config_name") or cached["slug"],
            "aliases": [cached["slug"]],
            "thinking_efforts": [level["effort"] for level in cached["supported_reasoning_levels"]],
            "default_thinking_effort": "high",
            "context_window": cached["context_window"],
        }
    internal_gateway.model_metadata = lambda name: model
    gateway = internal_gateway.InternalGateway(model_id)
    try:
        url = gateway.start("127.0.0.1")
        os.environ.update(INTERNAL_MODEL=f"openai/{model['name']}", INTERNAL_API_KEY=gateway.client_token,
                          INTERNAL_BASE_URL=url)
        print(f"Internal model: {model['id']}", flush=True)
        asyncio.run(main(args))
    finally:
        gateway.close()
        print("Internal gateway diagnostics:", json.dumps(gateway.summary), flush=True)


if __name__ == "__main__":
    run()
