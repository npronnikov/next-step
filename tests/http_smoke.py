"""Small end-to-end smoke check for a locally running Next Step server."""

import json
import sys
import uuid
from datetime import date, timedelta
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from websockets.sync.client import connect


BASE = (sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8000").rstrip("/")


def request(path, method="GET", body=None, token=None, expected=200):
    headers = {"Content-Type": "application/json"}
    if method != "GET":
        headers["Idempotency-Key"] = f"smoke-{uuid.uuid4()}"
    if token:
        headers["Authorization"] = f"Bearer {token}"
    payload = json.dumps(body).encode() if body is not None else None
    try:
        with urlopen(Request(f"{BASE}/api{path}", data=payload, headers=headers, method=method), timeout=5) as response:
            status = response.status
            data = json.loads(response.read() or b"{}")
    except HTTPError as error:
        status = error.code
        data = json.loads(error.read() or b"{}")
    if status != expected:
        raise AssertionError(f"{method} {path}: expected {expected}, got {status}: {data}")
    return data


def main():
    credentials = request("/dev/demo-credentials")
    session = request("/auth/login", "POST", credentials["parent"])
    token = session["token"]
    child_session = request("/auth/child-login", "POST", credentials["child"])
    child_token = child_session["token"]
    children = request("/children", token=token)
    active_child_ids = [child["id"] for child in children if child["status"] == "ACTIVE"]
    child_id = child_session["child"]["id"]
    today = date.today().isoformat()

    created = request(
        "/assignments",
        "POST",
        {
            "childProfileId": child_id,
            "type": "GENERAL",
            "skillKey": "study",
            "title": "HTTP smoke",
            "details": "Проверка прямого изменения",
            "completionCriterion": "Сохранено",
            "dueDate": today,
            "priority": "NORMAL",
            "xpReward": 10,
            "starsReward": 1,
            "requiresApproval": True,
            "evidenceMode": "NONE",
            "recurrence": {"kind": "NONE"},
        },
        token,
        201,
    )

    request(
        f"/assignments/{created['id']}",
        "PATCH",
        {"dueTime": "99:99", "expectedRevision": created["revision"]},
        token,
        422,
    )

    ws_url = BASE.replace("http://", "ws://").replace("https://", "wss://") + "/ws"
    with connect(ws_url, additional_headers={"Cookie": f"ns_session={token}"}, open_timeout=5) as websocket:
        updated = request(
            f"/assignments/{created['id']}",
            "PATCH",
            {"title": "HTTP smoke updated", "expectedRevision": created["revision"]},
            token,
        )
        event = json.loads(websocket.recv(timeout=5))
        while event.get("type") == "connected":
            event = json.loads(websocket.recv(timeout=5))
        assert updated["title"] == "HTTP smoke updated"
        assert event["type"] == "ASSIGNMENT_UPDATED", event

    until = (date.today() + timedelta(days=40)).isoformat()
    recurring = request(
        "/assignments",
        "POST",
        {
            "childProfileId": child_id,
            "type": "GENERAL",
            "skillKey": "routine",
            "title": "Rolling series smoke",
            "details": "Проверка окна",
            "completionCriterion": "Готово",
            "dueDate": today,
            "priority": "NORMAL",
            "xpReward": 5,
            "starsReward": 1,
            "requiresApproval": True,
            "evidenceMode": "NONE",
            "recurrence": {"kind": "DAILY", "untilDate": until},
        },
        token,
        201,
    )
    series = request(f"/assignment-series?childId={child_id}", token=token)["items"]
    series_item = next(item for item in series if item["id"] == recurring["seriesId"])
    reconciled = request(
        f"/assignment-series/{series_item['id']}",
        "PATCH",
        {
            "recurrence": {"kind": "WEEKLY", "untilDate": until},
            "scope": "FUTURE",
            "expectedRevision": series_item["revision"],
        },
        token,
    )
    assert reconciled["changedCount"] > 0

    goal = request(
        f"/children/{child_id}/goals",
        "POST",
        {
            "skillKey": "study",
            "name": "Atomic goal",
            "description": "До изменения",
            "privateNote": "private",
            "ladderName": "Atomic ladder",
            "steps": [{"title": "Step one", "instruction": "Do it", "completionCriterion": "Done", "requiredRepetitions": 1, "suggestedXp": 10, "suggestedStars": 1}],
        },
        token,
        201,
    )
    request(
        f"/goals/{goal['id']}/ladder",
        "PUT",
        {"name": "Must roll back", "ladderName": "Atomic ladder", "steps": [{"title": "", "instruction": "Do it", "completionCriterion": "Done"}], "expectedRevision": goal["revision"]},
        token,
        422,
    )
    unchanged_goal = request(f"/goals/{goal['id']}", token=token)
    assert unchanged_goal["name"] == "Atomic goal"
    updated_goal = request(
        f"/goals/{goal['id']}/ladder",
        "PUT",
        {"name": "Atomic goal updated", "description": "После изменения", "privateNote": "new private", "ladderName": "Atomic ladder updated", "steps": unchanged_goal["steps"], "expectedRevision": unchanged_goal["revision"], "confirmProgressChange": True},
        token,
    )
    assert updated_goal["name"] == "Atomic goal updated"
    goal_page = request(f"/children/{child_id}/goals?limit=1", token=token)
    assert len(goal_page["items"]) == 1 and "nextCursor" in goal_page

    conversations = request("/conversations", token=token)
    conversation_id = next(item["id"] for item in conversations if item["childProfileId"] == child_id)
    first_message = request(
        f"/conversations/{conversation_id}/messages",
        "POST",
        {"text": "Receipt one", "fileIds": [], "clientMessageId": f"smoke-chat-{uuid.uuid4()}"},
        token,
        201,
    )
    assert first_message["deliveryStatus"] == "SENT"
    child_page = request(f"/conversations/{conversation_id}/messages?limit=100", token=child_token)
    delivered = next(item for item in child_page["items"] if item["id"] == first_message["id"])
    assert delivered["deliveryStatus"] == "DELIVERED"
    request(f"/conversations/{conversation_id}/read", "POST", {"lastReadMessageId": first_message["id"]}, child_token)
    read_events_before = request(f"/children/{child_id}/events?type=CHAT_READ_UPDATED&limit=100", token=child_token)["items"]
    request(f"/conversations/{conversation_id}/read", "POST", {"lastReadMessageId": first_message["id"]}, child_token)
    read_events_after = request(f"/children/{child_id}/events?type=CHAT_READ_UPDATED&limit=100", token=child_token)["items"]
    assert len(read_events_after) == len(read_events_before)
    parent_page = request(f"/conversations/{conversation_id}/messages?limit=100", token=token)
    read_message = next(item for item in parent_page["items"] if item["id"] == first_message["id"])
    assert read_message["deliveryStatus"] == "READ"
    second_message = request(
        f"/conversations/{conversation_id}/messages",
        "POST",
        {"text": "Receipt two", "fileIds": [], "clientMessageId": f"smoke-chat-{uuid.uuid4()}"},
        token,
        201,
    )
    reconnect_page = request(f"/conversations/{conversation_id}/messages?after={first_message['id']}&limit=100", token=child_token)
    assert any(item["id"] == second_message["id"] for item in reconnect_page["items"])

    for archive_id in active_child_ids[:-1]:
        request(f"/children/{archive_id}/archive", "POST", {"confirmation": True}, token)
    last_child_id = active_child_ids[-1]
    request(f"/children/{last_child_id}/archive", "POST", {"confirmation": True}, token, 409)
    request(
        f"/children/{last_child_id}/archive",
        "POST",
        {"confirmation": True, "confirmLastActive": True},
        token,
    )
    empty_bootstrap = request("/bootstrap", token=token)
    assert empty_bootstrap["child"] is None
    for restore_id in active_child_ids:
        request(f"/children/{restore_id}/restore", "POST", {}, token)

    print("HTTP/WebSocket smoke: OK")


if __name__ == "__main__":
    main()
