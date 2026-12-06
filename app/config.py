"""Settings, read from environment variables (see .env.example)."""
from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


@dataclass(frozen=True)
class Settings:
    # LLM: "gemini" uses Google Gemini; "offline" uses the built-in readers (demo / tests).
    llm_mode: str = os.getenv("MCM_LLM_MODE", "auto")  # auto | gemini | offline
    gemini_api_key: str | None = os.getenv("GEMINI_API_KEY")
    gemini_model: str = os.getenv("GEMINI_MODEL", "gemini-2.5-flash")
    # Enterprise route: Vertex AI in EFL's own Google Cloud project (recommended for real data).
    use_vertex: bool = os.getenv("GOOGLE_GENAI_USE_VERTEXAI", "false").lower() == "true"
    gcp_project: str | None = os.getenv("GOOGLE_CLOUD_PROJECT")
    gcp_location: str = os.getenv("GOOGLE_CLOUD_LOCATION", "asia-south1")

    policy_file: Path = Path(os.getenv("MCM_POLICY_FILE", ROOT / "policy" / "solar_rooftop_v0.yaml"))
    runs_dir: Path = Path(os.getenv("MCM_RUNS_DIR", ROOT / "runs"))
    # Verification APIs: "offline" does format checks only. Plug a provider in app/verifiers.py.
    verifier: str = os.getenv("MCM_VERIFIER", "offline")

    def resolved_mode(self) -> str:
        if self.llm_mode in ("gemini", "offline"):
            return self.llm_mode
        if self.use_vertex and self.gcp_project:
            return "gemini"
        return "gemini" if self.gemini_api_key else "offline"


settings = Settings()
