#!/usr/bin/env python3
from __future__ import annotations

import argparse
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from alembic import command
from alembic.config import Config
from sqlalchemy.orm import Session

from app.core.config import settings
from app.db.session import build_engine
from app.migration.legacy_import import import_legacy_database


def main() -> None:
    parser = argparse.ArgumentParser(description="Import the legacy JSON state into the normalized database")
    parser.add_argument("--source", type=Path, default=settings.legacy_database_path)
    parser.add_argument("--database-url", default=settings.database_url)
    args = parser.parse_args()

    alembic = Config("alembic.ini")
    alembic.set_main_option("sqlalchemy.url", args.database_url.replace("%", "%%"))
    command.upgrade(alembic, "head")

    engine = build_engine(args.database_url)
    with Session(engine) as session, session.begin():
        counts = import_legacy_database(session, args.source)

    print("Legacy import completed:")
    for name, count in sorted(counts.items()):
        print(f"  {name}: {count}")


if __name__ == "__main__":
    main()
