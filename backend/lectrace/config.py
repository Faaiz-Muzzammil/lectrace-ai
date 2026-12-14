"""Runtime settings, read from environment variables and backend/.env."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import AliasChoices, Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_DIR = Path(__file__).resolve().parent.parent


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=str(BACKEND_DIR / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
        populate_by_name=True,
    )

    # --- LLM -----------------------------------------------------------------
    gemini_api_key: str = Field(
        default="", validation_alias=AliasChoices("GEMINI_API_KEY", "GOOGLE_API_KEY")
    )
    gemini_model: str = Field(default="gemini-3.8-flash", validation_alias="GEMINI_MODEL")
    # Real exam papers go to the model only when the key is on Gemini's paid tier, which
    # Google does not use for training. Google offers no way to read a key's tier, so the
    # teacher confirms it here. While false, real papers are split by rules and are not
    # audited; the sample course is unaffected.
    gemini_paid_tier: bool = Field(default=False, validation_alias="LECTRACE_GEMINI_PAID_TIER")
    # Tried in order when the main model is overloaded, out of quota or missing.
    gemini_fallback_models: str = Field(
        default="gemini-3.6-flash,gemini-3.5-flash-lite,gemini-3.1-flash-lite", validation_alias="GEMINI_FALLBACK_MODELS"
    )
    # None leaves the provider default in place. Gemini 3-series guidance is to
    # keep the default; consistency comes from evidence checks done in code.
    temperature: float | None = Field(default=None, validation_alias="LECTRACE_TEMPERATURE")
    llm_rpm: int = Field(default=10, ge=1, le=2000, validation_alias="LECTRACE_LLM_RPM")
    # Estimated input tokens per minute across all calls. Free-tier Gemini keys allow
    # 250,000; the default leaves headroom. 0 turns the token limit off.
    llm_tpm: int = Field(default=200_000, ge=0, validation_alias="LECTRACE_LLM_TPM")
    # Gemini's reasoning depth for every agent call. "low" answers several times faster than
    # the model default with little loss on these structured checks; the Rewriter always
    # thinks at least at "medium". Empty leaves the model default.
    thinking_level: Literal["", "minimal", "low", "medium", "high"] = Field(
        default="low", validation_alias="LECTRACE_THINKING_LEVEL"
    )
    # Ask every agent for short, plain output (fewer tokens, faster runs).
    terse_output: bool = Field(default=True, validation_alias="LECTRACE_TERSE_OUTPUT")
    llm_max_retries: int = Field(default=5, ge=0, le=10, validation_alias="LECTRACE_LLM_MAX_RETRIES")
    llm_timeout_s: int = Field(default=120, ge=10, le=900, validation_alias="LECTRACE_LLM_TIMEOUT_S")
    llm_cache: bool = Field(default=True, validation_alias="LECTRACE_LLM_CACHE")
    # Input plus output tokens one run may use before it is stopped. 0 means no limit.
    max_run_tokens: int = Field(default=0, ge=0, validation_alias="LECTRACE_MAX_RUN_TOKENS")

    # --- Pipeline ------------------------------------------------------------
    concurrency: int = Field(default=3, ge=1, le=16, validation_alias="LECTRACE_CONCURRENCY")
    max_fix_attempts: int = Field(default=2, ge=0, le=5, validation_alias="LECTRACE_MAX_FIX_ATTEMPTS")
    max_tool_rounds: int = Field(default=5, ge=1, le=12, validation_alias="LECTRACE_MAX_TOOL_ROUNDS")

    # --- Knowledge -----------------------------------------------------------
    embed_model: str = Field(default="BAAI/bge-small-en-v1.5", validation_alias="LECTRACE_EMBED_MODEL")
    # Read slide pictures and scanned pages with the model at upload (needs the API key).
    describe_images: bool = Field(default=True, validation_alias="LECTRACE_DESCRIBE_IMAGES")
    pdf_engine: Literal["auto", "native", "docling"] = Field(
        default="auto", validation_alias="LECTRACE_PDF_ENGINE"
    )

    # --- Storage and server --------------------------------------------------
    data_dir: Path = Field(default=BACKEND_DIR / "data", validation_alias="LECTRACE_DATA_DIR")
    max_upload_mb: int = Field(default=50, ge=1, le=500, validation_alias="LECTRACE_MAX_UPLOAD_MB")
    # Lecture recordings (video or audio) are larger; Gemini's Files API takes up to 2 GB.
    max_media_upload_mb: int = Field(default=1024, ge=1, le=2000, validation_alias="LECTRACE_MAX_MEDIA_UPLOAD_MB")
    cors_origins: str = Field(
        default="http://localhost:3000,http://127.0.0.1:3000",
        validation_alias="LECTRACE_CORS_ORIGINS",
    )
    # Host names the API answers to. Anything else is refused, which stops a hostile web page
    # from reaching the API through a domain re-pointed at this machine (DNS rebinding).
    allowed_hosts: str = Field(default="localhost,127.0.0.1,::1", validation_alias="LECTRACE_ALLOWED_HOSTS")
    # The API has no login. `python -m lectrace` refuses to listen on anything but this machine
    # unless this is true, and then LECTRACE_ALLOWED_HOSTS must name the address it is reached by.
    allow_remote: bool = Field(default=False, validation_alias="LECTRACE_ALLOW_REMOTE")
    # Largest request body that is not a file upload (JSON and plain forms).
    max_json_mb: int = Field(default=4, ge=1, le=64, validation_alias="LECTRACE_MAX_JSON_MB")

    # --- Tracing (optional) --------------------------------------------------
    langfuse_public_key: str = Field(default="", validation_alias="LANGFUSE_PUBLIC_KEY")
    langfuse_secret_key: str = Field(default="", validation_alias="LANGFUSE_SECRET_KEY")
    langfuse_host: str = Field(
        default="", validation_alias=AliasChoices("LANGFUSE_HOST", "LANGFUSE_BASE_URL")
    )

    @field_validator("temperature", mode="before")
    @classmethod
    def _blank_temperature(cls, v):
        if v is None or (isinstance(v, str) and not v.strip()):
            return None
        return v

    @field_validator("temperature")
    @classmethod
    def _temperature_range(cls, v):
        if v is not None and not (0.0 <= v <= 2.0):
            raise ValueError("LECTRACE_TEMPERATURE must be between 0 and 2")
        return v

    @field_validator("gemini_api_key", "gemini_model", mode="before")
    @classmethod
    def _strip(cls, v):
        return v.strip() if isinstance(v, str) else v

    # Derived paths
    @property
    def db_path(self) -> Path:
        return self.data_dir / "lectrace.sqlite3"

    @property
    def upload_dir(self) -> Path:
        return self.data_dir / "uploads"

    @property
    def chroma_dir(self) -> Path:
        return self.data_dir / "chroma"

    @property
    def model_cache_dir(self) -> Path:
        return self.data_dir / "models"

    @property
    def fallback_model_list(self) -> list[str]:
        return [m.strip() for m in self.gemini_fallback_models.split(",") if m.strip()]

    @property
    def model_chain(self) -> list[str]:
        """The main model, then each fallback once."""
        out: list[str] = []
        for m in [self.gemini_model, *self.fallback_model_list]:
            if m and m not in out:
                out.append(m)
        return out

    @property
    def audit_concurrency(self) -> int:
        """Questions audited at once. One question already runs three agents side by side,
        which fills about 10 calls a minute on its own, so more questions in parallel only
        interleave them: the run takes as long, and the first result arrives much later.
        The rate limit applies per model and new requests move to a model with room, so the
        budget is the limit times the number of models in the chain."""
        return max(1, min(self.concurrency, self.llm_rpm * len(self.model_chain) // 10))

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip().rstrip("/") for o in self.cors_origins.split(",") if o.strip()]

    @property
    def allowed_host_list(self) -> list[str]:
        return [h.strip() for h in self.allowed_hosts.split(",") if h.strip()]

    @property
    def max_request_bytes(self) -> int:
        """A recording and its transcript in one request, plus room for the form fields."""
        return (self.max_media_upload_mb + self.max_upload_mb + 1) * 1024 * 1024

    @property
    def llm_configured(self) -> bool:
        return bool(self.gemini_api_key)

    @property
    def langfuse_configured(self) -> bool:
        return bool(self.langfuse_public_key and self.langfuse_secret_key)

    def ensure_dirs(self) -> None:
        for p in (self.data_dir, self.upload_dir, self.chroma_dir, self.model_cache_dir):
            p.mkdir(parents=True, exist_ok=True)


@lru_cache
def get_settings() -> Settings:
    return Settings()
