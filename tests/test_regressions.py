import os
import tempfile
import unittest
from datetime import date


_temp_root = tempfile.mkdtemp(prefix="next-step-tests-")
os.environ["NEXT_STEP_DB"] = os.path.join(_temp_root, "app.db")
os.environ["UPLOADS_DIR"] = os.path.join(_temp_root, "uploads")
os.environ["TOKEN_PEPPER"] = "test-only-pepper"
os.environ["NEXT_STEP_DEMO_MODE"] = "0"

import main  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402


class FileAccessTests(unittest.TestCase):
    def setUp(self):
        self.state = main.empty_state()
        self.state["assignments"]["assignment-a"] = {"childProfileId": "child-a"}
        self.state["conversations"]["child-a"] = {
            "childProfileId": "child-a",
            "messages": [{"id": "message-a"}],
        }
        self.child_a = main.AuthContext("CHILD", "household-a", child_id="child-a")
        self.child_b = main.AuthContext("CHILD", "household-a", child_id="child-b")
        self.parent = main.AuthContext("PARENT", "household-a", parent_id="parent-a")

    def file(self, **changes):
        result = {
            "householdId": "household-a",
            "ownerChildId": "child-a",
            "status": "ATTACHED",
            "attachedTo": "assignment:assignment-a",
        }
        result.update(changes)
        return result

    def test_sibling_cannot_read_assignment_attachment(self):
        self.assertTrue(main.can_access_file(self.state, self.child_a, self.file()))
        self.assertFalse(main.can_access_file(self.state, self.child_b, self.file()))

    def test_parent_and_shared_catalog_assets_remain_accessible(self):
        self.assertTrue(main.can_access_file(self.state, self.parent, self.file()))
        shared = self.file(ownerChildId=None, attachedTo="store-item:item-a")
        self.assertTrue(main.can_access_file(self.state, self.child_b, shared))

    def test_temporary_upload_is_owner_only(self):
        temporary = self.file(status="TEMPORARY", attachedTo=None)
        self.assertTrue(main.can_access_file(self.state, self.child_a, temporary))
        self.assertFalse(main.can_access_file(self.state, self.child_b, temporary))


class RecurrenceTests(unittest.TestCase):
    def series(self, kind, until="2026-09-30", weekdays=None):
        return {
            "template": {"dueDate": "2026-08-10"},
            "recurrence": {"kind": kind, "untilDate": until, "weekdays": weekdays or []},
        }

    def test_daily_window_rolls_forward(self):
        dates = main.series_window_dates(self.series("DAILY"), date(2026, 9, 1), date(2026, 9, 30))
        self.assertEqual(30, len(dates))
        self.assertEqual("2026-09-01", dates[0])
        self.assertEqual("2026-09-30", dates[-1])

    def test_weekly_schedule_is_anchored(self):
        dates = main.series_window_dates(self.series("WEEKLY"), date(2026, 8, 10), date(2026, 9, 7))
        self.assertEqual(["2026-08-10", "2026-08-17", "2026-08-24", "2026-08-31", "2026-09-07"], dates)

    def test_invalid_custom_weekdays_are_validation_errors(self):
        with self.assertRaises(main.AppError) as error:
            main.series_window_dates(self.series("CUSTOM", weekdays=["bad"]), date(2026, 8, 10), date(2026, 8, 20))
        self.assertEqual(422, error.exception.status_code)


class PublicDtoTests(unittest.TestCase):
    def test_child_dto_redacts_hash_and_exposes_setup_state(self):
        dto = main.public_child({"id": "child-a", "revision": 7, "passwordHash": "secret"})
        self.assertNotIn("passwordHash", dto)
        self.assertTrue(dto["passwordConfigured"])
        self.assertEqual(7, dto["revision"])
        self.assertEqual("ACTIVE", dto["accountStatus"])

    def test_child_without_password_has_pending_account_status(self):
        dto = main.public_child({"id": "child-a", "status": "ACTIVE", "passwordHash": None})
        self.assertEqual("PASSWORD_PENDING", dto["accountStatus"])


class CursorPaginationTests(unittest.TestCase):
    def test_cursor_page_is_stable_and_opaque(self):
        items = [{"id": f"item-{index}"} for index in range(5)]
        first = main.cursor_page(items, None, 2)
        self.assertEqual(["item-0", "item-1"], [item["id"] for item in first["items"]])
        self.assertNotIn("item-1", first["nextCursor"])
        second = main.cursor_page(items, first["nextCursor"], 2)
        self.assertEqual(["item-2", "item-3"], [item["id"] for item in second["items"]])

    def test_invalid_cursor_is_validation_error(self):
        with self.assertRaises(main.AppError) as error:
            main.cursor_page([{"id": "one"}], "not-a-cursor", 30)
        self.assertEqual(422, error.exception.status_code)


class ChatReceiptTests(unittest.TestCase):
    def test_delivery_status_advances_from_sent_to_read(self):
        message = {"id": "m1", "authorRole": "PARENT"}
        conversation = {
            "messages": [message, {"id": "m2", "authorRole": "CHILD"}],
            "read": {"PARENT": None, "CHILD": None},
            "delivered": {"PARENT": None, "CHILD": None},
        }
        self.assertEqual("SENT", main.message_delivery_status(conversation, message))
        conversation["delivered"]["CHILD"] = "m2"
        self.assertEqual("DELIVERED", main.message_delivery_status(conversation, message))
        conversation["read"]["CHILD"] = "m1"
        self.assertEqual("READ", main.message_delivery_status(conversation, message))


class AuthenticationHttpTests(unittest.TestCase):
    def setUp(self):
        main.storage.reset()

    def test_cookie_session_can_log_out_with_204(self):
        with TestClient(main.app) as client:
            registered = client.post("/api/auth/register", json={
                "parentName": "Тестовый взрослый",
                "email": "logout@example.test",
                "password": "Password12345",
                "householdName": "Тестовая семья",
                "childName": "Ребёнок",
                "childLogin": "logout-child",
                "timezone": "UTC",
                "privacyAccepted": True,
                "rememberDevice": True,
            })
            self.assertEqual(201, registered.status_code, registered.text)
            self.assertIn("ns_session", client.cookies)

            logged_out = client.post("/api/auth/logout")
            self.assertEqual(204, logged_out.status_code, logged_out.text)
            self.assertNotIn("ns_session", client.cookies)


if __name__ == "__main__":
    unittest.main()
