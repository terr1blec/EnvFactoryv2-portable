"""Exercise the same credentials, routes and Apptainer MCP client as the native evaluation."""
import json
import os
from pathlib import Path
import socket
import subprocess
import tempfile

import httpx
from adapters.mcp_atlas.atlas_env import SCRATCH, initialize_proxy_source, mcp
from lib.paths import P
from adapters.mcp_atlas.proxy_recovery import HARD_ERRORS

def preflight(selection, https_only=False):
    route = json.loads((P.runtime / "atlas/proxy-route.json").read_text())
    assert route["allowed_peer"] == socket.gethostbyname(socket.gethostname())
    initialize_proxy_source(route["proxy_url"])
    for row in selection.values():
        assert set(row["services"])==set(row["routes"])
        for name in set(row["services"]) & {"open-library","fetch","notion","google-maps","osm-mcp-server"}:
            assert row["routes"][name]=="proxy"
        if "github" in row["services"]: assert row["routes"]["github"]=="direct"
    site="https://openlibrary.org/search.json?q=pride&limit=1"
    result=subprocess.check_output(["curl","--noproxy","","--proxy",route["proxy_url"],"--connect-timeout","6",
        "--max-time","30","-fsS","-o","/dev/null","-w","%{http_code} %{ssl_verify_result}",site],text=True)
    assert result == "200 0",result
    print("openlibrary.org",result,"peer",route["allowed_peer"],flush=True)
    if https_only:
        return
    judge=os.environ["EVAL_LLM_MODEL"]
    endpoint=os.environ["EVAL_LLM_BASE_URL"].rstrip("/")
    endpoint = endpoint.removesuffix("/v1")
    if not https_only:
        with httpx.Client(trust_env=False,timeout=150) as client:
            response=client.post(endpoint+"/v1/chat/completions", headers={"Authorization":"Bearer "+os.environ["EVAL_LLM_API_KEY"]},
                json=dict(model=judge,messages=[{"role":"user","content":"Reply with just OK."}],temperature=0.0,
                          max_tokens=8,chat_template_kwargs={"enable_thinking":False},thinking={"type":"disabled"}))
            response.raise_for_status()
            reply=response.json()
            message=reply["choices"][0]["message"]
            rt=(reply.get("usage",{}).get("completion_tokens_details") or {}).get("reasoning_tokens")
            assert message["content"].strip() and not (message.get("reasoning_content") or message.get("reasoning")) and rt in (None,0)
            print(judge,"POST",response.status_code,"T=0 thinking=false","reasoning_tokens",rt,flush=True)
    smoke=Path(tempfile.mkdtemp(prefix="container-",dir=SCRATCH))
    with mcp(smoke, {"open-library":"proxy","fetch":"proxy"}) as url, httpx.Client(trust_env=False,timeout=100) as client:
        tools=client.post(url+"/list-tools")
        tools.raise_for_status()
        names={tool["name"] for tool in tools.json()}
        calls=[("open-library_get_book_by_title",{"title":"Pride and Prejudice"},"austen"),
               ("fetch_fetch",{"url":"https://openlibrary.org/works/OL66554W.json","max_length":4500},"pride")]
        for name,args,expected in calls:
            assert name in names,(name,sorted(names))
            res=client.post(url+"/call-tool",json={"tool_name":name,"tool_args":args,"use_cache":False})
            res.raise_for_status()
            payload=res.json()
            items=payload if isinstance(payload,list) else [payload]
            assert items and all(isinstance(item,dict) and not item.get("isError") for item in items), name
            assert expected in json.dumps(items).lower(), name
            print("Apptainer",name,"HTTP",res.status_code,"business content matched",expected,flush=True)
    log=(smoke/"mcp.log").read_bytes()
    assert not any(rx.search(log) for rx in HARD_ERRORS.values()), smoke
    print("container smoke clean",smoke,flush=True)
