from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parents[2]


@dataclass(frozen=True)
class Settings:
    database_url: str
    legacy_database_path: Path
    uploads_dir: Path
    app_env: str

    @classmethod
    def from_env(cls) -> "Settings":
        return cls(
            database_url=os.getenv(
                "DATABASE_URL",
                f"sqlite:///{PROJECT_ROOT / 'data' / 'next_step_v2.db'}",
            ),
            legacy_database_path=Path(
                os.getenv("NEXT_STEP_DB", str(PROJECT_ROOT / "data" / "app.db"))
            ),
            uploads_dir=Path(os.getenv("UPLOADS_DIR", str(PROJECT_ROOT / "uploads"))),
            app_env=os.getenv("APP_ENV", "development").lower(),
        )


settings = Settings.from_env()
