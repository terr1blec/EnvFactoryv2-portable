import argparse
import json
from pathlib import Path
import sys
import time
import urllib.error
import urllib.request

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from lib.config import model, sampling
from lib.secrets import vllm_key


def verify(m, port, context, timeout, probe, allow_sglang_root=False):
    url = f"http://127.0.0.1:{port}/v1"
    headers = {"Authorization": "Bearer " + vllm_key(), "Content-Type": "application/json"}
    client = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    deadline = time.monotonic() + timeout
    while True:
        try:
            with client.open(urllib.request.Request(url + "/models", headers=headers), timeout=5) as response:
                entry, = json.load(response)["data"]
            break
        except (urllib.error.URLError, ConnectionError, TimeoutError) as exc:
            if isinstance(exc, urllib.error.HTTPError) and exc.code < 500:
                raise
            if time.monotonic() >= deadline:
                raise TimeoutError("Service did not become ready") from None
            time.sleep(2)
    root = entry.get("root")
    checkpoint_matches = root == m["checkpoint"] or (allow_sglang_root and root in (None, m["model"]))
    if not checkpoint_matches and root:
        served, expected = Path(root), Path(m["checkpoint"])
        checkpoint_matches = served.exists() and expected.exists() and served.resolve() == expected.resolve()
    if entry["id"] != m["model"] or entry.get("max_model_len") != context or not checkpoint_matches:
        raise ValueError("Wrong served model, checkpoint or context")
    if probe:
        payload = dict(model=m["model"], messages=[dict(role="user", content="What is two plus two?")],
                       max_tokens=1024, **sampling())
        request = urllib.request.Request(url + "/chat/completions", json.dumps(payload).encode(), headers)
        with client.open(request, timeout=180) as response:
            reply = json.load(response)
        if reply["model"] != m["model"] or not (reply["choices"][0]["message"].get("content") or "").strip():
            raise ValueError("Chat probe produced no final response")
    print(json.dumps(dict(model=m["model"], checkpoint=m["checkpoint"], port=port, context=context, probe=probe)))


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--model-config", type=Path, required=True)
    p.add_argument("--port", type=int)
    p.add_argument("--context", type=int, required=True)
    p.add_argument("--timeout", type=int, default=1500)
    p.add_argument("--probe", action="store_true")
    p.add_argument("--gpu", action="store_true")
    p.add_argument("--allow-sglang-root", action="store_true")
    a = p.parse_args()
    m = model(a.model_config, gpu=a.gpu or a.allow_sglang_root)
    verify(m, a.port or m["port"], a.context, a.timeout, a.probe, a.allow_sglang_root)
