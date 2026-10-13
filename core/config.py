"""App configuration (stdlib only — no third-party import at module load).

Full settings (pydantic-settings) come with the first vertical slice.
"""

import os


def getenv(name: str, default: str = "") -> str:
    return os.getenv(name, default)


DATABASE_URL = getenv("DATABASE_URL", "postgresql+asyncpg://localhost/paintacles")
API_V1_PREFIX = getenv("API_V1_PREFIX", "/api/v1")
ENV = getenv("ENV", "local")
