"""Patch only the active verifiers 0.2.1 venv and publish byte-for-byte receipts."""
import argparse
from importlib import metadata
import inspect
from pathlib import Path
import sys
import sysconfig

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from lib.paths import P

CLIENT = "verifiers/clients/openai_chat_completions_client.py"
ENV = "verifiers/envs/multiturn_env.py"


async def _bench_eval_budget(client, body, state, headers, response_type, overlong):
    """Count the final native chat request, not a flattened prompt or byte estimate."""
    import asyncio
    import os
    from pathlib import Path

    limit = body.pop("_sglang_context_limit", None)
    if limit is None:
        return
    if state is None or body.pop("_context_tokenizer_api", None) not in ("vllm", "sglang"):
        raise ValueError("Missing context-budget state or tokenizer API")
    requested = body.pop("max_tokens", body.get("max_completion_tokens"))
    body.pop("max_completion_tokens", None)
    if type(requested) is not int or requested <= 0 or type(limit) is not int or limit <= 0:
        raise ValueError("Invalid generation budget")
    payload = {k: body[k] for k in ("model", "messages", "tools", "tool_choice", "chat_template_kwargs") if k in body}
    # The task supervisor must also recognize a count that straddles its deadline.
    marker = os.getenv("BENCH_TOKENIZATION_MARKER")
    try:
        if marker:
            Path(marker).touch()
        url = str(client.base_url.copy_with(path="/tokenize"))
        tokenizer = client.with_options(timeout=60.0, max_retries=0)
        response = await asyncio.wait_for(
            tokenizer.post(url, body=payload, cast_to=response_type, options={"headers": headers or {}}),
            timeout=60.0)
        response.raise_for_status()
        data = response.json()
        count = data.get("count")
        if count is None and isinstance(data.get("tokens"), list):
            count = len(data["tokens"])
        if type(count) is not int or count <= 0:
            raise ValueError("Invalid /tokenize response")
        if marker:
            Path(marker).unlink()
    except Exception:
        state["context_tokenization_error"] = True
        raise
    applied = min(requested, max(0, limit - count))
    state["context_budget"] = dict(context_limit=limit, prompt_tokens=count, requested_max_tokens=requested,
                                   applied_max_tokens=applied, exhausted=applied == 0)
    if not applied:
        raise overlong("context_budget_exhausted")
    body["max_tokens"] = applied


CALL = """        if "_sglang_context_limit" in body:
            import httpx
            from verifiers.errors import OverlongPromptError
            await _bench_eval_budget(self.client, body, kwargs.get("state"), extra_headers,
                                     httpx.Response, OverlongPromptError)
"""
STOP = """    @vf.stop(priority=99)
    async def context_budget_exhausted(self, state: State) -> bool:
        budget = state.get("context_budget") or {}
        return bool(state.get("prompt_too_long") and state.get("is_truncated")
                    and budget.get("exhausted") is True and budget.get("applied_max_tokens") == 0
                    and budget["prompt_tokens"] >= budget["context_limit"])

"""
# On the overlong turn, tools executed but no new model response was appended.
# Keep those observations in render_completion so it is not an aborted tool call.
TAIL = """                        if (state.get("context_budget") or {}).get("exhausted") and state["trajectory"]:
                            last = state["trajectory"][-1]
                            offset = len(last["prompt"]) + len(last["completion"])
                            state["final_env_response"] = prompt_messages[offset:]
"""


def insert(text, anchor, addition):
    if text.count(anchor) != 1:
        raise ValueError(f"Unexpected verifiers source at {anchor.strip()}")
    return text.replace(anchor, addition + anchor)


def patch(relative, text):
    if relative == CLIENT:
        helper = inspect.getsource(_bench_eval_budget)
        if helper in text and CALL in text:
            return text
        if "_bench_eval_budget" in text:
            raise ValueError("Unexpected existing client patch; reinstall verifiers")
        return insert(text, "        return await post_chat_completion_with_routed_experts_sidecar(", CALL) + "\n\n" + helper
    if STOP in text and TAIL in text:
        return text
    if "context_budget_exhausted" in text:
        raise ValueError("Unexpected existing environment patch; reinstall verifiers")
    text = insert(text, "    @vf.stop\n    async def prompt_too_long(", STOP)
    anchor = '                        state["is_truncated"] = True\n'
    return insert(text, anchor, TAIL)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--output", type=Path, default=P.runtime / "automationbench/context-patch/modified")
    a = p.parse_args()
    if sys.prefix == sys.base_prefix or metadata.version("verifiers") != "0.2.1":
        p.error("Use the isolated verifiers==0.2.1 venv")
    installed = Path(sysconfig.get_path("purelib"))
    staged = {}
    for relative in (CLIENT, ENV):
        path = installed / relative
        text = patch(relative, path.read_text())
        compile(text, str(path), "exec")
        staged[relative] = text.encode()
    for relative, content in staged.items():
        path = installed / relative
        receipt = a.output / relative
        receipt.parent.mkdir(parents=True, exist_ok=True)
        if receipt.exists() and receipt.read_bytes() != content:
            raise ValueError(f"Conflicting context patch: {receipt}")
        path.write_bytes(content)
        receipt.write_bytes(path.read_bytes())


if __name__ == "__main__":
    main()
