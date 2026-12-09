"""Configuration for BriefReady Backend (Darshan Neve - Backend / Output)."""

import os


class Settings:
    APP_NAME: str = "BriefReady API"
    APP_VERSION: str = "1.0.0"
    # Input size limits (Responsible Design: prevent oversized untrusted payloads)
    MIN_REQUEST_CHARS: int = 5
    MAX_REQUEST_CHARS: int = 10000

    # Privacy & Responsible Design: never store or log user project requests
    LOG_REQUEST_TEXT: bool = False
    STORE_REQUESTS: bool = False

    # Optional AI configuration (server-side only; never exposed to browser)
    AI_PROVIDER: str = os.getenv("BRIEFREADY_AI_PROVIDER", "gemini").strip().lower()
    AI_API_KEY: str = os.getenv("BRIEFREADY_AI_API_KEY", "")
    AI_MODEL: str = os.getenv("BRIEFREADY_AI_MODEL", "gemini-3.5-flash-lite")
    AI_BASE_URL: str = os.getenv("BRIEFREADY_AI_BASE_URL", "")
    AI_TIMEOUT_SECONDS: float = float(os.getenv("BRIEFREADY_AI_TIMEOUT", "8.0"))

    # Static frontend directory (served from the same FastAPI app)
    STATIC_DIR: str = os.path.join(
        os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "static"
    )


settings = Settings()
