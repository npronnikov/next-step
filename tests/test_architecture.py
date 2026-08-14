import json
import sqlite3
import tempfile
import unittest
from pathlib import Path

from pydantic import ValidationError
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import Session

from app.api.contracts import ChildCreateRequest, RegisterRequest
from app.db.base import Base
from app.db.models import ChildProfile, Household, ParentAccount
import app.db.models  # noqa: F401
from app.migration.legacy_import import import_legacy_database


class ContractTests(unittest.TestCase):
    def test_contracts_accept_camel_case_and_reject_unknown_fields(self):
        request = ChildCreateRequest.model_validate({
            "displayName": "Мира",
            "login": "mira",
            "dailyFocusLimit": 4,
        })
        self.assertEqual("Мира", request.display_name)
        self.assertEqual(4, request.payload()["dailyFocusLimit"])

        with self.assertRaises(ValidationError):
            RegisterRequest.model_validate({
                "parentName": "Parent", "email": "p@example.test", "password": "Password123",
                "householdName": "Family", "childName": "Child", "childLogin": "child",
                "timezone": "UTC", "privacyAccepted": True, "unexpected": True,
            })


class RelationalSchemaTests(unittest.TestCase):
    def test_schema_contains_tenant_scoped_core_tables(self):
        engine = create_engine("sqlite:///:memory:")
        Base.metadata.create_all(engine)
        self.assertIn("households", Base.metadata.tables)
        self.assertIn("assignments", Base.metadata.tables)
        self.assertIn("ledger_entries", Base.metadata.tables)
        self.assertIn("outbox_events", Base.metadata.tables)
        self.assertEqual(31, len(Base.metadata.tables))

    def test_legacy_import_is_idempotent(self):
        with tempfile.TemporaryDirectory(prefix="next-step-architecture-") as directory:
            source = Path(directory) / "legacy.db"
            connection = sqlite3.connect(source)
            connection.executescript(
                """
                CREATE TABLE app_state(id INTEGER PRIMARY KEY, json TEXT NOT NULL, updated_at TEXT NOT NULL);
                CREATE TABLE sessions(
                    token_hash TEXT PRIMARY KEY, role TEXT NOT NULL, parent_id TEXT, child_id TEXT,
                    household_id TEXT NOT NULL, device_name TEXT NOT NULL, expires_at TEXT NOT NULL,
                    last_seen_at TEXT NOT NULL, revoked_at TEXT, created_at TEXT NOT NULL
                );
                CREATE TABLE password_tokens(
                    token_hash TEXT PRIMARY KEY, child_id TEXT NOT NULL, purpose TEXT NOT NULL,
                    expires_at TEXT NOT NULL, used_at TEXT, revoked_at TEXT, created_at TEXT NOT NULL
                );
                """
            )
            now = "2026-08-14T10:00:00Z"
            state = {
                "households": {"household_1": {
                    "id": "household_1", "name": "Test", "timezone": "UTC", "revision": 1,
                    "parentIds": ["parent_1"], "childIds": ["child_1"], "createdAt": now, "updatedAt": now,
                }},
                "parents": {"parent_1": {
                    "id": "parent_1", "householdId": "household_1", "displayName": "Parent",
                    "email": "p@example.test", "emailNormalized": "p@example.test", "passwordHash": "hash",
                    "status": "ACTIVE", "createdAt": now,
                }},
                "children": {"child_1": {
                    "id": "child_1", "householdId": "household_1", "displayName": "Child", "shortName": "",
                    "login": "child", "loginNormalized": "child", "passwordHash": "hash", "timezone": "UTC",
                    "dailyFocusLimit": 3, "status": "ACTIVE", "revision": 1, "createdAt": now, "updatedAt": now,
                }},
                "progress": {}, "skills": {}, "goals": {}, "series": {}, "templates": {}, "assignments": {},
                "rules": {}, "violations": {}, "storeItems": {}, "orders": {}, "artifacts": {},
                "ownedArtifacts": {}, "characters": {}, "conversations": {}, "files": {}, "notifications": {},
                "events": [], "transactions": [], "achievements": {},
            }
            connection.execute("INSERT INTO app_state VALUES(1, ?, ?)", (json.dumps(state), now))
            connection.commit()
            connection.close()

            engine = create_engine("sqlite:///:memory:")
            Base.metadata.create_all(engine)
            with Session(engine) as session:
                with session.begin():
                    import_legacy_database(session, source)
                with session.begin():
                    import_legacy_database(session, source)
                self.assertEqual(1, session.scalar(select(func.count()).select_from(Household)))
                self.assertEqual(1, session.scalar(select(func.count()).select_from(ParentAccount)))
                self.assertEqual(1, session.scalar(select(func.count()).select_from(ChildProfile)))


if __name__ == "__main__":
    unittest.main()
