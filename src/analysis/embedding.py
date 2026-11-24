"""Persistent local encoder and a text-aware vector cache."""

from dataclasses import asdict, dataclass
import json
from pathlib import Path

import numpy as np


@dataclass(frozen=True)
class EmbeddingConfig:
    model: str = "Qwen/Qwen3-Embedding-0.6B"
    device: str = "auto"
    batch_size: int = 8
    revision: str | None = None


class LocalEncoder:
    def __init__(self, config: EmbeddingConfig):
        self.config = config
        self.model = None

    def _load(self):
        if self.model is None:
            import torch
            from sentence_transformers import SentenceTransformer

            device = self.config.device
            if device == "auto":
                device = "cuda" if torch.cuda.is_available() else "mps" if torch.backends.mps.is_available() else "cpu"
            print(f"Loading embedding model {self.config.model} on {device}", flush=True)
            self.model = SentenceTransformer(self.config.model, device=device, revision=self.config.revision,
                                             local_files_only=Path(self.config.model).is_dir())
        return self.model

    def encode(self, texts: list[str]) -> tuple[np.ndarray, list[int]]:
        model = self._load()
        token_counts = [len(model.tokenizer.encode(value)) for value in texts]
        too_long = [(texts[index].splitlines()[0], count) for index, count in enumerate(token_counts)
                    if count > model.max_seq_length]
        if too_long:
            raise ValueError(f"Embedding input exceeds model context ({model.max_seq_length} tokens): {too_long[:5]}. "
                             "Use a longer-context model or shorten the source description; inputs are not silently truncated.")
        vectors = model.encode(texts, batch_size=self.config.batch_size, normalize_embeddings=True,
                               convert_to_numpy=True, show_progress_bar=True)
        # Models may normalize in bf16. Re-normalize after conversion so cosine
        # similarities and the shared cache use consistent float32 unit vectors.
        vectors = np.asarray(vectors, dtype=np.float32)
        norms = np.linalg.norm(vectors, axis=1, keepdims=True)
        if not np.isfinite(vectors).all() or np.any(norms == 0):
            raise ValueError("Embedding model returned non-finite or zero vectors.")
        vectors /= norms
        return vectors, token_counts


def cached_embeddings(rows: list[dict], encoder: LocalEncoder, folder: Path) -> tuple[np.ndarray, dict]:
    """Compare actual input strings, avoiding re-encoding unchanged environments."""
    folder.mkdir(parents=True, exist_ok=True)
    meta_path, vector_path = folder / "embedding_cache.json", folder / "embeddings.npy"
    config = asdict(encoder.config)
    # Device and batch size change throughput, not the intended vector space.
    identity = {key: config[key] for key in ("model", "revision")}
    previous, old_vectors = {}, None
    if meta_path.exists() and vector_path.exists():
        saved = json.loads(meta_path.read_text(encoding="utf-8"))
        if saved["model"] == identity:
            old_vectors = np.load(vector_path, allow_pickle=False)
            if len(old_vectors) != len(saved["rows"]):
                raise ValueError("Embedding cache row count differs from its vectors; remove the cache files and rerun.")
            previous = {row["id"]: (index, row) for index, row in enumerate(saved["rows"])}
    pending = [index for index, row in enumerate(rows)
               if row["id"] not in previous or previous[row["id"]][1]["text"] != row["embedding_text"]]
    new_vectors, new_lengths = (None, [])
    if pending:
        print(f"Encoding {len(pending)} changed/new environments; reusing {len(rows) - len(pending)}", flush=True)
        new_vectors, new_lengths = encoder.encode([rows[index]["embedding_text"] for index in pending])
    changed = {index: (new_vectors[offset], new_lengths[offset]) for offset, index in enumerate(pending)}
    vectors, cache_rows = [], []
    for index, row in enumerate(rows):
        if index in changed:
            vector, length = changed[index]
        else:
            old_index, entry = previous[row["id"]]
            vector, length = old_vectors[old_index], entry["tokens"]
        vectors.append(vector)
        cache_rows.append({"id": row["id"], "text": row["embedding_text"], "tokens": length})
    vectors = np.asarray(vectors, dtype=np.float32)
    if vectors.ndim != 2 or not np.isfinite(vectors).all() or not np.allclose(np.linalg.norm(vectors, axis=1), 1, atol=1e-4):
        raise ValueError("Encoder must return finite L2-normalized vectors for every environment.")
    if pending or len(previous) != len(rows):
        with vector_path.with_suffix(".tmp").open("wb") as handle:
            np.save(handle, vectors, allow_pickle=False)
        vector_path.with_suffix(".tmp").replace(vector_path)
        temporary = meta_path.with_suffix(".tmp")
        temporary.write_text(json.dumps({"model": identity, "rows": cache_rows}, ensure_ascii=False), encoding="utf-8")
        temporary.replace(meta_path)
    return vectors, {"model": config["model"], "revision": config["revision"], "dimension": int(vectors.shape[1]),
                     "encoded": len(pending), "reused": len(rows) - len(pending),
                     "max_input_tokens": max(row["tokens"] for row in cache_rows), "truncated_inputs": 0}
