"""Run one upstream task with the reviewed import hooks and credential-free HTTP timings."""
import json
import sys
import time
from pathlib import Path

import httpx

from adapters.automationbench.hooks import install
from lib.config import AB15
from lib.job import job, source


def _patch_none_args(body):
    """Match the diagnostic protocol only for literal top-level tool arguments."""
    fixed = 0
    for choice in body.get("choices") or []:
        message = choice.get("message") or {}
        for call in message.get("tool_calls") or []:
            function = call.get("function")
            if not isinstance(function, dict):
                continue
            raw = function.get("arguments")
            if not isinstance(raw, str) or "None" not in raw:
                continue
            try:
                args = json.loads(raw)
            except ValueError:
                continue
            if not isinstance(args, dict):
                continue
            keys = [key for key, value in args.items() if value == "None"]
            if keys:
                args.update(dict.fromkeys(keys))
                function["arguments"] = json.dumps(args, ensure_ascii=False)
                fixed += len(keys)
    return fixed


def _nonefix_response(response, request):
    try:
        body = response.json()
    except (ValueError, httpx.ResponseNotRead):
        return response, 0
    fixed = _patch_none_args(body) if isinstance(body, dict) else 0
    if not fixed:
        return response, 0
    # HTTPX has decoded the original bytes. Rebuild the response with matching headers.
    content = json.dumps(body, ensure_ascii=False).encode("utf-8")
    headers = httpx.Headers(response.headers)
    headers.pop("content-encoding", None)
    headers.pop("transfer-encoding", None)
    headers["content-length"] = str(len(content))
    return httpx.Response(response.status_code, headers=headers, content=content, request=request,
                          extensions=response.extensions, history=response.history), fixed


def main():
    log = Path(sys.argv.pop(1))
    send = httpx.AsyncClient.send
    benchmark = job()["benchmark"]
    nonefix = benchmark.get("nonefix", False)

    async def measured(client, request, *args, **kwargs):
        start = time.monotonic()
        response = await send(client, request, *args, **kwargs)
        row = {"method": request.method, "path": request.url.path,
               "status": response.status_code, "elapsed_s": time.monotonic() - start}
        if nonefix and response.status_code == 200 and request.url.path.endswith("/chat/completions"):
            response, row["none_fixed"] = _nonefix_response(response, request)
        with log.open("a") as stream:
            stream.write(json.dumps(row) + "\n")
        return response

    httpx.AsyncClient.send = measured
    if benchmark.get("name") == AB15:
        install(source(), v15=True)
    else:
        install(source())
    from automationbench.scripts.eval import main as native
    return native()


if __name__ == "__main__":
    raise SystemExit(main())
