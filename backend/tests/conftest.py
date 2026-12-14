from __future__ import annotations

import pytest

from lectrace.config import Settings
from lectrace.knowledge.embeddings import HashEmbedder
from lectrace.runtime import Runtime
from lectrace.sample.build import install_sample

from .fakes import SimModel


def make_settings(tmp_path, **over) -> Settings:
    base = dict(
        GEMINI_API_KEY="",
        LECTRACE_DATA_DIR=str(tmp_path / "data"),
        LECTRACE_LLM_RPM=2000,
        LECTRACE_CONCURRENCY=3,
        LECTRACE_PDF_ENGINE="native",
        LECTRACE_GEMINI_PAID_TIER=True,
        LANGFUSE_PUBLIC_KEY="",
        LANGFUSE_SECRET_KEY="",
        # Starlette's TestClient sends "Host: testserver".
        LECTRACE_ALLOWED_HOSTS="localhost,127.0.0.1,::1,testserver",
    )
    base.update(over)
    return Settings(_env_file=None, **base)


@pytest.fixture
def sim() -> SimModel:
    return SimModel()


@pytest.fixture
def rt(tmp_path, sim):
    runtime = Runtime(make_settings(tmp_path), backend=sim, embedder=HashEmbedder(), inline_jobs=True)
    yield runtime
    runtime.shutdown()


@pytest.fixture
def rt_nollm(tmp_path):
    runtime = Runtime(make_settings(tmp_path), backend=None, embedder=HashEmbedder(), inline_jobs=True)
    yield runtime
    runtime.shutdown()


@pytest.fixture
def sample(rt) -> int:
    """The sample course, ingested. Returns the course id."""
    return install_sample(rt)
