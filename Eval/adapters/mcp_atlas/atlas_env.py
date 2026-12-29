
"""Launch the existing Atlas image and harness in fresh, run-private sessions."""
import contextlib
import json
import os
import re
import signal
import shutil
import socket
import subprocess
import threading
import time
from pathlib import Path
from urllib.parse import urlsplit

import httpx
from lib.job import job, source, output
from lib.paths import P
from lib.secrets import env_file

LIVE = output() / "atlas"
RECOVER = os.environ.get("ATLAS_RECOVER_PROXY") == "1"
ROOT = LIVE / "proxy-recovery/work" if RECOVER else LIVE
ATLAS = source()
RUNTIME = P.runtime / "atlas/runtime"
SCRATCH = ATLAS.parent / "atlas-sessions"
TEMPLATE = RUNTIME / "environment-src/agent_environment/mcp_server_template.json"
MODEL_KEY = P.secrets / "vllm_api_key"
CREDENTIALS = env_file(P.secrets / "mcp_atlas.env")
IDENTIFIERS = re.compile(r"\$\{([A-Z0-9_]+)\}")
REQUIREMENTS = {
    name:set(IDENTIFIERS.findall(json.dumps(config)))
    for name,config in json.loads(TEMPLATE.read_text())["mcpServers"].items()
}
SECRETS = [str(CREDENTIALS[k]) for keys in REQUIREMENTS.values() for k in keys if CREDENTIALS.get(k)]
SECRETS += [MODEL_KEY.read_text().strip(), os.environ["EVAL_LLM_API_KEY"]]



def redact(text):
    for secret in SECRETS:
        if secret:
            text = text.replace(secret, "[redacted]")
    return text


def write_json(path, value):
    temp = path.with_suffix(path.suffix + ".tmp")
    temp.write_text(redact(json.dumps(value, ensure_ascii=False, indent=2)) + "\n")
    temp.replace(path)


def available_port():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def wait_http(process, url, seconds):
    deadline = time.monotonic() + seconds
    with httpx.Client(trust_env=False, timeout=3) as client:
        while time.monotonic() < deadline:
            if process.poll() is not None:
                raise RuntimeError(f"Process exited with {process.returncode}; see its private log")
            try:
                if client.get(url).status_code == 200:
                    return
            except httpx.TransportError:
                pass
            time.sleep(1)
    raise TimeoutError("Service did not become healthy in time")


@contextlib.contextmanager
def launch(command, env, directory, name):
    proc = subprocess.Popen(command, cwd=directory, env=env, stdin=subprocess.DEVNULL,
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, start_new_session=True)
    (directory / f"{name}.pid").write_text(f"{proc.pid}\n")

    def log():
        with (directory / f"{name}.log").open("a") as out:
            for line in proc.stdout:
                out.write(redact(line.decode("utf-8", errors="replace")))
                out.flush()

    thread = threading.Thread(target=log, daemon=True)
    thread.start()
    try:
        yield proc
    finally:
        if proc.poll() is None:
            os.killpg(proc.pid, signal.SIGTERM)
            try:
                proc.wait(timeout=12)
            except subprocess.TimeoutExpired:
                os.killpg(proc.pid, signal.SIGKILL)
                proc.wait(timeout=12)
        thread.join(timeout=3)


def proxy_route():
    route = P.runtime / "atlas/proxy-route.json"
    if not route.exists():
        return None
    url = json.loads(route.read_text())["proxy_url"]
    parsed = urlsplit(url)
    assert parsed.scheme == "http" and parsed.hostname and parsed.port and not parsed.username
    return url


def initialize_proxy_source(proxy):
    if not proxy:
        return None
    directory = SCRATCH / "proxy-environment"
    directory.mkdir(exist_ok=True, parents=True)
    source = directory / "agent_environment"
    if not source.exists():
        shutil.copytree(TEMPLATE.parent, source, ignore=shutil.ignore_patterns('mcp_server_config.json','__pycache__'))
    config = json.loads(TEMPLATE.read_text())
    for server in config["mcpServers"].values():
        server.setdefault("env", {}).update({
            "LD_PRELOAD":"/opt/atlas-network/proxychains/lib/libproxychains4.so",
            "PROXYCHAINS_CONF_FILE":"/opt/atlas-proxychains.conf",
            "PROXYCHAINS_QUIET_MODE":"1",
        })
    write_json(source / TEMPLATE.name, config)
    route = urlsplit(proxy)
    (directory / "proxychains.conf").write_text(
        "strict_chain\nproxy_dns\nremote_dns_subnet 224\n"
        "tcp_read_time_out 10000\ntcp_connect_time_out 6000\n"
        "localnet 127.0.0.0/255.0.0.0\nlocalnet 10.0.0.0/255.0.0.0\n"
        f"[ProxyList]\nhttp {route.hostname} {route.port}\n"
    )
    return directory


@contextlib.contextmanager
def mcp(directory, server_routes):
    """server_routes maps each enabled server to direct or proxy."""
    if not os.environ.get("SLURM_JOB_ID"):
        raise RuntimeError("Atlas requires a Slurm allocation")
    directory.mkdir(parents=True, exist_ok=True)
    server_routes = dict(server_routes)
    # Keep the benchmark's server-prefixed tool names when the menu uses one server.
    if len(server_routes) == 1:
        reference = "filesystem" if "calculator" in server_routes else "calculator"
        server_routes[reference] = "direct"
    enabled = set(server_routes)
    assert enabled and enabled <= REQUIREMENTS.keys()
    env = {k:v for k,v in os.environ.items()
           if not k.startswith(("APPTAINERENV_", "SINGULARITYENV_")) and "proxy" not in k.lower()}
    env.update(APPTAINER_CACHEDIR=str(SCRATCH / "apptainer-cache"),
               APPTAINERENV_ENABLED_SERVERS=",".join(sorted(enabled)),
               APPTAINERENV_UV_OFFLINE="1", APPTAINERENV_npm_config_offline="true")
    for server in enabled:
        for key in REQUIREMENTS[server]:
            if CREDENTIALS.get(key):
                env[f"APPTAINERENV_{key}"] = CREDENTIALS[key]
    port = available_port()
    url = f"http://127.0.0.1:{port}"
    import tempfile
    SCRATCH.mkdir(exist_ok=True, parents=True)
    source = Path(tempfile.mkdtemp(dir=SCRATCH))
    shutil.copytree(TEMPLATE.parent, source, dirs_exist_ok=True, ignore=shutil.ignore_patterns('mcp_server_config.json','__pycache__'))
    mounts = []
    if "proxy" in server_routes.values():
        proxy = SCRATCH / "proxy-environment"
        # One immutable template per active server set; direct-working services keep their direct route.
        config = json.loads(TEMPLATE.read_text())
        patched = json.loads((proxy / "agent_environment" / TEMPLATE.name).read_text())
        for server, route in server_routes.items():
            if route == "proxy":
                config["mcpServers"][server] = patched["mcpServers"][server]
        write_json(source / TEMPLATE.name, config)
        mounts += ["--bind", f"{RUNTIME/'network'}:/opt/atlas-network:ro",
                   "--bind", f"{proxy/'proxychains.conf'}:/opt/atlas-proxychains.conf:ro"]
    command = [
        str(RUNTIME / "apptainer/bin/apptainer"), "--config", str(RUNTIME / "apptainer.conf"),
        "exec", "--compat", "--no-home", "--fakeroot", "--pwd", "/agent-environment",
        "--bind", f"{RUNTIME/'github-services'}:/opt/atlas-github:ro",
        "--bind", f"{source}:/agent-environment/src/agent_environment",
        *mounts, str(RUNTIME / "images/mcp-atlas-1.2.7-arm64.sif"), "/agent-environment/entrypoint.sh",
        "/agent-environment/.venv/bin/python", "-m", "uvicorn", "agent_environment.main:app",
        "--host", "127.0.0.1", "--port", str(port),
    ]
    try:
        with launch(command, env, directory, "mcp") as proc:
            wait_http(proc, url + "/", 600)
            yield url
    finally:
        shutil.rmtree(source)


def prepare_harness():
    """Compile the overlay using the existing offline npm installation."""
    cache = P.runtime / "atlas/harness"
    work = ATLAS / "services/agent-harness"
    modules = work / "node_modules"
    if not modules.exists():
        modules.symlink_to(cache / "node_modules")
    compiler = modules / "typescript/bin/tsc"
    if compiler.is_file():
        subprocess.run([RUNTIME / "node/bin/node", compiler, "-p", work], cwd=work, check=True)
    else:
        # Production-only installs may lack tsc. Accept their build only for identical sources.
        for path in [work / "package-lock.json", *sorted((work / "src").rglob("*.ts"))]:
            if path.read_bytes() != (cache / path.relative_to(work)).read_bytes():
                raise ValueError("Atlas cached build differs from the patched sources")
        shutil.copytree(cache / "dist", work / "dist", dirs_exist_ok=True)
    if not (work / "dist/index.js").is_file():
        raise ValueError("Missing Atlas harness build")


@contextlib.contextmanager
def harness(directory, model_port, sandbox_url):
    env = {**os.environ, "LLM_API_KEY":MODEL_KEY.read_text().strip(),
           "LLM_BASE_URL":f"http://127.0.0.1:{model_port}",
           "MCP_SANDBOX_URL":sandbox_url,"HOST":"127.0.0.1"}
    for key in ("HARNESS_AUTH_TOKEN", "OPENROUTER_API_KEY"):
        env.pop(key, None)
    port = available_port()
    env["PORT"] = str(port)
    url = f"http://127.0.0.1:{port}"
    command = [str(RUNTIME / "node/bin/node"), str(ATLAS / "services/agent-harness/dist/index.js")]
    with launch(command, env, directory, "harness") as proc:
        wait_http(proc, url + "/health", 60)
        yield url
