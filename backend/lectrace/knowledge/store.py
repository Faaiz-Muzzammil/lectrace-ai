"""Lecture evidence index: dense vectors in ChromaDB fused with BM25 keyword ranking.

Dense retrieval finds paraphrases; BM25 keeps exact technical terms ("quicksort",
"O(n²)") from being out-ranked by loosely related passages. Every search can be
bounded by teaching week so an agent only sees what had been delivered by the
time of the assessment.
"""

from __future__ import annotations

import math
import re
import threading
from collections import Counter
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from sqlalchemy import select

from ..db import Chunk, Database
from .embeddings import Embedder

_TOKEN = re.compile(r"[a-z0-9²³]+")
_STOP = frozenset(
    """a an and are as at be by for from has have in is it its of on or that the this to was were
    will with what which who how why when where do does did can could should would explain describe
    define state give write discuss briefly using use given following""".split()
)
RRF_K = 60


def tokenize(text: str) -> list[str]:
    toks = []
    for t in _TOKEN.findall(text.lower()):
        if t in _STOP:
            continue
        if len(t) > 3 and t.endswith("s") and not t.endswith("ss"):
            t = t[:-1]
        toks.append(t)
    return toks


@dataclass
class Passage:
    ref: str
    source: str  # lecture | attested
    lecture_no: int
    week: int
    locator: str
    title: str
    text: str
    label: str
    chunk_id: int
    lecture_id: int | None
    lecture_title: str = ""
    score: float = 0.0
    similarity: float | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def passage_from_chunk(c: Chunk) -> Passage:
    return Passage(
        ref=c.ref,
        source=c.source,
        lecture_no=c.lecture_no,
        week=c.week,
        locator=c.locator,
        title=c.title,
        text=c.text,
        label=c.label,
        chunk_id=c.id,
        lecture_id=c.lecture_id,
        lecture_title=c.lecture_title or "",
    )


class _BM25:
    def __init__(self, docs: list[list[str]], k1: float = 1.5, b: float = 0.75):
        self.k1, self.b = k1, b
        self.n = len(docs)
        self.tf = [Counter(d) for d in docs]
        self.len = [len(d) for d in docs]
        self.avg = (sum(self.len) / self.n) if self.n else 0.0
        df: Counter[str] = Counter()
        for d in docs:
            df.update(set(d))
        self.idf = {t: math.log(1 + (self.n - f + 0.5) / (f + 0.5)) for t, f in df.items()}

    def scores(self, query: list[str]) -> list[float]:
        out = [0.0] * self.n
        if not self.n or not self.avg:
            return out
        for term in set(query):
            idf = self.idf.get(term)
            if idf is None:
                continue
            for i, tf in enumerate(self.tf):
                f = tf.get(term, 0)
                if f:
                    denom = f + self.k1 * (1 - self.b + self.b * self.len[i] / self.avg)
                    out[i] += idf * f * (self.k1 + 1) / denom
        return out


class LectureIndex:
    def __init__(self, chroma_dir: Path | None, embedder: Embedder, db: Database):
        import chromadb
        from chromadb.config import Settings as ChromaSettings

        self.db = db
        self.embedder = embedder
        cfg = ChromaSettings(anonymized_telemetry=False)
        if chroma_dir is None:
            self._client = chromadb.EphemeralClient(settings=cfg)
        else:
            Path(chroma_dir).mkdir(parents=True, exist_ok=True)
            self._client = chromadb.PersistentClient(path=str(chroma_dir), settings=cfg)
        self._lock = threading.RLock()
        self._corpus: dict[int, tuple[list[Passage], _BM25, dict[str, int]]] = {}

    # ---- collections

    def _name(self, course_id: int) -> str:
        safe = re.sub(r"[^a-z0-9]+", "-", self.embedder.name.lower()).strip("-")[:24]
        return f"course-{course_id}-{safe}"

    def _collection(self, course_id: int):
        return self._client.get_or_create_collection(
            name=self._name(course_id), metadata={"hnsw:space": "cosine"}
        )

    def invalidate(self, course_id: int) -> None:
        with self._lock:
            self._corpus.pop(course_id, None)

    # ---- writes

    def add_chunks(self, course_id: int, chunks: list[Chunk]) -> None:
        if not chunks:
            return
        vectors = self.embedder.embed_documents([_embed_text(c) for c in chunks])
        col = self._collection(course_id)
        with self._lock:
            for i in range(0, len(chunks), 200):
                batch = chunks[i : i + 200]
                col.upsert(
                    ids=[c.ref for c in batch],
                    embeddings=vectors[i : i + 200],
                    metadatas=[
                        {
                            "week": int(c.week),
                            "lecture_no": int(c.lecture_no),
                            "lecture_id": int(c.lecture_id or 0),
                            "source": c.source,
                        }
                        for c in batch
                    ],
                    documents=[c.text for c in batch],
                )
        self.invalidate(course_id)

    def remove_refs(self, course_id: int, refs: list[str]) -> None:
        if refs:
            col = self._collection(course_id)
            with self._lock:
                for i in range(0, len(refs), 200):
                    col.delete(ids=refs[i : i + 200])
        self.invalidate(course_id)

    def update_week(self, course_id: int, chunks: list[Chunk]) -> None:
        """Re-stamp metadata after a lecture's week or number changes."""
        if chunks:
            col = self._collection(course_id)
            with self._lock:
                for i in range(0, len(chunks), 200):
                    batch = chunks[i : i + 200]
                    col.update(
                        ids=[c.ref for c in batch],
                        metadatas=[
                            {
                                "week": int(c.week),
                                "lecture_no": int(c.lecture_no),
                                "lecture_id": int(c.lecture_id or 0),
                                "source": c.source,
                            }
                            for c in batch
                        ],
                    )
        self.invalidate(course_id)

    def drop_course(self, course_id: int) -> None:
        with self._lock:
            try:
                self._client.delete_collection(self._name(course_id))
            except Exception:
                pass
        self.invalidate(course_id)

    def rebuild(self, course_id: int) -> int:
        """Re-embed everything for a course from SQLite, the source of truth."""
        self.drop_course(course_id)
        with self.db.session() as s:
            chunks = list(s.scalars(select(Chunk).where(Chunk.course_id == course_id)))
            self.add_chunks(course_id, chunks)
            return len(chunks)

    # ---- reads

    def _load(self, course_id: int) -> tuple[list[Passage], _BM25, dict[str, int]]:
        with self._lock:
            cached = self._corpus.get(course_id)
            if cached is not None:
                return cached
        with self.db.session() as s:
            rows = list(s.scalars(select(Chunk).where(Chunk.course_id == course_id).order_by(Chunk.id)))
            passages = [passage_from_chunk(c) for c in rows]
        bm25 = _BM25([tokenize(f"{p.lecture_title} {p.title} {p.text}") for p in passages])
        by_ref = {p.ref: i for i, p in enumerate(passages)}
        entry = (passages, bm25, by_ref)
        with self._lock:
            self._corpus[course_id] = entry
        return entry

    def count(self, course_id: int) -> int:
        return len(self._load(course_id)[0])

    def get(self, course_id: int, ref: str) -> Passage | None:
        passages, _bm, by_ref = self._load(course_id)
        i = by_ref.get(ref)
        if i is None:
            i = by_ref.get(normalize_ref(ref, by_ref))
        return passages[i] if i is not None else None

    def around(self, course_id: int, ref: str, radius: int = 1) -> list[Passage]:
        """The passage plus its neighbours in the same material, in teaching order."""
        passages, _bm, by_ref = self._load(course_id)
        i = by_ref.get(ref)
        if i is None:
            i = by_ref.get(normalize_ref(ref, by_ref))
        if i is None:
            return []
        me = passages[i]
        out = [
            passages[j]
            for j in range(max(0, i - radius), min(len(passages), i + radius + 1))
            if passages[j].lecture_id == me.lecture_id and passages[j].source == me.source
        ]
        return out

    def all_passages(self, course_id: int) -> list[Passage]:
        return list(self._load(course_id)[0])

    def search(
        self,
        course_id: int,
        query: str,
        k: int = 6,
        max_week: int | None = None,
        min_week: int | None = None,
    ) -> list[Passage]:
        query = (query or "").strip()
        passages, bm25, by_ref = self._load(course_id)
        if not query or not passages:
            return []

        def in_window(p: Passage) -> bool:
            if max_week is not None and p.week > max_week:
                return False
            if min_week is not None and p.week < min_week:
                return False
            return True

        allowed = [i for i, p in enumerate(passages) if in_window(p)]
        if not allowed:
            return []
        allowed_set = set(allowed)
        pool = max(24, k * 4)

        # Dense
        dense_rank: list[int] = []
        sims: dict[int, float] = {}
        try:
            where: dict[str, Any] | None = None
            conds = []
            if max_week is not None:
                conds.append({"week": {"$lte": int(max_week)}})
            if min_week is not None:
                conds.append({"week": {"$gte": int(min_week)}})
            if len(conds) == 1:
                where = conds[0]
            elif conds:
                where = {"$and": conds}
            col = self._collection(course_id)
            # Embed outside the index lock, so parallel agents do not queue behind each other.
            vector = self.embedder.embed_query(query)
            with self._lock:
                res = col.query(
                    query_embeddings=[vector],
                    n_results=min(pool, len(allowed)),
                    where=where,
                    include=["distances"],
                )
            ids = (res.get("ids") or [[]])[0]
            dists = (res.get("distances") or [[]])[0]
            for ref, dist in zip(ids, dists):
                i = by_ref.get(ref)
                if i is not None and i in allowed_set:
                    dense_rank.append(i)
                    sims[i] = 1.0 - float(dist)
        except Exception:
            dense_rank = []  # keyword ranking still works if the vector index is unavailable

        # Keyword
        scores = bm25.scores(tokenize(query))
        kw = sorted((i for i in allowed if scores[i] > 0), key=lambda i: scores[i], reverse=True)[:pool]

        fused: dict[int, float] = {}
        for rank, i in enumerate(dense_rank):
            fused[i] = fused.get(i, 0.0) + 1.0 / (RRF_K + rank + 1)
        for rank, i in enumerate(kw):
            fused[i] = fused.get(i, 0.0) + 1.0 / (RRF_K + rank + 1)

        top = sorted(fused, key=lambda i: fused[i], reverse=True)[:k]
        out = []
        for i in top:
            p = Passage(**{**passages[i].to_dict(), "score": round(fused[i], 5), "similarity": sims.get(i)})
            out.append(p)
        return out


def _embed_text(c: Chunk) -> str:
    return f"{c.title}\n{c.text}" if c.title and not c.text.startswith(c.title) else c.text


def normalize_ref(ref: str, known: dict[str, Any]) -> str:
    """Recover a reference a model wrote slightly wrong: brackets, case, stray spaces."""
    r = (ref or "").strip().strip("[](){}<>\"'` ").replace(" ", "")
    if r in known:
        return r
    low = {k.lower(): k for k in known}
    return low.get(r.lower(), r)
