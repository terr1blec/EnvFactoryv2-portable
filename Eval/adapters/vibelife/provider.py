"""Harbor environment provider for VibeLife's committed Compose task bundles.

Runs the original service entry points in separate Apptainer instances. Named
volumes are trial-local directories; only service listen addresses change, to
distinct loopback addresses at the original port. The controller keeps :8090,
so an exclusive lock enforces one active task per runtime on a compute node.
"""
from __future__ import annotations

import asyncio
import fcntl
import json
import os
from pathlib import Path
import shlex
import shutil
import signal
import socket
import tarfile
import tempfile
import tomllib
from urllib.parse import urlparse

import yaml
from harbor.agents.installed.qwen_code import QwenCode
from harbor.environments.base import BaseEnvironment, ExecResult
from harbor.environments.capabilities import EnvironmentCapabilities


class PreinstalledQwenCode(QwenCode):
    """Use the pinned offline CLI; inference/session handling remains upstream."""

    async def install(self, environment: BaseEnvironment) -> None:
        result = await self.exec_as_agent(environment, command="qwen --version")
        if result.return_code or "0.26.0" not in (result.stdout or ""):
            raise RuntimeError(f"Expected preinstalled QwenCode 0.26.0: {result}")


class VibeLifeApptainerEnvironment(BaseEnvironment):
    def __init__(self, *args, runtime_root: str, **kwargs):
        self.runtime = Path(runtime_root)
        self.image = self.runtime / "images/runtime.sif"
        self.instances: dict[str, str] = {}
        self.servers: dict[str, asyncio.subprocess.Process] = {}
        self.logs = []
        self.lock = None
        super().__init__(*args, **kwargs)
        self.work = self.runtime / "work" / self.session_id

    @staticmethod
    def type() -> str:
        return "vibelifebench-apptainer"

    @property
    def capabilities(self):
        return EnvironmentCapabilities(mounted=True, docker_compose=True)

    def _validate_definition(self):
        self.compose = yaml.safe_load((self.environment_dir / "docker-compose.yaml").read_text())
        self.services = self.compose["services"]
        if not {"main", "workspace-init", "world-controller"} <= self.services.keys():
            raise ValueError("Expected VibeLife task-local Compose services")
        if self.extra_docker_compose_paths:
            raise ValueError("Configure this provider through its kwargs, without Docker overlays")

    def _service_source(self, service):
        build = self.services[service]["build"]
        context = build["context"] if isinstance(build, dict) else build
        context = (self.environment_dir / context).resolve()
        dockerfile = context / (build.get("dockerfile", "Dockerfile") if isinstance(build, dict) else "Dockerfile")
        # One official task uses the environment root as its build context and
        # COPY servers/<name>/src; the other 99 use the package directory.
        source = context if (context / "src").is_dir() else dockerfile.parent
        return source, dockerfile

    def _binds(self, service):
        paths = []
        for item in self.services[service].get("volumes", []):
            source, target, *mode = item.split(":")
            if source.startswith("."):
                origin = (self.environment_dir / source).resolve()
            else:
                origin = self.work / "volumes" / source
                origin.mkdir(parents=True, exist_ok=True)
            paths.append((origin, target, mode[0] if mode else "rw"))
        state = self.work / service
        for directory, target in [("home", "/root"), ("tmp", "/tmp")]:
            folder = state / directory
            folder.mkdir(parents=True, exist_ok=True)
            paths.append((folder, target, "rw"))
        paths.append((self.work / "hosts", "/etc/hosts", "ro"))
        if service == "main":
            collector = state / "collector"
            shutil.copytree(self.environment_dir / "evidence-collector", collector)
            # Apply the same chmod as the original task Dockerfile. A small
            # number of committed bundles intentionally rely on that RUN step.
            (collector / "collect").chmod(0o755)
            paths.append((collector, "/opt/evidence-collector", "ro"))
            for directory in ["tests", "solution", "logs", "harbor/skills"]:
                folder = state / directory
                folder.mkdir(parents=True, exist_ok=True)
                paths.append((folder, "/" + directory, "rw"))
            for role in ("agent", "verifier", "artifacts"):
                (state / "logs" / role).mkdir(exist_ok=True)
            paths.extend([(self.trial_paths.agent_dir, "/logs/agent", "rw"),
                          (self.trial_paths.verifier_dir, "/logs/verifier", "rw"),
                          (self.trial_paths.artifacts_dir, "/logs/artifacts", "rw")])
            for mount in self._mounts:
                if mount.get("service", "main") == "main":
                    origin = Path(mount["source"])
                    origin.mkdir(parents=True, exist_ok=True)
                    paths.append((origin, mount["target"], "ro" if mount.get("read_only") else "rw"))
            settings = self.runtime / "profiles/qwen-settings.json"
            if settings.exists():
                paths.append((settings, "/etc/qwen-code/hpc3-settings.json", "ro"))
            # Harbor's version command sources nvm.sh; the CLI is already pinned.
            nvm = state / "home/.nvm"
            nvm.mkdir(exist_ok=True)
            (nvm / "nvm.sh").write_text("export PATH=/opt/node/bin:/opt/qwen/bin:$PATH\n")
        elif service == "world-controller":
            controller = state / "controller"
            if not controller.exists():
                shutil.copytree(self.environment_dir / "world-controller", controller)
                capture = controller / "capture"
                capture.mkdir(exist_ok=True)
                for name in ["harbor_env.py", "snapshot_capture.py"]:
                    shutil.copy2(self.environment_dir / "evidence-collector" / name, capture / name)
                (controller / "snapshot").chmod(0o755)
            paths.append((controller, "/opt/world-controller", "ro"))
        elif service == "workspace-init":
            paths.extend([(self.environment_dir / "workspace", "/seed", "ro"),
                          (self.environment_dir / "workspace-init/init.sh", "/opt/init-workspace", "ro")])
        else:
            source, _ = self._service_source(service)
            paths.append((source, "/app", "ro"))
            bins = state / "bin"
            bins.mkdir(exist_ok=True)
            project = source / "pyproject.toml"
            scripts = tomllib.loads(project.read_text())["project"]["scripts"] if project.exists() else {}
            for name, entry in scripts.items():
                module, function = entry.split(":")
                executable = bins / name
                executable.write_text(f"#!/usr/local/bin/python\nfrom {module} import {function}\n{function}()\n")
                executable.chmod(0o755)
            paths.append((bins, "/opt/service-bin", "ro"))
        # Later mounts replace earlier ones at the same path (Harbor log mounts).
        resolved = {target: (source, target, mode) for source, target, mode in paths}
        return sorted(resolved.values(), key=lambda item: item[1].count("/"))

    def _env(self, service, extra=None):
        values = {"PATH": "/opt/node/bin:/opt/qwen/bin:/opt/service-bin:/usr/local/bin:/usr/bin:/bin",
                  "NO_PROXY": "*", "no_proxy": "*", "PYTHONPATH": "/app/src"}
        values.update({k: str(v) for k, v in self.services[service].get("environment", {}).items()})
        values.update(self._merge_env(extra) or {})
        return values

    def _process_env(self, service, extra=None):
        return {**os.environ, **{f"APPTAINERENV_{key}": value for key, value in self._env(service, extra).items()}}

    def _exec_argv(self, service, command, cwd=None, user=None):
        if user not in (None, "root", 0, "0"):
            raise ValueError(f"VibeLife task expects root, got {user!r}")
        argv = ["apptainer", "exec"]
        argv += ["--pwd", cwd or ("/workspace" if service == "main" else "/")]
        return argv + [f"instance://{self.instances[service]}", "bash", "-c", "export HOME=/root; " + command]

    async def _run(self, argv, *, timeout=None, stdin=None, stdout=None, process_env=None):
        process = await asyncio.create_subprocess_exec(
            *argv, stdin=stdin, stdout=stdout if stdout is not None else asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE, start_new_session=True, env=process_env)
        try:
            out, err = await asyncio.wait_for(process.communicate(), timeout)
        except (TimeoutError, asyncio.CancelledError):
            os.killpg(process.pid, signal.SIGTERM)
            try:
                await asyncio.wait_for(process.communicate(), 10)
            except TimeoutError:
                os.killpg(process.pid, signal.SIGKILL)
                await process.communicate()
            raise
        return ExecResult(stdout=(out or b"").decode(errors="replace"),
                          stderr=(err or b"").decode(errors="replace"), return_code=process.returncode)

    async def start(self, force_build=False):
        if not os.environ.get("SLURM_JOB_ID"):
            raise RuntimeError("Start VibeLife containers inside a Slurm allocation")
        if not self.image.is_file():
            raise FileNotFoundError(self.image)
        self.runtime.mkdir(parents=True, exist_ok=True)
        self.lock = (self.runtime / f"active-{socket.gethostname()}.lock").open("w")
        try:
            fcntl.flock(self.lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            with socket.socket() as probe:
                # Match ThreadingHTTPServer's restart behavior after a prior
                # lifecycle has left closed connections in TIME_WAIT.
                probe.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
                probe.bind(("0.0.0.0", 8090))
            self.work.mkdir(parents=True, exist_ok=False)
            names = [name for name in self.services if name not in ("main", "workspace-init", "world-controller")]
            self.addresses = {name: f"127.77.0.{i + 10}" for i, name in enumerate(names)}
            self.addresses.update({"world-controller": "127.0.0.1", "main": "127.0.0.1", "workspace-init": "127.0.0.1"})
            model_hosts = {}
            settings = self.runtime / "profiles/qwen-settings.json"
            if settings.exists():
                providers = json.loads(settings.read_text()).get("modelProviders", {}).get("openai", [])
                for provider in providers:
                    hostname = urlparse(provider["baseUrl"]).hostname
                    if hostname and hostname not in self.addresses:
                        # Cluster model names can exist only in the host's hosts
                        # file, which the task-local service map replaces.
                        model_hosts[hostname] = socket.gethostbyname(hostname)
            (self.work / "hosts").write_text("127.0.0.1 localhost\n::1 localhost\n" + "".join(
                f"{ip} {name} {name.replace('-', '_')}\n" for name, ip in self.addresses.items()) + "".join(
                f"{ip} {name}\n" for name, ip in model_hosts.items()))
            for service in ["workspace-init", *names, "world-controller", "main"]:
                instance = "vl-" + str(os.getpid()) + "-" + service
                argv = ["apptainer", "instance", "start", "--containall", "--no-home", "--cleanenv",
                        "--fakeroot", "--writable-tmpfs", "--no-mount", "cwd,hostfs,bind-paths"]
                for source, target, mode in self._binds(service):
                    argv += ["--bind", f"{source}:{target}:{mode}"]
                argv += [str(self.image), instance]
                result = await self._run(argv, timeout=60)
                if result.return_code:
                    raise RuntimeError(f"{service} instance: {result.stderr}")
                self.instances[service] = instance
                if service == "workspace-init":
                    result = await self.service_exec("sh /opt/init-workspace", service=service)
                    if result.return_code:
                        raise RuntimeError(result)
                    await self.stop_service(service)
                elif service != "main":
                    if service == "world-controller":
                        command = "python /opt/world-controller/controller.py serve"
                        port = 8090
                    else:
                        _, path = self._service_source(service)
                        dockerfile = path.read_text()
                        line = next(line for line in dockerfile.splitlines() if line.startswith("ENTRYPOINT "))
                        entry = json.loads(line.removeprefix("ENTRYPOINT "))
                        command = shlex.join(entry).replace("0.0.0.0", self.addresses[service])
                        port = 8000
                    log = (self.work / f"{service}.log").open("wb")
                    self.logs.append(log)
                    self.servers[service] = await asyncio.create_subprocess_exec(
                        *self._exec_argv(service, command), stdout=log, stderr=log, start_new_session=True,
                        env=self._process_env(service))
                    for _ in range(120):
                        process = self.servers[service]
                        if process.returncode is not None:
                            raise RuntimeError(f"{service} exited: {(self.work / f'{service}.log').read_text()[-4000:]}")
                        try:
                            with socket.create_connection((self.addresses[service], port), timeout=1):
                                break
                        except OSError:
                            await asyncio.sleep(0.5)
                    else:
                        raise RuntimeError(f"{service}:{port} not ready; see {self.work}")
        except BaseException:
            await self.stop(delete=False)
            raise

    async def stop_service(self, service):
        process = self.servers.pop(service, None)
        instance = self.instances.pop(service, None)
        if instance:
            result = await self._run(["apptainer", "instance", "stop", "--force", instance], timeout=30)
            if result.return_code:
                raise RuntimeError(result.stderr)
        if process and process.returncode is None:
            try:
                await asyncio.wait_for(process.wait(), 10)
            except TimeoutError:
                os.killpg(process.pid, signal.SIGKILL)
                await process.wait()

    async def stop(self, delete=False):
        try:
            for service in list(reversed(self.instances)):
                await self.stop_service(service)
        finally:
            for log in self.logs:
                log.close()
            self.logs.clear()
            if self.lock:
                self.lock.close()
                self.lock = None

    async def exec(self, command, cwd=None, env=None, timeout_sec=None, user=None):
        return await self.service_exec(command, service="main", cwd=cwd, env=env,
                                       timeout_sec=timeout_sec, user=user)

    async def service_exec(self, command, *, service=None, cwd=None, env=None, timeout_sec=None, user=None):
        return await self._run(self._exec_argv(service or "main", command, cwd, user), timeout=timeout_sec,
                               process_env=self._process_env(service or "main", env))

    async def _upload(self, source, target, directory):
        source = Path(source)
        result = await self.exec("mkdir -p " + shlex.quote(target if directory else str(Path(target).parent)))
        if result.return_code:
            raise RuntimeError(result)
        with tempfile.TemporaryFile() as archive:
            with tarfile.open(fileobj=archive, mode="w") as tar:
                if directory:
                    for item in source.iterdir():
                        tar.add(item, arcname=item.name)
                else:
                    tar.add(source, arcname=Path(target).name)
            archive.seek(0)
            parent = target if directory else str(Path(target).parent)
            result = await self._run(self._exec_argv("main", "tar --unlink-first --no-same-owner -xf - -C " + shlex.quote(parent)),
                                     stdin=archive, process_env=self._process_env("main"))
            if result.return_code:
                raise RuntimeError(result)

    async def upload_file(self, source_path, target_path):
        await self._upload(source_path, target_path, False)

    async def upload_dir(self, source_dir, target_dir):
        await self._upload(source_dir, target_dir, True)

    async def _download(self, source, target, directory, service="main"):
        target = Path(target)
        with tempfile.TemporaryFile() as archive:
            command = "tar -cf - -C " + shlex.quote(source if directory else str(Path(source).parent))
            command += " ." if directory else " " + shlex.quote(Path(source).name)
            result = await self._run(self._exec_argv(service, command), stdout=archive,
                                     process_env=self._process_env(service))
            if result.return_code:
                raise RuntimeError(result.stderr)
            archive.seek(0)
            if directory:
                target.mkdir(parents=True, exist_ok=True)
                with tarfile.open(fileobj=archive) as tar:
                    tar.extractall(target, filter="data")
            else:
                target.parent.mkdir(parents=True, exist_ok=True)
                with tarfile.open(fileobj=archive) as tar:
                    target.write_bytes(tar.extractfile(Path(source).name).read())

    async def download_file(self, source_path, target_path):
        await self._download(source_path, target_path, False)

    async def download_dir(self, source_dir, target_dir):
        await self._download(source_dir, target_dir, True)

    async def service_download_file(self, source_path, target_path, *, service=None):
        await self._download(source_path, target_path, False, service or "main")

    async def service_download_dir(self, source_dir, target_dir, *, service=None):
        await self._download(source_dir, target_dir, True, service or "main")
