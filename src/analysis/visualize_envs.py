"""Build and refresh a portable environment atlas using local embeddings."""

import argparse
from collections import Counter
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import threading
import time
from urllib.parse import urlsplit

import numpy as np
from sklearn.decomposition import PCA
from sklearn.metrics import pairwise_distances

from .embedding import EmbeddingConfig, LocalEncoder, cached_embeddings
from .envs import REFERENCE, collect_environments


ROOT = Path(__file__).resolve().parents[2]
TEMPLATE = Path(__file__).with_name("templates") / "environment_atlas.html"


def project_environments(rows: list[dict], vectors: np.ndarray) -> tuple[list[dict], dict]:
    if len(rows) < 2 or vectors.shape[1] < 2:
        raise ValueError("PCA requires at least two environments and two embedding dimensions.")
    pca = PCA(n_components=2, svd_solver="full")
    coordinates = pca.fit_transform(vectors)
    similarities = np.clip(vectors @ vectors.T, -1, 1)
    np.fill_diagonal(similarities, -np.inf)
    distances = pairwise_distances(coordinates)
    np.fill_diagonal(distances, np.inf)
    k = min(10, len(rows) - 1)
    high = np.argsort(-similarities, axis=1, kind="stable")[:, :k]
    low = np.argsort(distances, axis=1, kind="stable")[:, :k]
    retention = float(np.mean([len(set(a) & set(b)) / k for a, b in zip(high, low)]))
    result = []
    for index, row in enumerate(rows):
        neighbors = [{"id": rows[other]["id"], "similarity": float(similarities[index, other])}
                     for other in np.argsort(-similarities[index], kind="stable") if other != index]
        result.append({**row, "pca": coordinates[index].tolist(), "neighbors": neighbors})
    variance = np.nan_to_num(pca.explained_variance_ratio_, nan=0).tolist()
    return result, {"explained_variance": variance, "neighbor_retention": retention, "neighbor_k": k,
                    "fit_count": len(rows), "input": "Name + existing summary + public tool names and descriptions",
                    "normalization": "L2", "projection": "Joint PCA; full refit after data changes"}


def write_json(path: Path, value: dict) -> None:
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(value, ensure_ascii=False, allow_nan=False), encoding="utf-8")
    temporary.replace(path)


def render_html(data: dict | None) -> str:
    # Tool documentation can contain HTML examples, including closing script tags.
    payload = json.dumps(data, ensure_ascii=False, allow_nan=False).replace("<", "\\u003c")
    return TEMPLATE.read_text(encoding="utf-8").replace("__ATLAS_DATA__", payload)


class AtlasBuilder:
    def __init__(self, root: Path, registry: Path, ecosystems: Path, reference: Path | None,
                 output: Path, encoder: LocalEncoder):
        self.root, self.registry, self.ecosystems = root, registry, ecosystems
        self.reference, self.output, self.encoder = reference, output, encoder
        self.previous = None
        self.output.mkdir(parents=True, exist_ok=True)

    def refresh(self) -> dict | None:
        rows, reference = collect_environments(self.root, self.registry, self.ecosystems, self.reference)
        if len(rows) < 2:
            raise ValueError("At least two environments are required to build the atlas.")
        current = {"environments": rows, "reference": reference}
        if current == self.previous:
            return None
        vectors, embedding = cached_embeddings(rows, self.encoder, self.output)
        projected, projection = project_environments(rows, vectors)
        data = {"updated_at": datetime.now(timezone.utc).isoformat(timespec="microseconds"),
                "environments": projected, "source_counts": dict(Counter(row["source"] for row in rows)),
                "embedding": embedding, "projection": projection, "reference": reference}
        write_json(self.output / "atlas.json", data)
        html_path = self.output / "environment-atlas.html"
        temporary = html_path.with_suffix(".tmp")
        temporary.write_text(render_html(data), encoding="utf-8")
        temporary.replace(html_path)
        self.previous = current
        print(f"Updated {len(rows)} environments, {embedding['dimension']} dimensions; "
              f"encoded {embedding['encoded']}, reused {embedding['reused']}; {html_path}", flush=True)
        return data


class AtlasServer(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, address):
        self.data = None
        self.status = {"phase": "building", "updated_at": None, "error": None}
        self.state_lock = threading.Lock()
        super().__init__(address, AtlasHandler)

    def publish(self, *, phase: str, data: dict | None = None, error: str | None = None):
        with self.state_lock:
            if data is not None:
                self.data = data
            self.status = {"phase": phase, "updated_at": self.data["updated_at"] if self.data else None, "error": error}


class AtlasHandler(BaseHTTPRequestHandler):
    def do_GET(self):
        path = urlsplit(self.path).path
        with self.server.state_lock:
            data, status = self.server.data, self.server.status.copy()
        if path == "/":
            body, content_type = render_html(data), "text/html; charset=utf-8"
        elif path == "/api/status":
            body, content_type = json.dumps(status, ensure_ascii=False), "application/json; charset=utf-8"
        elif path == "/api/data":
            body, content_type = json.dumps(data, ensure_ascii=False, allow_nan=False), "application/json; charset=utf-8"
        else:
            self.send_error(404)
            return
        encoded = body.encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(encoded)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(encoded)

    def log_message(self, *args):
        pass


def watch(builder: AtlasBuilder, *, interval: float, host: str, port: int) -> None:
    server = AtlasServer((host, port))
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    print(f"Environment Atlas: http://{host}:{server.server_address[1]}/ (Ctrl+C to stop)", flush=True)
    try:
        while True:
            try:
                server.publish(phase="building")
                data = builder.refresh()
                server.publish(phase="ready", data=data)
            except Exception as error:
                server.publish(phase="error", error=str(error))
                print(f"Refresh failed; keeping the last complete atlas: {error}", flush=True)
            time.sleep(interval)
    except KeyboardInterrupt:
        print("Stopped watching; the last HTML export remains available.", flush=True)
    finally:
        server.shutdown()
        server.server_close()


def main(argv=None) -> None:
    from dotenv import load_dotenv

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--env-file", type=Path, default=ROOT / ".env")
    parser.add_argument("--registry", type=Path, default=ROOT / "configs/environment_config.json")
    parser.add_argument("--ecosystems", type=Path, default=ROOT / "configs/ecosystem_config.json")
    parser.add_argument("--benchmark-catalog", type=Path, default=REFERENCE)
    parser.add_argument("--toolagent-only", action="store_true", help="Exclude the bundled benchmark reference")
    parser.add_argument("--output", type=Path, default=ROOT / "data/analysis/environment_atlas")
    parser.add_argument("--model", help="Local model directory or Hugging Face model ID; overrides EMBEDDING_MODEL")
    parser.add_argument("--device", help="auto, cpu, mps or cuda; overrides EMBEDDING_DEVICE")
    parser.add_argument("--batch-size", type=int, help="Overrides EMBEDDING_BATCH_SIZE")
    parser.add_argument("--watch", action="store_true", help="Serve the atlas and refresh changed inputs")
    parser.add_argument("--interval", type=float, default=10)
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=0, help="0 chooses an available port")
    args = parser.parse_args(argv)
    load_dotenv(args.env_file)
    model = args.model or os.getenv("EMBEDDING_MODEL", "Qwen/Qwen3-Embedding-0.6B")
    if not Path(model).is_absolute() and (ROOT / model).is_dir():
        model = str((ROOT / model).resolve())
    config = EmbeddingConfig(model=model, device=args.device or os.getenv("EMBEDDING_DEVICE", "auto"),
                             batch_size=args.batch_size if args.batch_size is not None else int(os.getenv("EMBEDDING_BATCH_SIZE", "8")),
                             revision=os.getenv("EMBEDDING_REVISION") or None)
    if config.batch_size < 1 or args.interval <= 0:
        parser.error("--batch-size and --interval must be positive")
    builder = AtlasBuilder(ROOT, args.registry, args.ecosystems, None if args.toolagent_only else args.benchmark_catalog,
                           args.output, LocalEncoder(config))
    if args.watch:
        watch(builder, interval=args.interval, host=args.host, port=args.port)
    else:
        builder.refresh()


if __name__ == "__main__":
    main()
