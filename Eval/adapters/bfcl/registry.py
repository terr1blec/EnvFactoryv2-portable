"""Install the native FC handler before BFCL imports its generation or evaluation CLI."""
import os

from lib.job import job
from lib.secrets import vllm_key


def dp_rank(j, index, override=None):
    if j.get("engine") == "sglang":
        return None
    replicas = j.get("dp") or len(j["chips"]) // j.get("tp", 1)
    if override is None:
        return index % replicas
    rank = int(override)
    if not 0 <= rank < replicas:
        raise ValueError(f"BFCL_DP_RANK must be in [0, {replicas})")
    return rank


def register(mapping, config_type, handler, model, underscore_to_dot=True):
    alias = model + "-HPC4-FC"
    mapping[alias] = config_type(model_name=model, display_name=model, org="Qwen",
                                 url="https://huggingface.co/Qwen", license="Apache-2.0",
                                 model_handler=handler, is_fc_model=True, underscore_to_dot=underscore_to_dot)
    return alias


def install():
    from bfcl_eval.constants.model_config import MODEL_CONFIG_MAPPING, ModelConfig
    from bfcl_eval.constants.supported_models import SUPPORTED_MODELS
    from adapters.bfcl.qwen35_hpc4_handler import Qwen35HPC4Handler
    j = job()
    os.environ.update(OPENAI_BASE_URL=f"http://127.0.0.1:{j['port']}/v1", OPENAI_API_KEY=vllm_key())
    alias = register(MODEL_CONFIG_MAPPING, ModelConfig, Qwen35HPC4Handler, j["model"]["model"],
                     underscore_to_dot=j["benchmark"].get("underscore_to_dot", True))
    if alias not in SUPPORTED_MODELS:
        SUPPORTED_MODELS.append(alias)
    return alias


if __name__ == "__main__":
    install()
    from bfcl_eval.__main__ import cli
    cli()
