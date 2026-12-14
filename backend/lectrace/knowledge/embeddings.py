"""Text embedders. bge-small runs locally through ONNX; no lecture text leaves the machine."""

from __future__ import annotations

import hashlib
import math
import re
import threading
from collections import OrderedDict
from pathlib import Path
from typing import Protocol

QUERY_CACHE_SIZE = 4096
BGE_QUERY_PREFIX = "Represent this sentence for searching relevant passages: "


class Embedder(Protocol):
    name: str

    def embed_documents(self, texts: list[str]) -> list[list[float]]: ...

    def embed_query(self, text: str) -> list[float]: ...


class FastEmbedEmbedder:
    """BAAI/bge-small-en-v1.5 via fastembed. The model (about 130 MB) downloads on first use."""

    def __init__(self, model_name: str, cache_dir: Path):
        self.name = model_name
        self._cache_dir = cache_dir
        self._model = None
        self._lock = threading.Lock()
        # Agents search the same wording many times in one run (each agent seeds from the
        # question text, the Fix agent re-searches its rewrite). Query vectors are kept.
        self._queries: OrderedDict[str, list[float]] = OrderedDict()
        self._queries_lock = threading.Lock()

    @property
    def loaded(self) -> bool:
        return self._model is not None

    def _get(self):
        if self._model is None:
            with self._lock:
                if self._model is None:
                    from fastembed import TextEmbedding

                    self._cache_dir.mkdir(parents=True, exist_ok=True)
                    self._model = TextEmbedding(model_name=self.name, cache_dir=str(self._cache_dir))
        return self._model

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        if not texts:
            return []
        model = self._get()
        with self._lock:  # onnxruntime sessions are not safe to share mid-batch
            return [_unit(v.tolist()) for v in model.embed(texts, batch_size=32)]

    def embed_query(self, text: str) -> list[float]:
        prefix = BGE_QUERY_PREFIX if "bge" in self.name.lower() else ""
        with self._queries_lock:
            vec = self._queries.get(text)
            if vec is not None:
                self._queries.move_to_end(text)
                return vec
        vec = self.embed_documents([prefix + text])[0]
        with self._queries_lock:
            self._queries[text] = vec
            while len(self._queries) > QUERY_CACHE_SIZE:
                self._queries.popitem(last=False)
        return vec


class HashEmbedder:
    """Deterministic bag-of-words embedder for tests. No download, no semantics."""

    name = "hash-256"
    dim = 256

    def _vec(self, text: str) -> list[float]:
        v = [0.0] * self.dim
        for tok in re.findall(r"[a-z0-9²³]+", text.lower()):
            if len(tok) > 3 and tok.endswith("s"):
                tok = tok[:-1]
            h = int.from_bytes(hashlib.md5(tok.encode()).digest()[:4], "little")
            v[h % self.dim] += 1.0
        return _unit(v)

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        return [self._vec(t) for t in texts]

    def embed_query(self, text: str) -> list[float]:
        return self._vec(text)


def _unit(v: list[float]) -> list[float]:
    n = math.sqrt(sum(x * x for x in v))
    return [x / n for x in v] if n else v
