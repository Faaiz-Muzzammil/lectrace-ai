"""Hosts the Lectrace API on Modal (modal.com) for the demo web app on Vercel.

Local use does not need this: run.ps1 starts the API on 127.0.0.1:8000.

One-time setup:
    pip install modal
    modal setup                                   # log in
    python deploy/modal_secret.py                 # stores GEMINI_API_KEY from backend/.env

Deploy (and redeploy after backend changes):
    modal deploy deploy/modal_app.py

Model and rate settings are copied from backend/.env when you deploy. The web app's address
defaults to https://lectrace-ai.vercel.app; set LECTRACE_WEB_ORIGIN to change it.

One container serves every visitor, so runs and the database stay consistent. Its disk is
temporary: the database resets when the container scales down after 20 idle minutes, and the
sample course reinstalls with one click.
"""

from __future__ import annotations

import os
from pathlib import Path

import modal

APP_DIR = "/root/app"
DATA_DIR = "/data/lectrace"
EMBED_MODEL = "BAAI/bge-small-en-v1.5"

# Settings worth carrying over from backend/.env. Host names, origins, data folder and remote
# access are set for the hosted demo below.
COPIED = (
    "GEMINI_MODEL",
    "GEMINI_FALLBACK_MODELS",
    "LECTRACE_GEMINI_PAID_TIER",
    "LECTRACE_LLM_RPM",
    "LECTRACE_LLM_TPM",
    "LECTRACE_CONCURRENCY",
    "LECTRACE_THINKING_LEVEL",
    "LECTRACE_TERSE_OUTPUT",
    "LECTRACE_MAX_FIX_ATTEMPTS",
    "LECTRACE_TEMPERATURE",
    "LECTRACE_PDF_ENGINE",
    "LECTRACE_MAX_UPLOAD_MB",
    "LECTRACE_MAX_MEDIA_UPLOAD_MB",
)


def _local_settings(backend: Path) -> dict[str, str]:
    env: dict[str, str] = {}
    path = backend / ".env"
    if path.exists():
        for line in path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                key, value = line.split("=", 1)
                env[key.strip()] = value.strip().strip('"').strip("'")
    settings = {k: env[k] for k in COPIED if env.get(k)}
    settings.update(
        LECTRACE_DATA_DIR=DATA_DIR,
        LECTRACE_ALLOW_REMOTE="true",
        # The Host guard stops DNS rebinding against a server on the teacher's own machine. A
        # public demo URL gains nothing from it, and its host name is assigned by Modal.
        LECTRACE_ALLOWED_HOSTS="*",
        LECTRACE_CORS_ORIGINS=os.environ.get("LECTRACE_WEB_ORIGIN", "https://lectrace-ai.vercel.app"),
    )
    return settings


image = modal.Image.debian_slim(python_version="3.12")
if modal.is_local():
    backend = Path(__file__).resolve().parents[1] / "backend"
    image = (
        image.pip_install_from_requirements(str(backend / "requirements.txt"))
        # Bake the embedding model in, so the first search does not wait on a download.
        .run_commands(
            f"python -c \"from fastembed import TextEmbedding; TextEmbedding('{EMBED_MODEL}', cache_dir='{DATA_DIR}/models')\""
        )
        .env(_local_settings(backend))
        .add_local_dir(str(backend / "lectrace"), f"{APP_DIR}/lectrace", ignore=["**/__pycache__", "**/*.pyc"])
    )

app = modal.App("lectrace-api")


@app.function(
    image=image,
    secrets=[modal.Secret.from_name("lectrace-gemini")],
    cpu=1.0,
    memory=2048,
    min_containers=0,
    max_containers=1,
    scaledown_window=1200,
    timeout=3600,
)
@modal.concurrent(max_inputs=64)
@modal.asgi_app(label="lectrace-api")
def serve():
    import sys

    sys.path.insert(0, APP_DIR)
    from lectrace.main import app as web

    return web
