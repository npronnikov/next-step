from __future__ import annotations

import asyncio
import base64
import hashlib
import io
import json
import mimetypes
import os
import re
import secrets
import shutil
import sqlite3
import threading
import uuid
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable, Iterable, Literal
from zoneinfo import ZoneInfo

from argon2 import PasswordHasher
from argon2.exceptions import VerifyMismatchError
from fastapi import (
    Body,
    Cookie,
    Depends,
    FastAPI,
    File,
    Form,
    Header,
    Query,
    Request,
    Response,
    UploadFile,
    WebSocket,
    WebSocketDisconnect,
)
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from PIL import Image, ImageOps
import qrcode

ROOT = Path(__file__).resolve().parent
STATIC_DIR = ROOT / "static"
DB_PATH = Path(os.getenv("NEXT_STEP_DB", str(ROOT / "data" / "app.db")))
UPLOADS_DIR = Path(os.getenv("UPLOADS_DIR", str(ROOT / "uploads")))
TOKEN_PEPPER = os.getenv("TOKEN_PEPPER", "next-step-local-development-pepper")
WEB_ORIGIN = os.getenv("WEB_ORIGIN", "http://127.0.0.1:8000")
APP_ENV = os.getenv("APP_ENV", "development").lower()
DEMO_MODE = os.getenv("NEXT_STEP_DEMO_MODE", "0") == "1"
COOKIE_SECURE = os.getenv("COOKIE_SECURE", "1" if WEB_ORIGIN.startswith("https://") else "0") == "1"
MAX_FILE_BYTES = 10 * 1024 * 1024

if APP_ENV == "production" and TOKEN_PEPPER == "next-step-local-development-pepper":
    raise RuntimeError("TOKEN_PEPPER must be explicitly configured in production")

DB_PATH.parent.mkdir(parents=True, exist_ok=True)
UPLOADS_DIR.mkdir(parents=True, exist_ok=True)

PASSWORD_HASHER = PasswordHasher(time_cost=2, memory_cost=19456, parallelism=1)
SESSION_DAYS = 30
SHORT_SESSION_HOURS = 24

SKILL_DEFAULTS: list[dict[str, Any]] = [
    {"key": "food", "name": "Сад Еды", "shortName": "Еда", "description": "Спокойное исследование продуктов без давления.", "icon": "🌱", "color": "lime"},
    {"key": "study", "name": "Башня Учёбы", "shortName": "Учёба", "description": "Старт, удержание и завершение учебных действий.", "icon": "🏫", "color": "blue"},
    {"key": "courage", "name": "Тропа Смелости", "shortName": "Смелость", "description": "Небольшие добровольные шаги рядом со страхом.", "icon": "🛡️", "color": "orange"},
    {"key": "routine", "name": "Остров Рутины", "shortName": "Рутина", "description": "Переходы, время, бытовые цепочки и повторяемые планы.", "icon": "🧭", "color": "violet"},
    {"key": "social", "name": "Порт Общения", "shortName": "Общение", "description": "Просьбы, границы и понятные социальные фразы.", "icon": "⚓", "color": "amber"},
    {"key": "calm", "name": "Лес Спокойствия", "shortName": "Спокойствие", "description": "Распознавание нагрузки, пауза и саморегуляция.", "icon": "🍃", "color": "green"},
]
SKILL_KEYS = {item["key"] for item in SKILL_DEFAULTS}
CHARACTER_LEVEL_THRESHOLDS = [0, 100, 250, 450, 700, 1000, 1400, 1850, 2350, 2900]
ARTIFACT_SLOTS = ["HEAD", "BACK", "HAND", "AURA", "COMPANION", "BACKGROUND"]
ALLOWED_PURPOSES = {"ASSIGNMENT_EVIDENCE", "CHAT_ATTACHMENT", "RULE_VIOLATION_EVIDENCE", "GRAPHIC_ASSET"}


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def iso_now() -> str:
    return utc_now().isoformat().replace("+00:00", "Z")


def parse_iso(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None


def new_id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex[:16]}"


def normalize_email(value: str) -> str:
    return value.strip().lower()


def normalize_login(value: str) -> str:
    return value.strip().lower()


def token_hash(token: str) -> str:
    return hashlib.sha256((TOKEN_PEPPER + token).encode("utf-8")).hexdigest()


def character_level(xp: int) -> int:
    xp = max(0, int(xp))
    level = 1
    for idx, threshold in enumerate(CHARACTER_LEVEL_THRESHOLDS, start=1):
        if xp >= threshold:
            level = idx
    return min(level, 10)


def level_progress(xp: int) -> dict[str, Any]:
    level = character_level(xp)
    if level >= 10:
        return {"level": 10, "currentMin": 2900, "nextMin": None, "percent": 100}
    current_min = CHARACTER_LEVEL_THRESHOLDS[level - 1]
    next_min = CHARACTER_LEVEL_THRESHOLDS[level]
    percent = max(0, min(100, round((xp - current_min) / (next_min - current_min) * 100)))
    return {"level": level, "currentMin": current_min, "nextMin": next_min, "percent": percent}


def skill_level(completed_goals: int, thresholds: Iterable[int]) -> int:
    level = 0
    for threshold in thresholds:
        if completed_goals >= int(threshold):
            level += 1
    return min(level, 5)


def family_today(state: dict[str, Any], household_id: str, child_id: str | None = None) -> str:
    tz_name = state["households"].get(household_id, {}).get("timezone", "UTC")
    if child_id:
        tz_name = state["children"].get(child_id, {}).get("timezone") or tz_name
    try:
        tz = ZoneInfo(tz_name)
    except Exception:
        tz = timezone.utc
    return datetime.now(tz).date().isoformat()


class AppError(Exception):
    def __init__(
        self,
        status_code: int,
        code: str,
        message: str,
        field_errors: dict[str, str] | None = None,
    ) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.code = code
        self.message = message
        self.field_errors = field_errors or {}


def require(condition: bool, status: int, code: str, message: str, field: str | None = None) -> None:
    if not condition:
        raise AppError(status, code, message, {field: message} if field else None)


def trimmed(value: Any, field: str, min_len: int = 0, max_len: int | None = None, required: bool = False) -> str:
    text = "" if value is None else str(value).strip()
    if required and not text:
        raise AppError(422, "VALIDATION_ERROR", "Проверьте поля формы.", {field: "Заполните поле"})
    if text and len(text) < min_len:
        raise AppError(422, "VALIDATION_ERROR", "Проверьте поля формы.", {field: f"Минимум {min_len} символов"})
    if max_len is not None and len(text) > max_len:
        raise AppError(422, "VALIDATION_ERROR", "Проверьте поля формы.", {field: f"Максимум {max_len} символов"})
    return text


def int_range(value: Any, field: str, minimum: int, maximum: int) -> int:
    try:
        number = int(value)
    except (TypeError, ValueError):
        raise AppError(422, "VALIDATION_ERROR", "Проверьте поля формы.", {field: "Введите целое число"})
    if number < minimum or number > maximum:
        raise AppError(422, "VALIDATION_ERROR", "Проверьте поля формы.", {field: f"Допустимо от {minimum} до {maximum}"})
    return number


def valid_password(value: str, field: str = "password") -> str:
    if not (10 <= len(value) <= 128) or not re.search(r"[A-Za-zА-Яа-я]", value) or not re.search(r"\d", value):
        raise AppError(422, "VALIDATION_ERROR", "Проверьте поля формы.", {field: "10–128 символов, минимум одна буква и одна цифра"})
    return value


def valid_login(value: str, field: str = "login") -> str:
    normalized = normalize_login(value)
    if not re.fullmatch(r"[a-z0-9._-]{3,32}", normalized):
        raise AppError(422, "VALIDATION_ERROR", "Проверьте поля формы.", {field: "3–32 латинских символа, цифры, точка, _ или -"})
    return normalized


def valid_email(value: str, field: str = "email") -> str:
    normalized = normalize_email(value)
    if len(normalized) > 254 or not re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+", normalized):
        raise AppError(422, "VALIDATION_ERROR", "Проверьте поля формы.", {field: "Введите корректный email"})
    return normalized


def empty_state() -> dict[str, Any]:
    return {
        "version": 1,
        "counters": {"event": 0},
        "households": {},
        "parents": {},
        "children": {},
        "progress": {},
        "skills": {},
        "goals": {},
        "assignments": {},
        "series": {},
        "templates": {},
        "rules": {},
        "violations": {},
        "storeItems": {},
        "orders": {},
        "artifacts": {},
        "ownedArtifacts": {},
        "characters": {},
        "conversations": {},
        "transactions": [],
        "events": [],
        "achievements": {},
        "notifications": {},
        "files": {},
    }


class Storage:
    def __init__(self, path: Path) -> None:
        self.path = path
        self.lock = threading.RLock()
        self._initialize()

    def connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.path, check_same_thread=False, timeout=30)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA foreign_keys=ON")
        return conn

    def _initialize(self) -> None:
        with self.connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS app_state (
                    id INTEGER PRIMARY KEY CHECK (id = 1),
                    json TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS sessions (
                    token_hash TEXT PRIMARY KEY,
                    role TEXT NOT NULL,
                    parent_id TEXT,
                    child_id TEXT,
                    household_id TEXT NOT NULL,
                    device_name TEXT NOT NULL,
                    expires_at TEXT NOT NULL,
                    last_seen_at TEXT NOT NULL,
                    revoked_at TEXT,
                    created_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS password_tokens (
                    token_hash TEXT PRIMARY KEY,
                    child_id TEXT NOT NULL,
                    purpose TEXT NOT NULL,
                    expires_at TEXT NOT NULL,
                    used_at TEXT,
                    revoked_at TEXT,
                    created_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS processed_commands (
                    actor_scope TEXT NOT NULL,
                    command_key TEXT NOT NULL,
                    route TEXT NOT NULL,
                    status_code INTEGER NOT NULL,
                    response_json TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    PRIMARY KEY (actor_scope, command_key)
                );
                """
            )
            row = conn.execute("SELECT id FROM app_state WHERE id=1").fetchone()
            if not row:
                conn.execute(
                    "INSERT INTO app_state(id, json, updated_at) VALUES(1, ?, ?)",
                    (json.dumps(empty_state(), ensure_ascii=False), iso_now()),
                )

    def load(self) -> dict[str, Any]:
        with self.lock, self.connect() as conn:
            row = conn.execute("SELECT json FROM app_state WHERE id=1").fetchone()
            return json.loads(row["json"])

    @contextmanager
    def mutation(self, auto_broadcast: bool = True):
        with self.lock:
            conn = self.connect()
            committed_events: list[dict[str, Any]] = []
            try:
                conn.execute("BEGIN IMMEDIATE")
                row = conn.execute("SELECT json FROM app_state WHERE id=1").fetchone()
                state = json.loads(row["json"])
                event_count = len(state.get("events", []))
                yield state, conn
                committed_events = state.get("events", [])[event_count:]
                conn.execute(
                    "UPDATE app_state SET json=?, updated_at=? WHERE id=1",
                    (json.dumps(state, ensure_ascii=False, separators=(",", ":")), iso_now()),
                )
                conn.commit()
            except Exception:
                conn.rollback()
                raise
            finally:
                conn.close()
            if auto_broadcast and committed_events:
                try:
                    loop = asyncio.get_running_loop()
                except RuntimeError:
                    pass
                else:
                    loop.create_task(broadcast_events(committed_events))

    def reset(self) -> None:
        with self.lock, self.connect() as conn:
            conn.execute("DELETE FROM sessions")
            conn.execute("DELETE FROM password_tokens")
            conn.execute("DELETE FROM processed_commands")
            conn.execute(
                "UPDATE app_state SET json=?, updated_at=? WHERE id=1",
                (json.dumps(empty_state(), ensure_ascii=False), iso_now()),
            )


storage = Storage(DB_PATH)


@dataclass
class AuthContext:
    role: Literal["PARENT", "CHILD"]
    household_id: str
    parent_id: str | None = None
    child_id: str | None = None
    raw_token: str | None = None

    @property
    def actor_scope(self) -> str:
        return f"{self.role}:{self.parent_id or self.child_id}"


class ConnectionManager:
    def __init__(self) -> None:
        self.connections: dict[str, set[WebSocket]] = {}
        self.lock = asyncio.Lock()

    async def connect(self, household_id: str, websocket: WebSocket) -> None:
        await websocket.accept()
        async with self.lock:
            self.connections.setdefault(household_id, set()).add(websocket)

    async def disconnect(self, household_id: str, websocket: WebSocket) -> None:
        async with self.lock:
            bucket = self.connections.get(household_id)
            if bucket:
                bucket.discard(websocket)
                if not bucket:
                    self.connections.pop(household_id, None)

    async def broadcast(self, household_id: str, event: dict[str, Any]) -> None:
        async with self.lock:
            sockets = list(self.connections.get(household_id, set()))
        stale: list[WebSocket] = []
        for ws in sockets:
            try:
                await ws.send_json(event)
            except Exception:
                stale.append(ws)
        for ws in stale:
            await self.disconnect(household_id, ws)


manager = ConnectionManager()


def create_session(
    conn: sqlite3.Connection,
    role: str,
    household_id: str,
    parent_id: str | None = None,
    child_id: str | None = None,
    remember: bool = True,
    device_name: str = "Браузер",
) -> tuple[str, str]:
    raw = secrets.token_urlsafe(48)
    expires = utc_now() + (timedelta(days=SESSION_DAYS) if remember else timedelta(hours=SHORT_SESSION_HOURS))
    now = iso_now()
    conn.execute(
        """
        INSERT INTO sessions(token_hash, role, parent_id, child_id, household_id, device_name, expires_at, last_seen_at, revoked_at, created_at)
        VALUES(?,?,?,?,?,?,?,?,NULL,?)
        """,
        (token_hash(raw), role, parent_id, child_id, household_id, device_name[:60] or "Браузер", expires.isoformat(), now, now),
    )
    return raw, expires.isoformat()


def get_session_by_token(raw_token: str | None) -> sqlite3.Row | None:
    if not raw_token:
        return None
    with storage.connect() as conn:
        row = conn.execute("SELECT * FROM sessions WHERE token_hash=?", (token_hash(raw_token),)).fetchone()
        if not row or row["revoked_at"]:
            return None
        expires = parse_iso(row["expires_at"])
        if not expires or expires <= utc_now():
            return None
        last_seen = parse_iso(row["last_seen_at"])
        if not last_seen or (utc_now() - last_seen) > timedelta(minutes=5):
            conn.execute("UPDATE sessions SET last_seen_at=? WHERE token_hash=?", (iso_now(), row["token_hash"]))
        return row


async def current_auth(
    authorization: str | None = Header(default=None),
    ns_session: str | None = Cookie(default=None),
    token: str | None = Query(default=None),
) -> AuthContext:
    raw = None
    if authorization and authorization.lower().startswith("bearer "):
        raw = authorization.split(" ", 1)[1].strip()
    raw = raw or ns_session or token
    row = get_session_by_token(raw)
    if not row:
        raise AppError(401, "SESSION_INVALID", "Сессия недействительна. Войдите снова.")
    return AuthContext(
        role=row["role"],
        household_id=row["household_id"],
        parent_id=row["parent_id"],
        child_id=row["child_id"],
        raw_token=raw,
    )


def parent_only(auth: AuthContext = Depends(current_auth)) -> AuthContext:
    if auth.role != "PARENT":
        raise AppError(403, "FORBIDDEN", "Действие доступно только взрослому.")
    return auth


def child_only(auth: AuthContext = Depends(current_auth)) -> AuthContext:
    if auth.role != "CHILD":
        raise AppError(403, "FORBIDDEN", "Действие доступно только ребёнку.")
    return auth


def ensure_child_access(state: dict[str, Any], auth: AuthContext, child_id: str) -> dict[str, Any]:
    child = state["children"].get(child_id)
    if not child or child.get("householdId") != auth.household_id:
        raise AppError(404, "NOT_FOUND", "Объект не найден.")
    if auth.role == "CHILD" and auth.child_id != child_id:
        raise AppError(404, "NOT_FOUND", "Объект не найден.")
    return child


def ensure_parent_household(state: dict[str, Any], auth: AuthContext, household_id: str) -> None:
    if auth.role != "PARENT" or auth.household_id != household_id:
        raise AppError(404, "NOT_FOUND", "Объект не найден.")


def bump_revisions(state: dict[str, Any], household_id: str, child_id: str | None = None) -> int:
    household = state["households"].get(household_id)
    if household:
        household["revision"] = int(household.get("revision", 0)) + 1
    if child_id and child_id in state["progress"]:
        state["progress"][child_id]["revision"] = int(state["progress"][child_id].get("revision", 0)) + 1
        return state["progress"][child_id]["revision"]
    return int(household.get("revision", 0)) if household else 0


def add_event(
    state: dict[str, Any],
    household_id: str,
    event_type: str,
    child_id: str | None = None,
    payload: dict[str, Any] | None = None,
    actor_role: str | None = None,
) -> dict[str, Any]:
    state["counters"]["event"] = int(state["counters"].get("event", 0)) + 1
    revision = bump_revisions(state, household_id, child_id)
    event = {
        "eventId": state["counters"]["event"],
        "householdId": household_id,
        "childProfileId": child_id,
        "type": event_type,
        "revision": revision,
        "occurredAt": iso_now(),
        "payload": payload or {},
        "actorRole": actor_role,
    }
    state["events"].append(event)
    return event


def notify(
    state: dict[str, Any],
    recipient_key: str,
    event: dict[str, Any],
    title: str,
    body: str,
    target: str,
) -> None:
    bucket = state["notifications"].setdefault(recipient_key, [])
    unique_key = f"{event['eventId']}:{event['type']}"
    if any(n.get("uniqueKey") == unique_key for n in bucket):
        return
    bucket.append(
        {
            "id": new_id("notification"),
            "uniqueKey": unique_key,
            "type": event["type"],
            "title": title,
            "body": body,
            "target": target,
            "createdAt": event["occurredAt"],
            "readAt": None,
        }
    )


def command_key_or_error(value: str | None) -> str:
    if not value or not (8 <= len(value) <= 120):
        raise AppError(400, "IDEMPOTENCY_KEY_REQUIRED", "Для команды нужен Idempotency-Key длиной 8–120 символов.")
    return value


def encode_cursor(value: Any) -> str:
    raw = json.dumps({"v": value}, ensure_ascii=False, separators=(",", ":")).encode()
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")


def decode_cursor(value: str | None) -> Any:
    if not value:
        return None
    try:
        padded = value + "=" * (-len(value) % 4)
        return json.loads(base64.urlsafe_b64decode(padded.encode()))["v"]
    except Exception:
        raise AppError(422, "VALIDATION_ERROR", "Некорректный cursor.", {"cursor": "Обновите список"})


def cursor_page(
    items: list[dict[str, Any]],
    cursor: str | None,
    limit: int,
    key: str = "id",
) -> dict[str, Any]:
    marker = decode_cursor(cursor)
    start = 0
    if marker is not None:
        index = next((index for index, item in enumerate(items) if item.get(key) == marker), None)
        if index is None:
            raise AppError(422, "VALIDATION_ERROR", "Cursor устарел или не существует.", {"cursor": "Обновите список"})
        start = index + 1
    page = items[start : start + limit]
    has_more = start + len(page) < len(items)
    return {
        "items": page,
        "nextCursor": encode_cursor(page[-1].get(key)) if has_more and page else None,
    }


def run_command(
    auth: AuthContext,
    route: str,
    idempotency_key: str | None,
    handler: Callable[[dict[str, Any], sqlite3.Connection], tuple[int, dict[str, Any]]],
) -> tuple[int, dict[str, Any], list[dict[str, Any]]]:
    key = command_key_or_error(idempotency_key)
    with storage.mutation(auto_broadcast=False) as (state, conn):
        existing = conn.execute(
            "SELECT status_code, response_json FROM processed_commands WHERE actor_scope=? AND command_key=?",
            (auth.actor_scope, key),
        ).fetchone()
        if existing:
            return existing["status_code"], json.loads(existing["response_json"]), []
        before = len(state["events"])
        status, payload = handler(state, conn)
        conn.execute(
            "INSERT INTO processed_commands(actor_scope, command_key, route, status_code, response_json, created_at) VALUES(?,?,?,?,?,?)",
            (auth.actor_scope, key, route, status, json.dumps(payload, ensure_ascii=False), iso_now()),
        )
        events = state["events"][before:]
        return status, payload, events


async def broadcast_events(events: list[dict[str, Any]]) -> None:
    for event in events:
        await manager.broadcast(event["householdId"], event)


def session_response(state: dict[str, Any], auth: AuthContext, token: str, expires_at: str) -> dict[str, Any]:
    household = state["households"][auth.household_id]
    result: dict[str, Any] = {
        "token": token,
        "expiresAt": expires_at,
        "role": auth.role,
        "household": public_household(household),
    }
    if auth.role == "PARENT":
        result["parent"] = public_parent(state["parents"][auth.parent_id])
        result["children"] = [child_summary(state, cid) for cid in household["childIds"] if cid in state["children"]]
    else:
        result["child"] = public_child(state["children"][auth.child_id])
        result["progress"] = progress_dto(state, auth.child_id)
    return result


def public_household(item: dict[str, Any]) -> dict[str, Any]:
    return {k: item.get(k) for k in ("id", "name", "timezone", "revision", "createdAt", "updatedAt")}


def public_parent(item: dict[str, Any]) -> dict[str, Any]:
    return {k: item.get(k) for k in ("id", "displayName", "email", "status", "createdAt")}


def public_child(item: dict[str, Any]) -> dict[str, Any]:
    result = {k: item.get(k) for k in ("id", "displayName", "shortName", "login", "timezone", "dailyFocusLimit", "status", "revision", "createdAt", "lastSeenAt")}
    result["passwordConfigured"] = bool(item.get("passwordHash"))
    result["accountStatus"] = "ARCHIVED" if item.get("status") == "ARCHIVED" else ("ACTIVE" if item.get("passwordHash") else "PASSWORD_PENDING")
    return result


def progress_dto(state: dict[str, Any], child_id: str) -> dict[str, Any]:
    progress = state["progress"][child_id]
    return {
        **{k: progress.get(k) for k in ("xp", "stars", "currentStreak", "maxStreak", "revision")},
        **level_progress(int(progress.get("xp", 0))),
    }


def child_summary(state: dict[str, Any], child_id: str) -> dict[str, Any]:
    child = state["children"][child_id]
    progress = progress_dto(state, child_id)
    open_count = sum(
        1
        for item in state["assignments"].values()
        if item.get("childProfileId") == child_id and item.get("status") in {"OPEN", "RETURNED", "SUBMITTED", "DECLINED"}
    )
    return {**public_child(child), **progress, "openAssignments": open_count}


def make_skill_configs() -> dict[str, Any]:
    result: dict[str, Any] = {}
    for index, default in enumerate(SKILL_DEFAULTS):
        result[default["key"]] = {
            "key": default["key"],
            "displayName": default["name"],
            "shortName": default["shortName"],
            "description": default["description"],
            "icon": default["icon"],
            "color": default["color"],
            "order": index,
            "levelNames": ["Первый шаг", "Пробуем", "Уверенно", "Расширяем", "Свободно"],
            "thresholds": [1, 3, 5, 10, 20],
            "iconFileId": None,
            "mapBackgroundFileId": None,
            "revision": 1,
        }
    return result


def create_child_records(
    state: dict[str, Any],
    household_id: str,
    display_name: str,
    login: str,
    short_name: str = "",
    timezone_name: str | None = None,
    daily_focus_limit: int = 3,
    password: str | None = None,
) -> str:
    child_id = new_id("child")
    household = state["households"][household_id]
    child = {
        "id": child_id,
        "householdId": household_id,
        "displayName": display_name,
        "shortName": short_name,
        "login": login,
        "loginNormalized": normalize_login(login),
        "passwordHash": PASSWORD_HASHER.hash(password) if password else None,
        "timezone": timezone_name or household["timezone"],
        "dailyFocusLimit": daily_focus_limit,
        "status": "ACTIVE",
        "createdAt": iso_now(),
        "updatedAt": iso_now(),
        "lastSeenAt": None,
        "revision": 1,
    }
    state["children"][child_id] = child
    household["childIds"].append(child_id)
    state["progress"][child_id] = {
        "xp": 0,
        "stars": 0,
        "currentStreak": 0,
        "maxStreak": 0,
        "qualifiedDays": {},
        "graceUsed": {},
        "streakSettings": {
            "enabled": True,
            "minimumApprovedTasks": 1,
            "weekdays": [0, 1, 2, 3, 4, 5, 6],
            "graceDaysPerMonth": 0,
            "visibleToChild": True,
        },
        "revision": 1,
    }
    state["skills"][child_id] = make_skill_configs()
    state["achievements"][child_id] = []
    state["ownedArtifacts"][child_id] = []
    state["characters"][child_id] = {
        "childProfileId": child_id,
        "name": "Мурзала",
        "motto": "Не весь путь. Только следующий шаг ✨",
        "portraitFileId": None,
        "basePlaceholderKey": "murzala-front",
        "frameColor": "cyan",
        "equipped": {slot: None for slot in ARTIFACT_SLOTS},
        "revision": 1,
        "updatedAt": iso_now(),
    }
    conversation_id = new_id("conversation")
    state["conversations"][child_id] = {
        "id": conversation_id,
        "childProfileId": child_id,
        "householdId": household_id,
        "messages": [],
        "read": {"PARENT": None, "CHILD": None},
        "delivered": {"PARENT": None, "CHILD": None},
        "createdAt": iso_now(),
    }
    return child_id


def graphic_dto(state: dict[str, Any], file_id: str | None, fallback_url: str, alt: str) -> dict[str, Any]:
    if file_id and file_id in state["files"]:
        item = state["files"][file_id]
        if item.get("status") == "ATTACHED" and item.get("processingStatus") == "READY":
            return {
                "fileId": file_id,
                "source": "UPLOADED",
                "thumbnailUrl": f"/api/files/{file_id}/content?variant=thumbnail",
                "displayUrl": f"/api/files/{file_id}/content?variant=display",
                "width": item.get("width"),
                "height": item.get("height"),
                "alt": alt,
            }
    return {
        "fileId": None,
        "source": "SYSTEM_FALLBACK",
        "thumbnailUrl": fallback_url,
        "displayUrl": fallback_url,
        "width": None,
        "height": None,
        "alt": alt,
    }


def attach_file(state: dict[str, Any], file_id: str, household_id: str, owner_role: str, attached_to: str) -> dict[str, Any]:
    item = state["files"].get(file_id)
    if not item or item.get("householdId") != household_id:
        raise AppError(404, "NOT_FOUND", "Файл не найден.")
    if item.get("status") != "TEMPORARY":
        raise AppError(409, "FILE_ALREADY_ATTACHED", "Файл уже связан с другой сущностью.")
    if item.get("processingStatus") == "PROCESSING":
        raise AppError(409, "FILE_NOT_READY", "Файл ещё обрабатывается.")
    if item.get("processingStatus") == "FAILED":
        raise AppError(422, "IMAGE_PROCESSING_FAILED", "Изображение не обработано.")
    item["status"] = "ATTACHED"
    item["attachedTo"] = attached_to
    item["attachedAt"] = iso_now()
    return item


def orphan_file(state: dict[str, Any], file_id: str | None) -> None:
    if not file_id:
        return
    item = state["files"].get(file_id)
    if item and item.get("status") == "ATTACHED":
        item["status"] = "ORPHANED"
        item["orphanedAt"] = iso_now()
        item["attachedTo"] = None


def hashable_source(source_type: str, source_id: str) -> str:
    return f"{source_type}:{source_id}"


def find_transaction(state: dict[str, Any], tx_type: str, source_id: str) -> dict[str, Any] | None:
    return next((tx for tx in state["transactions"] if tx.get("type") == tx_type and tx.get("sourceId") == source_id), None)


def unlock_achievement(state: dict[str, Any], household_id: str, child_id: str, key: str, title: str) -> dict[str, Any] | None:
    bucket = state["achievements"].setdefault(child_id, [])
    if any(item["key"] == key for item in bucket):
        return None
    achievement = {"key": key, "title": title, "unlockedAt": iso_now()}
    bucket.append(achievement)
    event = add_event(state, household_id, "ACHIEVEMENT_UNLOCKED", child_id, achievement, "SYSTEM")
    notify(state, f"CHILD:{child_id}", event, "Новое достижение", title, "/child/path")
    return achievement


def maybe_unlock_progress_achievements(state: dict[str, Any], household_id: str, child_id: str) -> None:
    progress = state["progress"][child_id]
    approved_count = sum(
        1 for item in state["assignments"].values() if item.get("childProfileId") == child_id and item.get("status") == "APPROVED"
    )
    if approved_count >= 1:
        unlock_achievement(state, household_id, child_id, "FIRST_APPROVED_STEP", "Первый подтверждённый шаг")
    if progress["xp"] >= 100:
        unlock_achievement(state, household_id, child_id, "FIRST_100_XP", "Первые 100 XP")
    completed_goals = sum(1 for goal in state["goals"].values() if goal.get("childProfileId") == child_id and goal.get("status") == "COMPLETED")
    if completed_goals >= 5:
        unlock_achievement(state, household_id, child_id, "FIVE_GOALS", "Пять завершённых целей")


def auto_unequip_unavailable(state: dict[str, Any], child_id: str, new_level: int) -> list[str]:
    character = state["characters"][child_id]
    removed: list[str] = []
    for slot, artifact_id in list(character["equipped"].items()):
        artifact = state["artifacts"].get(artifact_id) if artifact_id else None
        if artifact and int(artifact.get("requiredLevel", 1)) > new_level:
            character["equipped"][slot] = None
            removed.append(artifact_id)
    if removed:
        character["revision"] = int(character.get("revision", 0)) + 1
        character["updatedAt"] = iso_now()
    return removed


def apply_progress_delta(
    state: dict[str, Any],
    household_id: str,
    child_id: str,
    tx_type: str,
    source_id: str,
    xp_delta: int,
    stars_delta: int,
) -> dict[str, Any]:
    existing = find_transaction(state, tx_type, source_id)
    if existing:
        return existing
    progress = state["progress"][child_id]
    before_xp = int(progress["xp"])
    before_stars = int(progress["stars"])
    actual_xp_delta = max(-before_xp, int(xp_delta))
    actual_stars_delta = max(-before_stars, int(stars_delta))
    old_level = character_level(before_xp)
    progress["xp"] = max(0, before_xp + actual_xp_delta)
    progress["stars"] = max(0, before_stars + actual_stars_delta)
    new_level = character_level(progress["xp"])
    tx = {
        "id": new_id("tx"),
        "childProfileId": child_id,
        "type": tx_type,
        "sourceId": source_id,
        "xpDelta": actual_xp_delta,
        "starsDelta": actual_stars_delta,
        "xpBefore": before_xp,
        "starsBefore": before_stars,
        "xpAfter": progress["xp"],
        "starsAfter": progress["stars"],
        "createdAt": iso_now(),
    }
    state["transactions"].append(tx)
    if old_level != new_level:
        removed = auto_unequip_unavailable(state, child_id, new_level)
        add_event(
            state,
            household_id,
            "CHARACTER_LEVEL_CHANGED",
            child_id,
            {"before": old_level, "after": new_level, "autoUnequipped": removed},
            "SYSTEM",
        )
    add_event(
        state,
        household_id,
        "PROGRESS_UPDATED",
        child_id,
        {"xp": progress["xp"], "stars": progress["stars"], "transactionId": tx["id"]},
        "SYSTEM",
    )
    maybe_unlock_progress_achievements(state, household_id, child_id)
    return tx


def goal_progress(state: dict[str, Any], goal: dict[str, Any]) -> dict[str, Any]:
    steps = sorted(goal.get("steps", []), key=lambda item: item["order"])
    progress_map = goal.setdefault("stepProgress", {})
    completed_steps = 0
    current_step_id: str | None = None
    step_dtos: list[dict[str, Any]] = []
    for step in steps:
        count = int(progress_map.get(step["id"], 0))
        complete = count >= int(step["requiredRepetitions"])
        if complete:
            completed_steps += 1
        elif current_step_id is None:
            current_step_id = step["id"]
        step_dtos.append({**step, "completedRepetitions": count, "isCompleted": complete})
    total = len(steps)
    return {
        "currentStepId": current_step_id,
        "completedSteps": completed_steps,
        "totalSteps": total,
        "progressPercent": round(completed_steps / total * 100) if total else 0,
        "status": goal.get("status"),
        "completedAt": goal.get("completedAt"),
        "revision": goal.get("revision", 1),
        "steps": step_dtos,
    }


def recompute_goal_and_skill(state: dict[str, Any], household_id: str, goal_id: str) -> None:
    goal = state["goals"][goal_id]
    child_id = goal["childProfileId"]
    before_status = goal.get("status")
    progress = goal_progress(state, goal)
    if progress["totalSteps"] > 0 and progress["completedSteps"] == progress["totalSteps"]:
        goal["status"] = "COMPLETED"
        goal["completedAt"] = goal.get("completedAt") or iso_now()
        if before_status != "COMPLETED":
            event = add_event(state, household_id, "GOAL_COMPLETED", child_id, {"goalId": goal_id, "name": goal["name"]}, "SYSTEM")
            notify(state, f"CHILD:{child_id}", event, "Цель завершена", goal["name"], f"/child/map/{goal['skillKey']}")
            unlock_achievement(state, household_id, child_id, f"FIRST_GOAL_{goal['skillKey']}", f"Первая цель: {state['skills'][child_id][goal['skillKey']]['shortName']}")
    elif goal.get("status") == "COMPLETED":
        goal["status"] = "ACTIVE"
        goal["completedAt"] = None
    skill = state["skills"][child_id][goal["skillKey"]]
    completed_count = sum(
        1
        for g in state["goals"].values()
        if g.get("childProfileId") == child_id and g.get("skillKey") == goal["skillKey"] and g.get("status") == "COMPLETED"
    )
    old_level = int(skill.get("currentLevel", 0))
    new_level = skill_level(completed_count, skill["thresholds"])
    skill["currentLevel"] = new_level
    skill["completedGoals"] = completed_count
    if new_level != old_level:
        add_event(
            state,
            household_id,
            "SKILL_LEVEL_CHANGED",
            child_id,
            {"skillKey": goal["skillKey"], "before": old_level, "after": new_level},
            "SYSTEM",
        )
        if new_level > 0:
            unlock_achievement(state, household_id, child_id, "FIRST_SKILL_LEVEL", "Первый уровень скилла")


def recompute_all_skills(state: dict[str, Any], child_id: str) -> None:
    for key, skill in state["skills"][child_id].items():
        completed_count = sum(
            1
            for goal in state["goals"].values()
            if goal.get("childProfileId") == child_id and goal.get("skillKey") == key and goal.get("status") == "COMPLETED"
        )
        skill["completedGoals"] = completed_count
        skill["currentLevel"] = skill_level(completed_count, skill["thresholds"])


def recompute_streak(state: dict[str, Any], child_id: str) -> None:
    progress = state["progress"][child_id]
    settings = progress["streakSettings"]
    if not settings.get("enabled", True):
        progress["currentStreak"] = 0
        return
    child = state["children"][child_id]
    try:
        tz = ZoneInfo(child.get("timezone") or "UTC")
    except Exception:
        tz = timezone.utc
    today = datetime.now(tz).date()
    weekdays = set(int(x) for x in settings.get("weekdays", list(range(7))))
    threshold = int(settings.get("minimumApprovedTasks", 1))
    approved_by_date: dict[str, int] = {}
    for assignment in state["assignments"].values():
        if assignment.get("childProfileId") != child_id or assignment.get("status") != "APPROVED":
            continue
        local_date = assignment.get("dueDate")
        approved_by_date[local_date] = approved_by_date.get(local_date, 0) + 1
    for local_date, count in approved_by_date.items():
        progress["qualifiedDays"][local_date] = count >= threshold
    current = 0
    day = today
    checked = 0
    grace_left_by_month: dict[str, int] = {}
    while checked < 366:
        checked += 1
        if day.weekday() not in weekdays:
            day -= timedelta(days=1)
            continue
        key = day.isoformat()
        if progress["qualifiedDays"].get(key, False):
            current += 1
        else:
            month = key[:7]
            if month not in grace_left_by_month:
                grace_left_by_month[month] = int(settings.get("graceDaysPerMonth", 0))
            if grace_left_by_month[month] > 0 and day < today:
                grace_left_by_month[month] -= 1
            elif day == today:
                pass
            else:
                break
        day -= timedelta(days=1)
    progress["currentStreak"] = current
    progress["maxStreak"] = max(int(progress.get("maxStreak", 0)), current)


def assignment_dto(state: dict[str, Any], item: dict[str, Any], include_private: bool = True) -> dict[str, Any]:
    result = dict(item)
    goal = state["goals"].get(item.get("goalId")) if item.get("goalId") else None
    skill = state["skills"].get(item["childProfileId"], {}).get(item.get("skillKey"))
    result["skill"] = {"key": item.get("skillKey"), "name": skill.get("shortName") if skill else item.get("skillKey"), "icon": skill.get("icon") if skill else "✨"}
    if goal:
        result["goal"] = {"id": goal["id"], "name": goal["name"], "ladderName": goal["ladderName"]}
        step = next((s for s in goal.get("steps", []) if s["id"] == item.get("ladderStepId")), None)
        if step:
            result["ladderStep"] = step
    if not include_private:
        result.pop("creatorParentId", None)
    return result


def skill_summary(state: dict[str, Any], child_id: str, key: str) -> dict[str, Any]:
    skill = state["skills"][child_id][key]
    completed = sum(
        1
        for goal in state["goals"].values()
        if goal.get("childProfileId") == child_id and goal.get("skillKey") == key and goal.get("status") == "COMPLETED"
    )
    active = sum(
        1
        for goal in state["goals"].values()
        if goal.get("childProfileId") == child_id and goal.get("skillKey") == key and goal.get("status") == "ACTIVE"
    )
    level = skill_level(completed, skill["thresholds"])
    next_threshold = skill["thresholds"][level] if level < 5 else None
    return {
        **skill,
        "currentLevel": level,
        "levelName": skill["levelNames"][level - 1] if level > 0 else "Начало пути",
        "completedGoals": completed,
        "activeGoals": active,
        "nextThreshold": next_threshold,
        "iconAsset": graphic_dto(state, skill.get("iconFileId"), "", skill["displayName"]),
        "mapBackgroundAsset": graphic_dto(state, skill.get("mapBackgroundFileId"), "", skill["displayName"]),
    }


def store_item_dto(state: dict[str, Any], item: dict[str, Any], child_id: str | None = None) -> dict[str, Any]:
    result = dict(item)
    result["image"] = graphic_dto(state, item.get("imageFileId"), "/assets/reward-placeholder.svg", item["title"])
    if child_id:
        progress = state["progress"][child_id]
        result["canAfford"] = progress["stars"] >= item["priceStars"]
        result["alreadyOrdered"] = any(
            o.get("childProfileId") == child_id and o.get("itemId") == item["id"] and o.get("status") == "REQUESTED"
            for o in state["orders"].values()
        )
    return result


def artifact_dto(state: dict[str, Any], item: dict[str, Any], child_id: str | None = None) -> dict[str, Any]:
    result = dict(item)
    result["image"] = graphic_dto(state, item.get("imageFileId"), "/assets/artifact-placeholder.svg", item["title"])
    if child_id:
        owned = item["id"] in state["ownedArtifacts"].get(child_id, [])
        level = character_level(state["progress"][child_id]["xp"])
        equipped_slot = next((slot for slot, aid in state["characters"][child_id]["equipped"].items() if aid == item["id"]), None)
        result.update({"owned": owned, "availableByLevel": level >= item["requiredLevel"], "equippedSlot": equipped_slot})
    return result


def character_dto(state: dict[str, Any], child_id: str) -> dict[str, Any]:
    character = state["characters"][child_id]
    progress = progress_dto(state, child_id)
    fallback_key = character.get("basePlaceholderKey", "murzala-front")
    fallback_url = "/assets/murzala-portrait.png" if fallback_key == "murzala-portrait" else "/assets/murzala-front.png"
    portrait = graphic_dto(state, character.get("portraitFileId"), fallback_url, character["name"])
    equipment = {
        slot: artifact_dto(state, state["artifacts"][aid], child_id) if aid and aid in state["artifacts"] else None
        for slot, aid in character["equipped"].items()
    }
    inventory = [artifact_dto(state, state["artifacts"][aid], child_id) for aid in state["ownedArtifacts"].get(child_id, []) if aid in state["artifacts"]]
    # Keep CharacterProfile.revision authoritative for character edits.  The
    # progress aggregate has its own revision, exposed separately so merging
    # the DTO cannot accidentally replace the character revision.
    return {
        **progress,
        **character,
        "progressRevision": progress.get("revision"),
        "portrait": portrait,
        "equipment": equipment,
        "inventory": inventory,
    }


def serialize_goal(state: dict[str, Any], goal: dict[str, Any], include_private: bool) -> dict[str, Any]:
    result = {**goal, "progress": goal_progress(state, goal)}
    if not include_private:
        result.pop("privateNote", None)
    return result


app = FastAPI(title="Следующий шаг", version="1.0.0")
allowed_origins = [WEB_ORIGIN]
if APP_ENV != "production":
    allowed_origins.extend(["http://localhost:8000", "http://127.0.0.1:8000"])
app.add_middleware(
    CORSMiddleware,
    allow_origins=list(dict.fromkeys(allowed_origins)),
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.middleware("http")
async def security_headers(request: Request, call_next: Callable[..., Any]) -> Response:
    request_id = request.headers.get("x-request-id") or uuid.uuid4().hex
    request.state.request_id = request_id
    response = await call_next(request)
    response.headers["X-Request-ID"] = request_id
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Referrer-Policy"] = "same-origin"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Content-Security-Policy"] = (
        "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
        "img-src 'self' data: blob:; connect-src 'self' ws: wss:; "
        "font-src 'self'; object-src 'none'; base-uri 'self'; frame-ancestors 'none'"
    )
    return response


@app.exception_handler(AppError)
async def app_error_handler(request: Request, exc: AppError) -> JSONResponse:
    return JSONResponse(
        status_code=exc.status_code,
        content={
            "statusCode": exc.status_code,
            "code": exc.code,
            "message": exc.message,
            "fieldErrors": exc.field_errors,
            "requestId": getattr(request.state, "request_id", None) or uuid.uuid4().hex,
        },
    )


@app.exception_handler(RequestValidationError)
async def validation_error_handler(request: Request, exc: RequestValidationError) -> JSONResponse:
    fields: dict[str, str] = {}
    for error in exc.errors():
        loc = error.get("loc", [])
        field = str(loc[-1]) if loc else "form"
        fields[field] = error.get("msg", "Некорректное значение")
    return JSONResponse(
        status_code=422,
        content={
            "statusCode": 422,
            "code": "VALIDATION_ERROR",
            "message": "Проверьте поля формы.",
            "fieldErrors": fields,
            "requestId": getattr(request.state, "request_id", None) or uuid.uuid4().hex,
        },
    )


@app.get("/api/health")
async def health() -> dict[str, Any]:
    state = storage.load()
    return {"ok": True, "version": state.get("version"), "time": iso_now()}


def seed_demo(force: bool = False) -> dict[str, str]:
    """Create a reproducible demo family without deleting existing non-demo data."""
    with storage.mutation() as (state, conn):
        existing_parent = next((p for p in state["parents"].values() if p.get("emailNormalized") == "demo@luna.local"), None)
        if existing_parent and not force:
            household_id = existing_parent["householdId"]
            first_child = state["households"][household_id]["childIds"][0]
            return {"parentId": existing_parent["id"], "householdId": household_id, "childId": first_child}
        if force and existing_parent:
            # Force is used only in tests/dev reset. A clean reset happens before it.
            pass

        household_id = new_id("household")
        parent_id = new_id("parent")
        now = iso_now()
        state["households"][household_id] = {
            "id": household_id,
            "name": "Лунный путь",
            "timezone": "Europe/Moscow",
            "parentIds": [parent_id],
            "childIds": [],
            "revision": 1,
            "createdAt": now,
            "updatedAt": now,
        }
        state["parents"][parent_id] = {
            "id": parent_id,
            "householdId": household_id,
            "displayName": "Анна",
            "email": "demo@luna.local",
            "emailNormalized": "demo@luna.local",
            "passwordHash": PASSWORD_HASHER.hash("Parent12345"),
            "status": "ACTIVE",
            "createdAt": now,
        }
        child_id = create_child_records(
            state,
            household_id,
            "Мурзала",
            "murzala",
            "Мурзала",
            "Europe/Moscow",
            3,
            "Child12345",
        )
        second_child_id = create_child_records(
            state,
            household_id,
            "Луна",
            "luna.demo",
            "Луна",
            "Europe/Moscow",
            3,
            "Child12345",
        )
        state["progress"][child_id].update({"xp": 460, "stars": 27, "currentStreak": 4, "maxStreak": 8})
        state["progress"][second_child_id].update({"xp": 120, "stars": 9, "currentStreak": 1, "maxStreak": 3})

        # Demo goals and ladders.
        demo_goals: list[dict[str, Any]] = [
            {
                "skillKey": "food",
                "name": "Начать есть курицу",
                "ladderName": "Лестница спокойного знакомства",
                "steps": [
                    ("Понюхать с выбранного расстояния", "Выбери удобное расстояние и спокойно понюхай.", "Остаюсь рядом и замечаю запах.", 3, 15, 1),
                    ("Коснуться упаковки", "Коснись упаковки или тарелки.", "Могу коснуться один раз.", 2, 15, 1),
                    ("Положить маленький кусочек рядом", "Пусть кусочек просто полежит рядом.", "Кусочек остаётся рядом одну минуту.", 2, 20, 2),
                    ("Коснуться губами", "Коснись губами и остановись.", "Сделан добровольный короткий контакт.", 2, 25, 2),
                    ("Попробовать крошечный кусочек", "Попробуй крошечный кусочек, если готово.", "Кусочек попробован без давления.", 3, 30, 3),
                ],
            },
            {
                "skillKey": "study",
                "name": "Спокойно начинать математику",
                "ladderName": "Лестница начала занятия",
                "steps": [
                    ("Открыть тетрадь", "Открой тетрадь на нужной странице.", "Тетрадь открыта.", 1, 10, 1),
                    ("Переписать первое условие", "Перепиши только первое условие.", "Первое условие записано.", 2, 15, 1),
                    ("Решить один пример", "Реши один пример и сделай паузу.", "Один пример завершён.", 2, 20, 2),
                ],
            },
            {
                "skillKey": "routine",
                "name": "Выходить на занятия вовремя",
                "ladderName": "Лестница выхода из дома",
                "steps": [
                    ("Найти время двери", "Запиши, во сколько нужно быть у двери.", "Время записано.", 1, 10, 1),
                    ("Собрать запас времени", "Добавь время на дорогу и небольшой запас.", "План содержит дорогу и запас.", 2, 15, 1),
                    ("Выйти по плану", "Попробуй начать выход по рассчитанному времени.", "Выход начат по плану.", 3, 20, 2),
                ],
            },
        ]
        goal_ids: dict[str, str] = {}
        for goal_data in demo_goals:
            goal_id = new_id("goal")
            steps = []
            for order, data in enumerate(goal_data["steps"]):
                title, instruction, criterion, repetitions, xp, stars = data
                steps.append(
                    {
                        "id": new_id("step"),
                        "order": order,
                        "title": title,
                        "instruction": instruction,
                        "completionCriterion": criterion,
                        "requiredRepetitions": repetitions,
                        "suggestedXp": xp,
                        "suggestedStars": stars,
                    }
                )
            state["goals"][goal_id] = {
                "id": goal_id,
                "childProfileId": child_id,
                "skillKey": goal_data["skillKey"],
                "name": goal_data["name"],
                "description": "Небольшие добровольные шаги без давления.",
                "privateNote": "Демонстрационная цель",
                "ladderName": goal_data["ladderName"],
                "steps": steps,
                "stepProgress": {},
                "status": "ACTIVE",
                "completedAt": None,
                "revision": 1,
                "createdAt": now,
                "updatedAt": now,
            }
            goal_ids[goal_data["skillKey"]] = goal_id

        food_goal = state["goals"][goal_ids["food"]]
        food_goal["stepProgress"][food_goal["steps"][0]["id"]] = 2
        study_goal = state["goals"][goal_ids["study"]]
        study_goal["stepProgress"][study_goal["steps"][0]["id"]] = 1

        today = family_today(state, household_id, child_id)
        assignments = [
            {
                "type": "LADDER",
                "skillKey": "food",
                "goalId": goal_ids["food"],
                "ladderStepId": food_goal["steps"][0]["id"],
                "title": "Понюхать с выбранного расстояния",
                "details": "Выбери расстояние, на котором спокойно, и задержись рядом на несколько секунд.",
                "completionCriterion": "Один спокойный контакт с запахом.",
                "dueTime": None,
                "estimateMinutes": 3,
                "priority": "HIGH",
                "xpReward": 10,
                "starsReward": 1,
                "requiresApproval": True,
                "evidenceMode": "OPTIONAL",
                "allowedEvidenceTypes": ["COMMENT", "PHOTO"],
                "status": "OPEN",
            },
            {
                "type": "LADDER",
                "skillKey": "routine",
                "goalId": goal_ids["routine"],
                "ladderStepId": state["goals"][goal_ids["routine"]]["steps"][0]["id"],
                "title": "Заполнить время события, дорогу, запас и время двери",
                "details": "Посчитай обратный план выхода на занятие.",
                "completionCriterion": "Время двери записано и понятно.",
                "dueTime": "17:00",
                "estimateMinutes": 5,
                "priority": "NORMAL",
                "xpReward": 10,
                "starsReward": 1,
                "requiresApproval": False,
                "evidenceMode": "NONE",
                "allowedEvidenceTypes": ["COMMENT"],
                "status": "OPEN",
            },
            {
                "type": "LADDER",
                "skillKey": "study",
                "goalId": goal_ids["study"],
                "ladderStepId": study_goal["steps"][1]["id"],
                "title": "Открыть тетрадь и переписать первое условие",
                "details": "Самый маленький запуск математики.",
                "completionCriterion": "Первое условие переписано.",
                "dueTime": None,
                "estimateMinutes": 7,
                "priority": "NORMAL",
                "xpReward": 10,
                "starsReward": 1,
                "requiresApproval": True,
                "evidenceMode": "OPTIONAL",
                "allowedEvidenceTypes": ["COMMENT", "PHOTO", "PDF"],
                "status": "SUBMITTED",
            },
        ]
        for assignment_data in assignments:
            assignment_id = new_id("assignment")
            item = {
                "id": assignment_id,
                "childProfileId": child_id,
                "creatorParentId": parent_id,
                "dueDate": today,
                "recurrence": {"kind": "NONE"},
                "seriesId": None,
                "submissionVersions": [],
                "declineReason": None,
                "returnReason": None,
                "approvedAt": None,
                "createdAt": now,
                "updatedAt": now,
                "revision": 1,
                **assignment_data,
            }
            if item["status"] == "SUBMITTED":
                item["submissionVersions"] = [
                    {
                        "version": 1,
                        "childComment": "Я открыла тетрадь и переписала условие.",
                        "fileIds": [],
                        "submittedAt": now,
                        "status": "PENDING",
                        "decisionComment": None,
                    }
                ]
            state["assignments"][assignment_id] = item

        # Rules.
        child_rule_id = new_id("rule")
        state["rules"][child_rule_id] = {
            "id": child_rule_id,
            "householdId": household_id,
            "childProfileId": child_id,
            "targetRole": "CHILD",
            "title": "Сначала пауза, потом бросаем предметы",
            "description": "Если становится слишком много, сначала говорим «нужна пауза» и отходим в безопасное место.",
            "criterion": "Предмет был брошен без попытки обозначить паузу.",
            "examples": "Можно сказать, показать карточку или написать взрослому.",
            "activeFrom": today,
            "activeUntil": None,
            "status": "ACTIVE",
            "xpPenalty": 20,
            "starsPenalty": 2,
            "resetStreak": False,
            "resetScope": "NONE",
            "targetGoalId": None,
            "targetSkillKey": None,
            "requiresEvidence": False,
            "xpCompensation": 0,
            "allowChildComment": True,
            "allowFiles": True,
            "revision": 1,
            "createdAt": now,
        }
        parent_rule_id = new_id("rule")
        state["rules"][parent_rule_id] = {
            "id": parent_rule_id,
            "householdId": household_id,
            "childProfileId": child_id,
            "targetRole": "PARENT",
            "title": "Взрослый предупреждает об изменении плана",
            "description": "Если план меняется, взрослый сообщает об этом заранее, когда это возможно.",
            "criterion": "План изменился, но ребёнку не сказали до момента перехода.",
            "examples": "Смена времени выхода, отмена привычного дела.",
            "activeFrom": today,
            "activeUntil": None,
            "status": "ACTIVE",
            "xpPenalty": 0,
            "starsPenalty": 0,
            "resetStreak": False,
            "resetScope": "NONE",
            "targetGoalId": None,
            "targetSkillKey": None,
            "requiresEvidence": False,
            "xpCompensation": 15,
            "allowChildComment": True,
            "allowFiles": True,
            "revision": 1,
            "createdAt": now,
        }

        # Real rewards.
        reward_seed = [
            ("Выбрать фильм на семейный вечер", "Ты выбираешь фильм для общего просмотра.", 12, "UNLIMITED", None),
            ("Дополнительные 20 минут игры", "Согласованное дополнительное игровое время.", 18, "LIMITED", 5),
            ("Любимый десерт", "Вместе выбираем и готовим десерт.", 25, "LIMITED", 3),
        ]
        for index, (title, description, price, stock_mode, stock_quantity) in enumerate(reward_seed):
            item_id = new_id("reward")
            state["storeItems"][item_id] = {
                "id": item_id,
                "householdId": household_id,
                "title": title,
                "description": description,
                "priceStars": price,
                "stockMode": stock_mode,
                "stockQuantity": stock_quantity,
                "imageFileId": None,
                "isVisible": True,
                "sortOrder": index * 10,
                "archivedAt": None,
                "revision": 1,
                "createdAt": now,
            }

        artifact_seed = [
            ("Лунный обруч", "Светящийся обруч для головы.", "HEAD", "RARE", 8, 1),
            ("Крылья спокойствия", "Лёгкие крылья за спиной.", "BACK", "EPIC", 15, 2),
            ("Искра смелости", "Маленькая светящаяся аура.", "AURA", "LEGENDARY", 22, 3),
            ("Звёздный спутник", "Компаньон, который путешествует рядом.", "COMPANION", "RARE", 12, 2),
        ]
        for index, (title, description, slot, rarity, price, required_level) in enumerate(artifact_seed):
            artifact_id = new_id("artifact")
            state["artifacts"][artifact_id] = {
                "id": artifact_id,
                "householdId": household_id,
                "title": title,
                "description": description,
                "slot": slot,
                "rarity": rarity,
                "priceStars": price,
                "requiredLevel": required_level,
                "imageFileId": None,
                "isVisible": True,
                "sortOrder": index * 10,
                "archivedAt": None,
                "disableEquippingForOwners": False,
                "revision": 1,
                "createdAt": now,
            }

        conversation = state["conversations"][child_id]
        conversation["messages"] = [
            {
                "id": new_id("message"),
                "conversationId": conversation["id"],
                "authorRole": "PARENT",
                "authorId": parent_id,
                "text": "Привет! Я добавила три маленьких шага на сегодня. Можно выбрать порядок.",
                "fileIds": [],
                "replyToMessageId": None,
                "clientMessageId": new_id("client"),
                "deletedAt": None,
                "hiddenAt": None,
                "hiddenReason": None,
                "createdAt": (utc_now() - timedelta(minutes=20)).isoformat(),
            },
            {
                "id": new_id("message"),
                "conversationId": conversation["id"],
                "authorRole": "CHILD",
                "authorId": child_id,
                "text": "Хорошо, сначала попробую Сад Еды 🌱",
                "fileIds": [],
                "replyToMessageId": None,
                "clientMessageId": new_id("client"),
                "deletedAt": None,
                "hiddenAt": None,
                "hiddenReason": None,
                "createdAt": (utc_now() - timedelta(minutes=12)).isoformat(),
            },
        ]
        recompute_all_skills(state, child_id)
        recompute_all_skills(state, second_child_id)
        add_event(state, household_id, "DEMO_SEEDED", child_id, {"parentId": parent_id}, "SYSTEM")
        return {"parentId": parent_id, "householdId": household_id, "childId": child_id}


@app.on_event("startup")
async def startup_seed() -> None:
    if DEMO_MODE:
        seed_demo()
    with storage.mutation() as (state, _):
        ensure_active_series_windows(state)


@app.post("/api/dev/reset-demo")
async def reset_demo(request: Request) -> dict[str, Any]:
    client_host = request.client.host if request.client else ""
    if not DEMO_MODE or os.getenv("NEXT_STEP_ALLOW_RESET", "0") != "1" or client_host not in {"127.0.0.1", "::1", "localhost"}:
        raise AppError(403, "FORBIDDEN", "Сброс демо отключён.")
    storage.reset()
    for child in UPLOADS_DIR.iterdir():
        if child.is_file():
            child.unlink(missing_ok=True)
        elif child.is_dir():
            shutil.rmtree(child, ignore_errors=True)
    ids = seed_demo(force=True)
    return {"ok": True, **ids}


# --- Authentication and household -------------------------------------------------

LOGIN_ATTEMPTS: dict[str, list[datetime]] = {}
RATE_LIMIT_BUCKETS: dict[str, list[datetime]] = {}


def check_rate_limit(key: str, limit: int = 5, window_minutes: int = 10) -> None:
    now = utc_now()
    bucket = [item for item in LOGIN_ATTEMPTS.get(key, []) if now - item < timedelta(minutes=window_minutes)]
    LOGIN_ATTEMPTS[key] = bucket
    if len(bucket) >= limit:
        raise AppError(429, "RATE_LIMITED", "Слишком много попыток. Попробуйте позже.")


def register_failed_attempt(key: str) -> None:
    LOGIN_ATTEMPTS.setdefault(key, []).append(utc_now())


def clear_attempts(key: str) -> None:
    LOGIN_ATTEMPTS.pop(key, None)


def consume_rate_limit(key: str, limit: int, window_minutes: int = 10) -> None:
    now = utc_now()
    bucket = [item for item in RATE_LIMIT_BUCKETS.get(key, []) if now - item < timedelta(minutes=window_minutes)]
    if len(bucket) >= limit:
        raise AppError(429, "RATE_LIMITED", "Слишком много запросов. Попробуйте позже.")
    bucket.append(now)
    RATE_LIMIT_BUCKETS[key] = bucket


def auth_json_response(payload: dict[str, Any], status_code: int = 200) -> JSONResponse:
    response = JSONResponse(payload, status_code=status_code)
    token = payload.get("token")
    if token:
        response.set_cookie(
            "ns_session",
            token,
            httponly=True,
            samesite="lax",
            secure=COOKIE_SECURE,
            max_age=max(1, int(((parse_iso(payload.get("expiresAt")) or utc_now()) - utc_now()).total_seconds())),
        )
    return response


@app.post("/api/auth/register")
async def register(request: Request, payload: dict[str, Any] = Body(...)) -> JSONResponse:
    consume_rate_limit(f"register:{request.client.host if request.client else 'unknown'}", 10, 60)
    parent_name = trimmed(payload.get("parentName"), "parentName", 1, 60, True)
    email = valid_email(str(payload.get("email", "")))
    password = valid_password(str(payload.get("password", "")))
    household_name = trimmed(payload.get("householdName"), "householdName", 1, 80, True)
    child_name = trimmed(payload.get("childName"), "childName", 1, 60, True)
    child_login = valid_login(str(payload.get("childLogin", "")), "childLogin")
    timezone_name = trimmed(payload.get("timezone"), "timezone", 1, 80, True)
    try:
        ZoneInfo(timezone_name)
    except Exception:
        raise AppError(422, "VALIDATION_ERROR", "Проверьте поля формы.", {"timezone": "Выберите корректный часовой пояс"})
    if payload.get("privacyAccepted") is not True:
        raise AppError(422, "VALIDATION_ERROR", "Проверьте поля формы.", {"privacyAccepted": "Нужно принять правила хранения"})
    remember = bool(payload.get("rememberDevice", True))
    with storage.mutation() as (state, conn):
        if any(parent.get("emailNormalized") == email for parent in state["parents"].values()):
            raise AppError(409, "EMAIL_ALREADY_USED", "Не удалось создать учётную запись с этими данными.")
        if any(child.get("loginNormalized") == child_login for child in state["children"].values()):
            raise AppError(409, "LOGIN_ALREADY_USED", "Этот логин уже занят.", {"childLogin": "Логин уже занят"})
        now = iso_now()
        household_id = new_id("household")
        parent_id = new_id("parent")
        state["households"][household_id] = {
            "id": household_id,
            "name": household_name,
            "timezone": timezone_name,
            "parentIds": [parent_id],
            "childIds": [],
            "revision": 1,
            "createdAt": now,
            "updatedAt": now,
        }
        state["parents"][parent_id] = {
            "id": parent_id,
            "householdId": household_id,
            "displayName": parent_name,
            "email": email,
            "emailNormalized": email,
            "passwordHash": PASSWORD_HASHER.hash(password),
            "status": "ACTIVE",
            "createdAt": now,
        }
        child_id = create_child_records(state, household_id, child_name, child_login, "", timezone_name, 3, None)
        event = add_event(state, household_id, "CHILD_CREATED", child_id, {"displayName": child_name}, "PARENT")
        notify(state, f"PARENT:{parent_id}", event, "Профиль ребёнка создан", child_name, "/parent/more")
        raw, expires_at = create_session(conn, "PARENT", household_id, parent_id=parent_id, remember=remember, device_name=request.headers.get("user-agent", "Браузер")[:60])
        auth = AuthContext("PARENT", household_id, parent_id=parent_id)
        result = session_response(state, auth, raw, expires_at)
    return auth_json_response(result, 201)


@app.post("/api/auth/login")
async def parent_login(request: Request, payload: dict[str, Any] = Body(...)) -> JSONResponse:
    email = normalize_email(str(payload.get("email", "")))
    password = str(payload.get("password", ""))
    key = f"parent:{request.client.host if request.client else 'unknown'}:{email}"
    check_rate_limit(key)
    with storage.mutation() as (state, conn):
        parent = next((p for p in state["parents"].values() if p.get("emailNormalized") == email and p.get("status") == "ACTIVE"), None)
        valid = False
        if parent:
            try:
                valid = PASSWORD_HASHER.verify(parent["passwordHash"], password)
            except VerifyMismatchError:
                valid = False
        if not valid or not parent:
            register_failed_attempt(key)
            raise AppError(401, "INVALID_CREDENTIALS", "Неверный email или пароль.")
        clear_attempts(key)
        raw, expires_at = create_session(
            conn,
            "PARENT",
            parent["householdId"],
            parent_id=parent["id"],
            remember=bool(payload.get("rememberDevice", True)),
            device_name=str(payload.get("deviceName") or request.headers.get("user-agent", "Браузер"))[:60],
        )
        auth = AuthContext("PARENT", parent["householdId"], parent_id=parent["id"])
        result = session_response(state, auth, raw, expires_at)
    return auth_json_response(result)


@app.post("/api/auth/child-login")
async def child_login(request: Request, payload: dict[str, Any] = Body(...)) -> JSONResponse:
    login = normalize_login(str(payload.get("login", "")))
    password = str(payload.get("password", ""))
    key = f"child:{request.client.host if request.client else 'unknown'}:{login}"
    check_rate_limit(key)
    with storage.mutation() as (state, conn):
        child = next((c for c in state["children"].values() if c.get("loginNormalized") == login and c.get("status") == "ACTIVE"), None)
        valid = False
        if child and child.get("passwordHash"):
            try:
                valid = PASSWORD_HASHER.verify(child["passwordHash"], password)
            except VerifyMismatchError:
                valid = False
        if not valid or not child:
            register_failed_attempt(key)
            raise AppError(401, "INVALID_CREDENTIALS", "Неверный логин или пароль.")
        clear_attempts(key)
        child["lastSeenAt"] = iso_now()
        raw, expires_at = create_session(
            conn,
            "CHILD",
            child["householdId"],
            child_id=child["id"],
            remember=bool(payload.get("rememberDevice", True)),
            device_name=str(payload.get("deviceName") or request.headers.get("user-agent", "Устройство ребёнка"))[:60],
        )
        auth = AuthContext("CHILD", child["householdId"], child_id=child["id"])
        result = session_response(state, auth, raw, expires_at)
    return auth_json_response(result)


@app.get("/api/auth/session")
async def auth_session(auth: AuthContext = Depends(current_auth)) -> dict[str, Any]:
    state = storage.load()
    if auth.role == "PARENT":
        parent = state["parents"].get(auth.parent_id)
        if not parent:
            raise AppError(401, "SESSION_INVALID", "Сессия недействительна.")
        return {
            "role": "PARENT",
            "parent": public_parent(parent),
            "household": public_household(state["households"][auth.household_id]),
            "children": [child_summary(state, cid) for cid in state["households"][auth.household_id]["childIds"]],
        }
    child = state["children"].get(auth.child_id)
    if not child:
        raise AppError(401, "SESSION_INVALID", "Сессия недействительна.")
    return {
        "role": "CHILD",
        "child": public_child(child),
        "household": public_household(state["households"][auth.household_id]),
        "progress": progress_dto(state, auth.child_id),
    }


@app.post("/api/auth/logout", status_code=204)
async def logout(response: Response, auth: AuthContext = Depends(current_auth)) -> Response:
    with storage.connect() as conn:
        conn.execute("UPDATE sessions SET revoked_at=? WHERE token_hash=?", (iso_now(), token_hash(auth.raw_token or "")))
    response.delete_cookie("ns_session")
    return response


@app.post("/api/auth/logout-all")
async def logout_all(payload: dict[str, Any] = Body(default={}), auth: AuthContext = Depends(parent_only)) -> dict[str, Any]:
    with storage.connect() as conn:
        if payload.get("keepCurrent"):
            cursor = conn.execute(
                "UPDATE sessions SET revoked_at=? WHERE parent_id=? AND token_hash<>? AND revoked_at IS NULL",
                (iso_now(), auth.parent_id, token_hash(auth.raw_token or "")),
            )
        else:
            cursor = conn.execute(
                "UPDATE sessions SET revoked_at=? WHERE parent_id=? AND revoked_at IS NULL",
                (iso_now(), auth.parent_id),
            )
    return {"revokedCount": cursor.rowcount}


@app.post("/api/auth/change-password", status_code=204)
async def change_parent_password(payload: dict[str, Any] = Body(...), auth: AuthContext = Depends(parent_only)) -> Response:
    current_password = str(payload.get("currentPassword", ""))
    new_password = valid_password(str(payload.get("newPassword", "")), "newPassword")
    with storage.mutation() as (state, conn):
        parent = state["parents"][auth.parent_id]
        try:
            valid = PASSWORD_HASHER.verify(parent["passwordHash"], current_password)
        except VerifyMismatchError:
            valid = False
        if not valid:
            raise AppError(401, "INVALID_CREDENTIALS", "Текущий пароль неверен.")
        parent["passwordHash"] = PASSWORD_HASHER.hash(new_password)
        conn.execute(
            "UPDATE sessions SET revoked_at=? WHERE parent_id=? AND token_hash<>? AND revoked_at IS NULL",
            (iso_now(), auth.parent_id, token_hash(auth.raw_token or "")),
        )
    return Response(status_code=204)


@app.post("/api/auth/change-child-password", status_code=204)
async def change_child_password(payload: dict[str, Any] = Body(...), auth: AuthContext = Depends(child_only)) -> Response:
    current_password = str(payload.get("currentPassword", ""))
    new_password = valid_password(str(payload.get("newPassword", "")), "newPassword")
    with storage.mutation() as (state, conn):
        child = state["children"][auth.child_id]
        try:
            valid = PASSWORD_HASHER.verify(child["passwordHash"], current_password)
        except VerifyMismatchError:
            valid = False
        if not valid:
            raise AppError(401, "INVALID_CREDENTIALS", "Текущий пароль неверен.")
        child["passwordHash"] = PASSWORD_HASHER.hash(new_password)
        conn.execute(
            "UPDATE sessions SET revoked_at=? WHERE child_id=? AND token_hash<>? AND revoked_at IS NULL",
            (iso_now(), auth.child_id, token_hash(auth.raw_token or "")),
        )
    return Response(status_code=204)


@app.post("/api/auth/child-password/setup")
async def child_password_setup(request: Request, payload: dict[str, Any] = Body(...)) -> JSONResponse:
    consume_rate_limit(f"password-setup:{request.client.host if request.client else 'unknown'}", 10, 30)
    raw_token = str(payload.get("token", ""))
    new_password = valid_password(str(payload.get("newPassword", "")), "newPassword")
    device_name = trimmed(payload.get("deviceName"), "deviceName", 1, 60, True)
    with storage.mutation() as (state, conn):
        row = conn.execute("SELECT * FROM password_tokens WHERE token_hash=?", (token_hash(raw_token),)).fetchone()
        if not row or row["used_at"] or row["revoked_at"]:
            raise AppError(400, "PASSWORD_LINK_INVALID", "Ссылка недействительна.")
        expires = parse_iso(row["expires_at"])
        if not expires or expires <= utc_now():
            raise AppError(400, "PASSWORD_LINK_EXPIRED", "Срок действия ссылки истёк.")
        child = state["children"].get(row["child_id"])
        if not child or child.get("status") != "ACTIVE":
            raise AppError(400, "PASSWORD_LINK_INVALID", "Ссылка недействительна.")
        child["passwordHash"] = PASSWORD_HASHER.hash(new_password)
        child["updatedAt"] = iso_now()
        conn.execute("UPDATE password_tokens SET used_at=? WHERE token_hash=?", (iso_now(), row["token_hash"]))
        conn.execute("UPDATE sessions SET revoked_at=? WHERE child_id=? AND revoked_at IS NULL", (iso_now(), child["id"]))
        raw, expires_at = create_session(
            conn,
            "CHILD",
            child["householdId"],
            child_id=child["id"],
            remember=True,
            device_name=device_name,
        )
        event = add_event(state, child["householdId"], "CHILD_PASSWORD_SET", child["id"], {}, "CHILD")
        for parent_id in state["households"][child["householdId"]]["parentIds"]:
            notify(state, f"PARENT:{parent_id}", event, "Пароль ребёнка установлен", child["displayName"], "/parent/more")
        auth = AuthContext("CHILD", child["householdId"], child_id=child["id"])
        result = session_response(state, auth, raw, expires_at)
    return auth_json_response(result)


@app.get("/api/household")
async def get_household(auth: AuthContext = Depends(parent_only)) -> dict[str, Any]:
    return public_household(storage.load()["households"][auth.household_id])


@app.patch("/api/household")
async def update_household(payload: dict[str, Any] = Body(...), auth: AuthContext = Depends(parent_only)) -> dict[str, Any]:
    with storage.mutation() as (state, conn):
        item = state["households"][auth.household_id]
        expected = payload.get("expectedRevision")
        if expected is not None and int(expected) != int(item.get("revision", 0)):
            raise AppError(409, "REVISION_CONFLICT", "Данные изменились на другом устройстве. Обновите страницу.")
        if "name" in payload:
            item["name"] = trimmed(payload.get("name"), "name", 1, 80, True)
        if "timezone" in payload:
            tz_name = trimmed(payload.get("timezone"), "timezone", 1, 80, True)
            try:
                ZoneInfo(tz_name)
            except Exception:
                raise AppError(422, "VALIDATION_ERROR", "Проверьте поля формы.", {"timezone": "Некорректная IANA-зона"})
            item["timezone"] = tz_name
        item["revision"] = int(item.get("revision", 0)) + 1
        item["updatedAt"] = iso_now()
        add_event(state, auth.household_id, "HOUSEHOLD_UPDATED", None, {}, "PARENT")
        return public_household(item)


@app.get("/api/children")
async def list_children(includeArchived: bool = Query(False), auth: AuthContext = Depends(parent_only)) -> list[dict[str, Any]]:
    state = storage.load()
    result = []
    for child_id in state["households"][auth.household_id]["childIds"]:
        child = state["children"].get(child_id)
        if child and (includeArchived or child.get("status") != "ARCHIVED"):
            result.append(child_summary(state, child_id))
    return result


@app.post("/api/children", status_code=201)
async def create_child(payload: dict[str, Any] = Body(...), auth: AuthContext = Depends(parent_only)) -> dict[str, Any]:
    display_name = trimmed(payload.get("displayName"), "displayName", 1, 60, True)
    short_name = trimmed(payload.get("shortName"), "shortName", 0, 30, False)
    login = valid_login(str(payload.get("login", "")))
    timezone_name = str(payload.get("timezone") or "")
    focus = int_range(payload.get("dailyFocusLimit", 3), "dailyFocusLimit", 1, 10)
    with storage.mutation() as (state, conn):
        if any(child.get("loginNormalized") == login for child in state["children"].values()):
            raise AppError(409, "LOGIN_ALREADY_USED", "Этот логин уже занят.", {"login": "Логин уже занят"})
        if timezone_name:
            try:
                ZoneInfo(timezone_name)
            except Exception:
                raise AppError(422, "VALIDATION_ERROR", "Проверьте поля формы.", {"timezone": "Некорректный часовой пояс"})
        child_id = create_child_records(state, auth.household_id, display_name, login, short_name, timezone_name or None, focus)
        event = add_event(state, auth.household_id, "CHILD_CREATED", child_id, {"displayName": display_name}, "PARENT")
        notify(state, f"PARENT:{auth.parent_id}", event, "Профиль создан", display_name, "/parent/more")
        return public_child(state["children"][child_id])


@app.get("/api/children/{child_id}")
async def get_child(child_id: str, auth: AuthContext = Depends(current_auth)) -> dict[str, Any]:
    state = storage.load()
    ensure_child_access(state, auth, child_id)
    return child_summary(state, child_id)


@app.patch("/api/children/{child_id}")
async def update_child(child_id: str, payload: dict[str, Any] = Body(...), auth: AuthContext = Depends(parent_only)) -> dict[str, Any]:
    with storage.mutation() as (state, conn):
        child = ensure_child_access(state, auth, child_id)
        expected = payload.get("expectedRevision")
        if expected is not None and int(expected) != int(child.get("revision", 0)):
            raise AppError(409, "REVISION_CONFLICT", "Данные изменились. Обновите страницу.")
        if "displayName" in payload:
            child["displayName"] = trimmed(payload.get("displayName"), "displayName", 1, 60, True)
        if "shortName" in payload:
            child["shortName"] = trimmed(payload.get("shortName"), "shortName", 0, 30, False)
        if "timezone" in payload:
            tz_name = trimmed(payload.get("timezone"), "timezone", 1, 80, True)
            try:
                ZoneInfo(tz_name)
            except Exception:
                raise AppError(422, "VALIDATION_ERROR", "Проверьте поля формы.", {"timezone": "Некорректный часовой пояс"})
            child["timezone"] = tz_name
        if "dailyFocusLimit" in payload:
            child["dailyFocusLimit"] = int_range(payload.get("dailyFocusLimit"), "dailyFocusLimit", 1, 10)
        child["revision"] = int(child.get("revision", 0)) + 1
        child["updatedAt"] = iso_now()
        add_event(state, auth.household_id, "CHILD_UPDATED", child_id, {}, "PARENT")
        return child_summary(state, child_id)


@app.post("/api/children/{child_id}/archive")
async def archive_child(
    child_id: str,
    payload: dict[str, Any] = Body(default={}),
    auth: AuthContext = Depends(parent_only),
) -> dict[str, Any]:
    if payload.get("confirmation") is not True:
        raise AppError(422, "VALIDATION_ERROR", "Подтвердите архивирование.", {"confirmation": "Нужно подтвердить"})
    with storage.mutation() as (state, conn):
        child = ensure_child_access(state, auth, child_id)
        active = [cid for cid in state["households"][auth.household_id]["childIds"] if state["children"][cid].get("status") == "ACTIVE"]
        if len(active) <= 1 and payload.get("confirmLastActive") is not True:
            raise AppError(
                409,
                "LAST_ACTIVE_CHILD",
                "Это последний активный профиль. Повторите действие с дополнительным подтверждением.",
            )
        child["status"] = "ARCHIVED"
        child["revision"] += 1
        for assignment in state["assignments"].values():
            if assignment.get("childProfileId") == child_id and assignment.get("status") in {"OPEN", "RETURNED", "DECLINED"}:
                assignment["status"] = "CANCELLED"
                assignment["updatedAt"] = iso_now()
        conn.execute("UPDATE sessions SET revoked_at=? WHERE child_id=? AND revoked_at IS NULL", (iso_now(), child_id))
        add_event(state, auth.household_id, "CHILD_ARCHIVED", child_id, {}, "PARENT")
        return public_child(child)


@app.post("/api/children/{child_id}/restore")
async def restore_child(child_id: str, auth: AuthContext = Depends(parent_only)) -> dict[str, Any]:
    with storage.mutation() as (state, conn):
        child = ensure_child_access(state, auth, child_id)
        if child.get("status") != "ARCHIVED":
            raise AppError(409, "INVALID_STATE_TRANSITION", "Профиль не находится в архиве.")
        child["status"] = "ACTIVE"
        child["revision"] += 1
        add_event(state, auth.household_id, "CHILD_RESTORED", child_id, {}, "PARENT")
        return public_child(child)


@app.post("/api/children/{child_id}/password-links", status_code=201)
async def create_password_link(
    request: Request,
    child_id: str,
    payload: dict[str, Any] = Body(default={}),
    auth: AuthContext = Depends(parent_only),
) -> dict[str, Any]:
    consume_rate_limit(f"password-link:{auth.parent_id}", 10, 30)
    purpose = payload.get("purpose", "PASSWORD_RESET")
    if purpose not in {"INITIAL_SETUP", "PASSWORD_RESET"}:
        raise AppError(422, "VALIDATION_ERROR", "Некорректное назначение ссылки.")
    with storage.mutation() as (state, conn):
        child = ensure_child_access(state, auth, child_id)
        conn.execute("UPDATE password_tokens SET revoked_at=? WHERE child_id=? AND used_at IS NULL AND revoked_at IS NULL", (iso_now(), child_id))
        raw = secrets.token_urlsafe(40)
        expires = utc_now() + timedelta(minutes=30)
        conn.execute(
            "INSERT INTO password_tokens(token_hash, child_id, purpose, expires_at, used_at, revoked_at, created_at) VALUES(?,?,?,?,NULL,NULL,?)",
            (token_hash(raw), child_id, purpose, expires.isoformat(), iso_now()),
        )
        base = str(request.base_url).rstrip("/")
        url = f"{base}/?setupToken={raw}"
        qr = qrcode.QRCode(box_size=5, border=2)
        qr.add_data(url)
        qr.make(fit=True)
        image = qr.make_image(fill_color="#09234c", back_color="white")
        buffer = io.BytesIO()
        image.save(buffer, format="PNG")
        qr_data = "data:image/png;base64," + base64.b64encode(buffer.getvalue()).decode("ascii")
        add_event(state, auth.household_id, "CHILD_PASSWORD_LINK_CREATED", child_id, {"purpose": purpose}, "PARENT")
        return {
            "child": public_child(child),
            "purpose": purpose,
            "url": url,
            "qrDataUrl": qr_data,
            "expiresAt": expires.isoformat(),
        }


@app.delete("/api/children/{child_id}/password-links")
async def revoke_password_links(child_id: str, auth: AuthContext = Depends(parent_only)) -> dict[str, Any]:
    state = storage.load()
    ensure_child_access(state, auth, child_id)
    with storage.connect() as conn:
        cursor = conn.execute(
            "UPDATE password_tokens SET revoked_at=? WHERE child_id=? AND used_at IS NULL AND revoked_at IS NULL",
            (iso_now(), child_id),
        )
    return {"revokedCount": cursor.rowcount}


@app.get("/api/children/{child_id}/devices")
async def child_devices(child_id: str, auth: AuthContext = Depends(parent_only)) -> list[dict[str, Any]]:
    state = storage.load()
    ensure_child_access(state, auth, child_id)
    with storage.connect() as conn:
        rows = conn.execute(
            "SELECT rowid AS id, device_name, expires_at, last_seen_at, revoked_at, created_at FROM sessions WHERE child_id=? ORDER BY created_at DESC",
            (child_id,),
        ).fetchall()
    return [dict(row) for row in rows]


@app.delete("/api/children/{child_id}/devices/{session_id}", status_code=204)
async def revoke_child_device(child_id: str, session_id: int, auth: AuthContext = Depends(parent_only)) -> Response:
    state = storage.load()
    ensure_child_access(state, auth, child_id)
    with storage.connect() as conn:
        cursor = conn.execute(
            "UPDATE sessions SET revoked_at=? WHERE rowid=? AND child_id=? AND revoked_at IS NULL",
            (iso_now(), session_id, child_id),
        )
    if cursor.rowcount == 0:
        raise AppError(404, "NOT_FOUND", "Устройство не найдено.")
    return Response(status_code=204)


# --- Bootstrap, skills, map and ladders -------------------------------------------

@app.get("/api/bootstrap")
async def bootstrap(activeChildId: str | None = Query(default=None), auth: AuthContext = Depends(current_auth)) -> dict[str, Any]:
    state = storage.load()
    household = state["households"][auth.household_id]
    notification_key = f"{auth.role}:{auth.parent_id or auth.child_id}"
    unread_notifications = sum(1 for item in state["notifications"].get(notification_key, []) if not item.get("readAt"))
    if auth.role == "PARENT":
        children = [child_summary(state, cid) for cid in household["childIds"] if state["children"].get(cid, {}).get("status") == "ACTIVE"]
        child_id = activeChildId if activeChildId and any(c["id"] == activeChildId for c in children) else (children[0]["id"] if children else None)
        if not child_id:
            return {
                "session": {"role": auth.role, "parentId": auth.parent_id, "childId": None},
                "role": auth.role,
                "household": public_household(household),
                "children": [],
                "child": None,
                "progress": {"xp": 0, "stars": 0, "level": 1, "percent": 0, "revision": 0},
                "assignments": [],
                "skills": [],
                "streak": {"current": 0, "max": 0, "settings": {}},
                "counts": {"pendingAssignments": 0, "pendingRuleRequests": 0, "pendingOrders": 0, "unreadChat": 0, "unreadNotifications": unread_notifications},
                "revision": int(household.get("revision", 0)),
                "serverTime": iso_now(),
            }
    else:
        child_id = auth.child_id
        children = []
    today = family_today(state, auth.household_id, child_id)
    assignments = [
        assignment_dto(state, item, auth.role == "PARENT")
        for item in state["assignments"].values()
        if item.get("childProfileId") == child_id and item.get("dueDate") == today
    ]
    assignments.sort(key=lambda item: (item.get("dueTime") or "99:99", {"HIGH": 0, "NORMAL": 1, "LOW": 2}.get(item.get("priority"), 1), item.get("createdAt")))
    pending = sum(1 for item in state["assignments"].values() if item.get("childProfileId") == child_id and item.get("status") == "SUBMITTED")
    pending_rules = sum(1 for item in state["violations"].values() if item.get("childProfileId") == child_id and item.get("status") == "PENDING")
    pending_orders = sum(1 for item in state["orders"].values() if item.get("childProfileId") == child_id and item.get("status") == "REQUESTED")
    conversation = state["conversations"][child_id]
    unread = conversation_unread_count(conversation, auth.role)
    return {
        "session": {"role": auth.role, "parentId": auth.parent_id, "childId": auth.child_id},
        "role": auth.role,
        "household": public_household(household),
        "children": children,
        "child": child_summary(state, child_id),
        "progress": progress_dto(state, child_id),
        "assignments": assignments,
        "skills": [skill_summary(state, child_id, key) for key in sorted(SKILL_KEYS, key=lambda key: state["skills"][child_id][key]["order"])],
        "streak": {
            "current": state["progress"][child_id]["currentStreak"],
            "max": state["progress"][child_id]["maxStreak"],
            "settings": state["progress"][child_id]["streakSettings"],
        },
        "counts": {"pendingAssignments": pending, "pendingRuleRequests": pending_rules, "pendingOrders": pending_orders, "unreadChat": unread, "unreadNotifications": unread_notifications},
        "revision": state["progress"][child_id]["revision"],
        "serverTime": iso_now(),
    }


@app.get("/api/children/{child_id}/skills")
async def list_skills(child_id: str, auth: AuthContext = Depends(current_auth)) -> list[dict[str, Any]]:
    state = storage.load()
    ensure_child_access(state, auth, child_id)
    return [skill_summary(state, child_id, key) for key in sorted(SKILL_KEYS, key=lambda k: state["skills"][child_id][k]["order"])]


@app.get("/api/children/{child_id}/skills/{skill_key}")
async def get_skill(child_id: str, skill_key: str, auth: AuthContext = Depends(current_auth)) -> dict[str, Any]:
    state = storage.load()
    ensure_child_access(state, auth, child_id)
    if skill_key not in state["skills"][child_id]:
        raise AppError(404, "NOT_FOUND", "Скилл не найден.")
    return skill_summary(state, child_id, skill_key)


@app.patch("/api/children/{child_id}/skills/{skill_key}")
async def update_skill(
    child_id: str,
    skill_key: str,
    payload: dict[str, Any] = Body(...),
    auth: AuthContext = Depends(parent_only),
) -> dict[str, Any]:
    with storage.mutation() as (state, conn):
        ensure_child_access(state, auth, child_id)
        skill = state["skills"][child_id].get(skill_key)
        if not skill:
            raise AppError(404, "NOT_FOUND", "Скилл не найден.")
        expected = payload.get("expectedRevision")
        if expected is not None and int(expected) != int(skill.get("revision", 0)):
            raise AppError(409, "REVISION_CONFLICT", "Настройки уже изменены на другом устройстве.")
        if "displayName" in payload:
            skill["displayName"] = trimmed(payload.get("displayName"), "displayName", 1, 40, True)
        if "shortName" in payload:
            skill["shortName"] = trimmed(payload.get("shortName"), "shortName", 1, 40, True)
        if "description" in payload:
            skill["description"] = trimmed(payload.get("description"), "description", 0, 300, False)
        if "color" in payload:
            require(payload["color"] in {"lime", "blue", "orange", "violet", "amber", "green", "cyan", "pink"}, 422, "VALIDATION_ERROR", "Выберите цвет из палитры.", "color")
            skill["color"] = payload["color"]
        if "order" in payload:
            skill["order"] = int_range(payload.get("order"), "order", 0, 99)
        if "levelNames" in payload:
            names = payload.get("levelNames") or []
            if len(names) != 5:
                raise AppError(422, "VALIDATION_ERROR", "Нужно ровно пять названий уровней.")
            skill["levelNames"] = [trimmed(name, f"levelNames.{index}", 1, 60, True) for index, name in enumerate(names)]
        if "thresholds" in payload:
            thresholds = [int_range(v, f"thresholds.{i}", 1, 999) for i, v in enumerate(payload.get("thresholds") or [])]
            if len(thresholds) != 5 or any(b <= a for a, b in zip(thresholds, thresholds[1:])):
                raise AppError(422, "VALIDATION_ERROR", "Пороги должны быть пятью строго возрастающими числами.", {"thresholds": "Введите пять возрастающих порогов"})
            old_level = skill_summary(state, child_id, skill_key)["currentLevel"]
            completed_count = skill_summary(state, child_id, skill_key)["completedGoals"]
            new_level = skill_level(completed_count, thresholds)
            if new_level < old_level and not payload.get("confirmLevelDecrease"):
                raise AppError(409, "LEVEL_DECREASE_CONFIRMATION_REQUIRED", "Новые пороги понизят текущий уровень. Подтвердите изменение.")
            skill["thresholds"] = thresholds
        if payload.get("iconFileId"):
            old = skill.get("iconFileId")
            attach_file(state, payload["iconFileId"], auth.household_id, "PARENT", f"skill:{child_id}:{skill_key}:icon")
            skill["iconFileId"] = payload["iconFileId"]
            orphan_file(state, old)
        if payload.get("mapBackgroundFileId"):
            old = skill.get("mapBackgroundFileId")
            attach_file(state, payload["mapBackgroundFileId"], auth.household_id, "PARENT", f"skill:{child_id}:{skill_key}:background")
            skill["mapBackgroundFileId"] = payload["mapBackgroundFileId"]
            orphan_file(state, old)
        if payload.get("removeIcon"):
            orphan_file(state, skill.get("iconFileId"))
            skill["iconFileId"] = None
        if payload.get("removeMapBackground"):
            orphan_file(state, skill.get("mapBackgroundFileId"))
            skill["mapBackgroundFileId"] = None
        skill["revision"] = int(skill.get("revision", 0)) + 1
        recompute_all_skills(state, child_id)
        add_event(state, auth.household_id, "SKILL_CONFIG_UPDATED", child_id, {"skillKey": skill_key}, "PARENT")
        return skill_summary(state, child_id, skill_key)


@app.post("/api/children/{child_id}/skills/{skill_key}/reset")
async def reset_skill(
    child_id: str,
    skill_key: str,
    payload: dict[str, Any] = Body(default={}),
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    auth: AuthContext = Depends(parent_only),
) -> JSONResponse:
    def handler(state: dict[str, Any], conn: sqlite3.Connection) -> tuple[int, dict[str, Any]]:
        ensure_child_access(state, auth, child_id)
        if payload.get("confirmation") is not True:
            raise AppError(422, "VALIDATION_ERROR", "Подтвердите сброс настроек.")
        current = state["skills"][child_id].get(skill_key)
        if not current:
            raise AppError(404, "NOT_FOUND", "Скилл не найден.")
        orphan_file(state, current.get("iconFileId"))
        orphan_file(state, current.get("mapBackgroundFileId"))
        default = next(item for item in SKILL_DEFAULTS if item["key"] == skill_key)
        replacement = make_skill_configs()[skill_key]
        replacement["revision"] = int(current.get("revision", 0)) + 1
        state["skills"][child_id][skill_key] = replacement
        recompute_all_skills(state, child_id)
        add_event(state, auth.household_id, "SKILL_CONFIG_UPDATED", child_id, {"skillKey": skill_key, "reset": True}, "PARENT")
        return 200, skill_summary(state, child_id, skill_key)

    status, result, events = run_command(auth, f"reset-skill:{child_id}:{skill_key}", idempotency_key, handler)
    await broadcast_events(events)
    return JSONResponse(result, status_code=status)


@app.get("/api/children/{child_id}/map")
async def get_map(child_id: str, auth: AuthContext = Depends(current_auth)) -> dict[str, Any]:
    state = storage.load()
    ensure_child_access(state, auth, child_id)
    zones = [skill_summary(state, child_id, key) for key in sorted(SKILL_KEYS, key=lambda k: state["skills"][child_id][k]["order"])]
    recommended = next((zone["key"] for zone in zones if zone["activeGoals"] > 0), zones[0]["key"] if zones else None)
    return {"childProfileId": child_id, "zones": zones, "recommendedSkillKey": recommended, "generatedAt": iso_now(), "revision": state["progress"][child_id]["revision"]}


@app.get("/api/children/{child_id}/skills/{skill_key}/progress")
async def skill_progress(child_id: str, skill_key: str, auth: AuthContext = Depends(current_auth)) -> dict[str, Any]:
    state = storage.load()
    ensure_child_access(state, auth, child_id)
    if skill_key not in state["skills"][child_id]:
        raise AppError(404, "NOT_FOUND", "Скилл не найден.")
    goals = [
        serialize_goal(state, goal, auth.role == "PARENT")
        for goal in state["goals"].values()
        if goal.get("childProfileId") == child_id and goal.get("skillKey") == skill_key
    ]
    return {
        "skill": skill_summary(state, child_id, skill_key),
        "activeGoals": [g for g in goals if g["status"] == "ACTIVE"],
        "completedGoals": [g for g in goals if g["status"] == "COMPLETED"],
        "archivedGoals": [g for g in goals if g["status"] == "ARCHIVED"],
        "generatedAt": iso_now(),
        "revision": state["progress"][child_id]["revision"],
    }


@app.get("/api/children/{child_id}/goals")
async def list_goals(
    child_id: str,
    skillKey: str | None = Query(default=None),
    status: str | None = Query(default=None),
    cursor: str | None = Query(default=None),
    limit: int = Query(default=30, ge=1, le=100),
    auth: AuthContext = Depends(current_auth),
) -> dict[str, Any]:
    state = storage.load()
    ensure_child_access(state, auth, child_id)
    result = []
    for goal in state["goals"].values():
        if goal.get("childProfileId") != child_id:
            continue
        if skillKey and goal.get("skillKey") != skillKey:
            continue
        if status and goal.get("status") != status:
            continue
        result.append(serialize_goal(state, goal, auth.role == "PARENT"))
    result.sort(key=lambda g: (g["status"], g["createdAt"], g["id"]), reverse=True)
    return cursor_page(result, cursor, limit)


@app.post("/api/children/{child_id}/goals", status_code=201)
async def create_goal(
    child_id: str,
    payload: dict[str, Any] = Body(...),
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    auth: AuthContext = Depends(parent_only),
) -> JSONResponse:
    def handler(state: dict[str, Any], conn: sqlite3.Connection) -> tuple[int, dict[str, Any]]:
        child = ensure_child_access(state, auth, child_id)
        if child.get("status") != "ACTIVE":
            raise AppError(409, "INVALID_STATE_TRANSITION", "Нельзя создать цель архивному ребёнку.")
        skill_key = str(payload.get("skillKey", ""))
        if skill_key not in SKILL_KEYS:
            raise AppError(422, "VALIDATION_ERROR", "Выберите скилл.", {"skillKey": "Некорректный скилл"})
        name = trimmed(payload.get("name"), "name", 1, 80, True)
        description = trimmed(payload.get("description"), "description", 0, 1000, False)
        private_note = trimmed(payload.get("privateNote"), "privateNote", 0, 1000, False)
        ladder_name = trimmed(payload.get("ladderName"), "ladderName", 1, 100, True)
        raw_steps = payload.get("steps") or []
        if not 1 <= len(raw_steps) <= 20:
            raise AppError(422, "VALIDATION_ERROR", "Лестница должна содержать от 1 до 20 ступеней.", {"steps": "Добавьте хотя бы одну ступень"})
        steps: list[dict[str, Any]] = []
        for index, raw in enumerate(raw_steps):
            steps.append(
                {
                    "id": new_id("step"),
                    "order": index,
                    "title": trimmed(raw.get("title"), f"steps.{index}.title", 1, 100, True),
                    "instruction": trimmed(raw.get("instruction"), f"steps.{index}.instruction", 1, 1000, True),
                    "completionCriterion": trimmed(raw.get("completionCriterion"), f"steps.{index}.completionCriterion", 1, 500, True),
                    "requiredRepetitions": int_range(raw.get("requiredRepetitions", 1), f"steps.{index}.requiredRepetitions", 1, 20),
                    "suggestedXp": int_range(raw.get("suggestedXp", 15), f"steps.{index}.suggestedXp", 1, 500),
                    "suggestedStars": int_range(raw.get("suggestedStars", 1), f"steps.{index}.suggestedStars", 1, 100),
                }
            )
        goal_id = new_id("goal")
        goal = {
            "id": goal_id,
            "childProfileId": child_id,
            "skillKey": skill_key,
            "name": name,
            "description": description,
            "privateNote": private_note,
            "ladderName": ladder_name,
            "steps": steps,
            "stepProgress": {},
            "status": "ACTIVE",
            "completedAt": None,
            "revision": 1,
            "createdAt": iso_now(),
            "updatedAt": iso_now(),
        }
        state["goals"][goal_id] = goal
        add_event(state, auth.household_id, "GOAL_CREATED", child_id, {"goalId": goal_id, "skillKey": skill_key}, "PARENT")
        return 201, serialize_goal(state, goal, True)

    status_code, result, events = run_command(auth, f"create-goal:{child_id}", idempotency_key, handler)
    await broadcast_events(events)
    return JSONResponse(result, status_code=status_code)


@app.get("/api/goals/{goal_id}")
async def get_goal(goal_id: str, auth: AuthContext = Depends(current_auth)) -> dict[str, Any]:
    state = storage.load()
    goal = state["goals"].get(goal_id)
    if not goal:
        raise AppError(404, "NOT_FOUND", "Цель не найдена.")
    ensure_child_access(state, auth, goal["childProfileId"])
    return serialize_goal(state, goal, auth.role == "PARENT")


@app.patch("/api/goals/{goal_id}")
async def update_goal(goal_id: str, payload: dict[str, Any] = Body(...), auth: AuthContext = Depends(parent_only)) -> dict[str, Any]:
    with storage.mutation() as (state, conn):
        goal = state["goals"].get(goal_id)
        if not goal:
            raise AppError(404, "NOT_FOUND", "Цель не найдена.")
        ensure_child_access(state, auth, goal["childProfileId"])
        expected = payload.get("expectedRevision")
        if expected is not None and int(expected) != int(goal.get("revision", 0)):
            raise AppError(409, "REVISION_CONFLICT", "Цель изменилась на другом устройстве.")
        for field, minimum, maximum in [("name", 1, 80), ("description", 0, 1000), ("privateNote", 0, 1000), ("ladderName", 1, 100)]:
            if field in payload:
                goal[field] = trimmed(payload.get(field), field, minimum, maximum, minimum > 0)
        goal["revision"] += 1
        goal["updatedAt"] = iso_now()
        add_event(state, auth.household_id, "GOAL_UPDATED", goal["childProfileId"], {"goalId": goal_id}, "PARENT")
        return serialize_goal(state, goal, True)


@app.put("/api/goals/{goal_id}/ladder")
async def update_ladder(
    goal_id: str,
    payload: dict[str, Any] = Body(...),
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    auth: AuthContext = Depends(parent_only),
) -> JSONResponse:
    def handler(state: dict[str, Any], conn: sqlite3.Connection) -> tuple[int, dict[str, Any]]:
        goal = state["goals"].get(goal_id)
        if not goal:
            raise AppError(404, "NOT_FOUND", "Цель не найдена.")
        ensure_child_access(state, auth, goal["childProfileId"])
        if goal.get("status") == "COMPLETED":
            raise AppError(409, "INVALID_STATE_TRANSITION", "Завершённую цель нельзя вернуть в работу обычным редактором.")
        expected = payload.get("expectedRevision")
        if expected is not None and int(expected) != int(goal.get("revision", 0)):
            raise AppError(409, "REVISION_CONFLICT", "Лестница изменилась на другом устройстве.")
        for field, minimum, maximum in [("name", 1, 80), ("description", 0, 1000), ("privateNote", 0, 1000)]:
            if field in payload:
                goal[field] = trimmed(payload.get(field), field, minimum, maximum, minimum > 0)
        raw_steps = payload.get("steps") or []
        if not 1 <= len(raw_steps) <= 20:
            raise AppError(422, "VALIDATION_ERROR", "Лестница должна содержать от 1 до 20 ступеней.")
        old_by_id = {s["id"]: s for s in goal["steps"]}
        progress = goal.get("stepProgress", {})
        completed_ids = {sid for sid, count in progress.items() if sid in old_by_id and int(count) >= int(old_by_id[sid]["requiredRepetitions"])}
        incoming_ids = {str(s.get("id")) for s in raw_steps if s.get("id")}
        missing_completed = completed_ids - incoming_ids
        if missing_completed:
            raise AppError(409, "INVALID_STATE_TRANSITION", "Нельзя удалить завершённую ступень.")
        steps: list[dict[str, Any]] = []
        completed_boundary = max((old_by_id[sid]["order"] for sid in completed_ids), default=-1)
        for index, raw in enumerate(raw_steps):
            step_id = str(raw.get("id") or new_id("step"))
            old = old_by_id.get(step_id)
            required = int_range(raw.get("requiredRepetitions", 1), f"steps.{index}.requiredRepetitions", 1, 20)
            if old and step_id in completed_ids and required > int(old["requiredRepetitions"]) and not payload.get("confirmProgressChange"):
                raise AppError(409, "PROGRESS_CHANGE_CONFIRMATION_REQUIRED", "Увеличение повторений завершённой ступени требует подтверждения.")
            if old and int(old["order"]) <= completed_boundary and index != int(old["order"]):
                raise AppError(409, "INVALID_STATE_TRANSITION", "Нельзя переставлять завершённые ступени.")
            steps.append(
                {
                    "id": step_id,
                    "order": index,
                    "title": trimmed(raw.get("title"), f"steps.{index}.title", 1, 100, True),
                    "instruction": trimmed(raw.get("instruction"), f"steps.{index}.instruction", 1, 1000, True),
                    "completionCriterion": trimmed(raw.get("completionCriterion"), f"steps.{index}.completionCriterion", 1, 500, True),
                    "requiredRepetitions": required,
                    "suggestedXp": int_range(raw.get("suggestedXp", 15), f"steps.{index}.suggestedXp", 1, 500),
                    "suggestedStars": int_range(raw.get("suggestedStars", 1), f"steps.{index}.suggestedStars", 1, 100),
                }
            )
        goal["steps"] = steps
        goal["ladderName"] = trimmed(payload.get("ladderName", goal["ladderName"]), "ladderName", 1, 100, True)
        goal["revision"] += 1
        goal["updatedAt"] = iso_now()
        recompute_goal_and_skill(state, auth.household_id, goal_id)
        add_event(state, auth.household_id, "GOAL_UPDATED", goal["childProfileId"], {"goalId": goal_id, "ladder": True}, "PARENT")
        return 200, serialize_goal(state, goal, True)

    status_code, result, events = run_command(auth, f"update-ladder:{goal_id}", idempotency_key, handler)
    await broadcast_events(events)
    return JSONResponse(result, status_code=status_code)


@app.post("/api/goals/{goal_id}/archive")
async def archive_goal(
    goal_id: str,
    payload: dict[str, Any] = Body(default={}),
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    auth: AuthContext = Depends(parent_only),
) -> JSONResponse:
    def handler(state: dict[str, Any], conn: sqlite3.Connection) -> tuple[int, dict[str, Any]]:
        goal = state["goals"].get(goal_id)
        if not goal:
            raise AppError(404, "NOT_FOUND", "Цель не найдена.")
        ensure_child_access(state, auth, goal["childProfileId"])
        if goal.get("status") == "COMPLETED":
            raise AppError(409, "INVALID_STATE_TRANSITION", "Завершённая цель уже закрыта.")
        goal["status"] = "ARCHIVED"
        goal["archiveReason"] = trimmed(payload.get("reason"), "reason", 0, 500, False)
        goal["revision"] += 1
        add_event(state, auth.household_id, "GOAL_ARCHIVED", goal["childProfileId"], {"goalId": goal_id}, "PARENT")
        return 200, serialize_goal(state, goal, True)

    status_code, result, events = run_command(auth, f"archive-goal:{goal_id}", idempotency_key, handler)
    await broadcast_events(events)
    return JSONResponse(result, status_code=status_code)


@app.post("/api/goals/{goal_id}/restore")
async def restore_goal(
    goal_id: str,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    auth: AuthContext = Depends(parent_only),
) -> JSONResponse:
    def handler(state: dict[str, Any], conn: sqlite3.Connection) -> tuple[int, dict[str, Any]]:
        goal = state["goals"].get(goal_id)
        if not goal:
            raise AppError(404, "NOT_FOUND", "Цель не найдена.")
        ensure_child_access(state, auth, goal["childProfileId"])
        if goal.get("status") != "ARCHIVED":
            raise AppError(409, "INVALID_STATE_TRANSITION", "Цель не в архиве.")
        goal["status"] = "ACTIVE"
        goal["revision"] += 1
        add_event(state, auth.household_id, "GOAL_RESTORED", goal["childProfileId"], {"goalId": goal_id}, "PARENT")
        return 200, serialize_goal(state, goal, True)

    status_code, result, events = run_command(auth, f"restore-goal:{goal_id}", idempotency_key, handler)
    await broadcast_events(events)
    return JSONResponse(result, status_code=status_code)


@app.get("/api/goals/{goal_id}/progress")
async def get_goal_progress(goal_id: str, auth: AuthContext = Depends(current_auth)) -> dict[str, Any]:
    state = storage.load()
    goal = state["goals"].get(goal_id)
    if not goal:
        raise AppError(404, "NOT_FOUND", "Цель не найдена.")
    ensure_child_access(state, auth, goal["childProfileId"])
    return goal_progress(state, goal)


# --- Assignments, submissions, recurrence and templates --------------------------

def recurrence_dates(start_date: str, recurrence: dict[str, Any] | None) -> list[str]:
    if not recurrence or recurrence.get("kind", "NONE") == "NONE":
        return [start_date]
    kind = recurrence.get("kind")
    try:
        start = date.fromisoformat(start_date)
        until = date.fromisoformat(recurrence.get("untilDate") or start_date)
    except ValueError:
        raise AppError(422, "VALIDATION_ERROR", "Некорректная дата повторения.")
    if until < start or (until - start).days > 366:
        raise AppError(422, "VALIDATION_ERROR", "Повторение должно завершаться в течение 366 дней.", {"untilDate": "Некорректная дата"})
    generated_until = min(until, start + timedelta(days=30))
    weekdays = {int(x) for x in recurrence.get("weekdays", [])}
    result: list[str] = []
    current = start
    while current <= generated_until:
        include = False
        if kind == "DAILY":
            include = True
        elif kind == "WEEKDAYS":
            include = current.weekday() < 5
        elif kind == "WEEKLY":
            include = current.weekday() == start.weekday()
        elif kind == "CUSTOM":
            include = current.weekday() in weekdays
        else:
            raise AppError(422, "VALIDATION_ERROR", "Некорректный вид повторения.")
        if include:
            result.append(current.isoformat())
        current += timedelta(days=1)
    if not result:
        raise AppError(422, "VALIDATION_ERROR", "Повторение не создаёт ни одной даты.")
    return result


def validate_assignment_input(state: dict[str, Any], auth: AuthContext, payload: dict[str, Any]) -> dict[str, Any]:
    child_id = str(payload.get("childProfileId", ""))
    child = ensure_child_access(state, auth, child_id)
    if child.get("status") != "ACTIVE":
        raise AppError(409, "INVALID_STATE_TRANSITION", "Нельзя создать задание архивному ребёнку.")
    assignment_type = payload.get("type", "GENERAL")
    if assignment_type not in {"GENERAL", "LADDER"}:
        raise AppError(422, "VALIDATION_ERROR", "Выберите тип задания.")
    skill_key = str(payload.get("skillKey", ""))
    if skill_key not in SKILL_KEYS:
        raise AppError(422, "VALIDATION_ERROR", "Выберите скилл.", {"skillKey": "Некорректный скилл"})
    goal_id = payload.get("goalId") or None
    step_id = payload.get("ladderStepId") or None
    requires_approval = bool(payload.get("requiresApproval", True))
    if assignment_type == "LADDER":
        goal = state["goals"].get(goal_id)
        if not goal or goal.get("childProfileId") != child_id or goal.get("skillKey") != skill_key or goal.get("status") != "ACTIVE":
            raise AppError(422, "VALIDATION_ERROR", "Выберите активную цель этого ребёнка и скилла.", {"goalId": "Некорректная цель"})
        step = next((s for s in goal["steps"] if s["id"] == step_id), None)
        if not step:
            raise AppError(422, "VALIDATION_ERROR", "Выберите ступень лестницы.", {"ladderStepId": "Некорректная ступень"})
        progress = goal_progress(state, goal)
        current_id = progress["currentStepId"]
        current_index = next((s["order"] for s in goal["steps"] if s["id"] == current_id), len(goal["steps"]))
        if step["order"] > current_index:
            raise AppError(409, "INVALID_STATE_TRANSITION", "Будущая ступень пока недоступна.")
        requires_approval = True
    else:
        goal_id = None
        step_id = None
    due_date = str(payload.get("dueDate", ""))
    try:
        date.fromisoformat(due_date)
    except ValueError:
        raise AppError(422, "VALIDATION_ERROR", "Выберите дату.", {"dueDate": "Некорректная дата"})
    due_time = payload.get("dueTime") or None
    if due_time and not re.fullmatch(r"(?:[01]\d|2[0-3]):[0-5]\d", str(due_time)):
        raise AppError(422, "VALIDATION_ERROR", "Введите время в формате ЧЧ:ММ.", {"dueTime": "Некорректное время"})
    evidence_mode = payload.get("evidenceMode", "NONE")
    if evidence_mode not in {"NONE", "OPTIONAL", "REQUIRED"}:
        raise AppError(422, "VALIDATION_ERROR", "Выберите требование к доказательству.")
    allowed = payload.get("allowedEvidenceTypes") or (["COMMENT"] if evidence_mode != "NONE" else [])
    allowed_set = {"COMMENT", "PHOTO", "PDF", "FILE", "AUDIO"}
    if any(item not in allowed_set for item in allowed):
        raise AppError(422, "VALIDATION_ERROR", "Некорректный тип доказательства.")
    if evidence_mode == "REQUIRED":
        requires_approval = True
        if not allowed:
            raise AppError(422, "VALIDATION_ERROR", "Выберите хотя бы один тип доказательства.")
    recurrence = payload.get("recurrence") or {"kind": "NONE"}
    dates = recurrence_dates(due_date, recurrence)
    result = {
        "childProfileId": child_id,
        "type": assignment_type,
        "skillKey": skill_key,
        "goalId": goal_id,
        "ladderStepId": step_id,
        "title": trimmed(payload.get("title"), "title", 1, 120, True),
        "details": trimmed(payload.get("details"), "details", 0, 1000, False),
        "completionCriterion": trimmed(payload.get("completionCriterion"), "completionCriterion", 1, 500, True),
        "dueDate": due_date,
        "dueTime": due_time,
        "estimateMinutes": int_range(payload.get("estimateMinutes"), "estimateMinutes", 1, 240) if payload.get("estimateMinutes") not in (None, "") else None,
        "priority": payload.get("priority", "NORMAL"),
        "xpReward": int_range(payload.get("xpReward"), "xpReward", 1, 500),
        "starsReward": int_range(payload.get("starsReward"), "starsReward", 1, 100),
        "requiresApproval": requires_approval,
        "evidenceMode": evidence_mode,
        "allowedEvidenceTypes": list(dict.fromkeys(allowed)),
        "recurrence": recurrence,
        "occurrenceDates": dates,
        "saveAsTemplate": bool(payload.get("saveAsTemplate")),
        "templateName": trimmed(payload.get("templateName"), "templateName", 1, 80, True) if payload.get("saveAsTemplate") else None,
    }
    if result["priority"] not in {"LOW", "NORMAL", "HIGH"}:
        raise AppError(422, "VALIDATION_ERROR", "Некорректный приоритет.")
    return result


def create_assignment_record(state: dict[str, Any], auth: AuthContext, data: dict[str, Any], due_date: str, series_id: str | None) -> dict[str, Any]:
    assignment_id = new_id("assignment")
    item = {
        "id": assignment_id,
        "childProfileId": data["childProfileId"],
        "creatorParentId": auth.parent_id,
        "type": data["type"],
        "skillKey": data["skillKey"],
        "goalId": data["goalId"],
        "ladderStepId": data["ladderStepId"],
        "title": data["title"],
        "details": data["details"],
        "completionCriterion": data["completionCriterion"],
        "dueDate": due_date,
        "dueTime": data["dueTime"],
        "estimateMinutes": data["estimateMinutes"],
        "priority": data["priority"],
        "xpReward": data["xpReward"],
        "starsReward": data["starsReward"],
        "requiresApproval": data["requiresApproval"],
        "evidenceMode": data["evidenceMode"],
        "allowedEvidenceTypes": data["allowedEvidenceTypes"],
        "recurrence": data["recurrence"],
        "seriesId": series_id,
        "status": "OPEN",
        "submissionVersions": [],
        "declineReason": None,
        "returnReason": None,
        "approvedAt": None,
        "createdAt": iso_now(),
        "updatedAt": iso_now(),
        "revision": 1,
    }
    state["assignments"][assignment_id] = item
    return item


def series_window_dates(series: dict[str, Any], window_start: date, window_end: date) -> list[str]:
    template = series["template"]
    recurrence = series.get("recurrence") or template.get("recurrence") or {"kind": "NONE"}
    kind = recurrence.get("kind", "NONE")
    if kind not in {"NONE", "DAILY", "WEEKDAYS", "WEEKLY", "CUSTOM"}:
        raise AppError(422, "VALIDATION_ERROR", "Некорректный вид повторения.")
    try:
        anchor = date.fromisoformat(str(template["dueDate"]))
        until = date.fromisoformat(str(recurrence.get("untilDate") or template["dueDate"]))
    except (KeyError, ValueError):
        raise AppError(422, "VALIDATION_ERROR", "Некорректная дата повторения.")
    if until < anchor or (until - anchor).days > 366:
        raise AppError(422, "VALIDATION_ERROR", "Повторение должно завершаться в течение 366 дней.")
    try:
        weekdays = {int(value) for value in recurrence.get("weekdays", [])}
    except (TypeError, ValueError):
        raise AppError(422, "VALIDATION_ERROR", "Некорректный день недели.")
    if kind == "CUSTOM" and not weekdays:
        raise AppError(422, "VALIDATION_ERROR", "Выберите хотя бы один день недели.")
    if any(value < 0 or value > 6 for value in weekdays):
        raise AppError(422, "VALIDATION_ERROR", "Некорректный день недели.")

    start = max(anchor, window_start)
    end = min(until, window_end)
    result: list[str] = []
    current = start
    while current <= end:
        include = (
            (kind == "NONE" and current == anchor)
            or kind == "DAILY"
            or (kind == "WEEKDAYS" and current.weekday() < 5)
            or (kind == "WEEKLY" and (current - anchor).days % 7 == 0)
            or (kind == "CUSTOM" and current.weekday() in weekdays)
        )
        if include:
            result.append(current.isoformat())
        current += timedelta(days=1)
    return result


def ensure_active_series_windows(state: dict[str, Any]) -> int:
    created_count = 0
    for series in state["series"].values():
        if series.get("status") != "ACTIVE":
            continue
        child_id = series["childProfileId"]
        today = date.fromisoformat(family_today(state, series["householdId"], child_id))
        dates = series_window_dates(series, today, today + timedelta(days=30))
        existing_dates = {
            item.get("dueDate")
            for item in state["assignments"].values()
            if item.get("seriesId") == series["id"]
        }
        parent_id = series.get("creatorParentId") or next(
            (item.get("creatorParentId") for item in state["assignments"].values() if item.get("seriesId") == series["id"] and item.get("creatorParentId")),
            None,
        )
        series_auth = AuthContext("PARENT", series["householdId"], parent_id=parent_id)
        for due_date in dates:
            if due_date in existing_dates:
                continue
            item = create_assignment_record(state, series_auth, series["template"], due_date, series["id"])
            event = add_event(state, series["householdId"], "ASSIGNMENT_CREATED", child_id, {"assignmentId": item["id"], "title": item["title"]}, "SYSTEM")
            notify(state, f"CHILD:{child_id}", event, "Новое повторяющееся задание", item["title"], f"/child/today/{item['id']}")
            created_count += 1
    return created_count


@app.get("/api/assignments")
async def list_assignments(
    childId: str | None = Query(default=None),
    dateFrom: str | None = Query(default=None),
    dateTo: str | None = Query(default=None),
    status: str | None = Query(default=None),
    skillKey: str | None = Query(default=None),
    type: str | None = Query(default=None),
    cursor: str | None = Query(default=None),
    limit: int = Query(default=30, ge=1, le=100),
    auth: AuthContext = Depends(current_auth),
) -> dict[str, Any]:
    with storage.mutation() as (series_state, _):
        ensure_active_series_windows(series_state)
    state = storage.load()
    child_id = auth.child_id if auth.role == "CHILD" else childId
    if not child_id:
        raise AppError(422, "VALIDATION_ERROR", "Выберите ребёнка.")
    ensure_child_access(state, auth, child_id)
    result = []
    statuses = set(status.split(",")) if status else None
    for item in state["assignments"].values():
        if item.get("childProfileId") != child_id:
            continue
        if dateFrom and item.get("dueDate") < dateFrom:
            continue
        if dateTo and item.get("dueDate") > dateTo:
            continue
        if statuses and item.get("status") not in statuses:
            continue
        if skillKey and item.get("skillKey") != skillKey:
            continue
        if type and item.get("type") != type:
            continue
        result.append(assignment_dto(state, item, auth.role == "PARENT"))
    status_order = {"OPEN": 0, "RETURNED": 0, "SUBMITTED": 1, "APPROVED": 2, "DECLINED": 3, "SKIPPED": 4, "CANCELLED": 5}
    result.sort(key=lambda item: (item.get("dueDate"), item.get("dueTime") or "99:99", status_order.get(item.get("status"), 9), item.get("createdAt"), item.get("id")))
    return cursor_page(result, cursor, limit)


@app.post("/api/assignments", status_code=201)
async def create_assignment(
    payload: dict[str, Any] = Body(...),
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    auth: AuthContext = Depends(parent_only),
) -> JSONResponse:
    def handler(state: dict[str, Any], conn: sqlite3.Connection) -> tuple[int, dict[str, Any]]:
        data = validate_assignment_input(state, auth, payload)
        series_id: str | None = None
        if len(data["occurrenceDates"]) > 1 or data["recurrence"].get("kind") != "NONE":
            series_id = new_id("series")
            state["series"][series_id] = {
                "id": series_id,
                "householdId": auth.household_id,
                "childProfileId": data["childProfileId"],
                "creatorParentId": auth.parent_id,
                "template": {k: v for k, v in data.items() if k not in {"occurrenceDates", "saveAsTemplate", "templateName"}},
                "recurrence": data["recurrence"],
                "status": "ACTIVE",
                "revision": 1,
                "createdAt": iso_now(),
            }
        created: list[dict[str, Any]] = []
        for due_date in data["occurrenceDates"]:
            if series_id and any(a.get("seriesId") == series_id and a.get("dueDate") == due_date for a in state["assignments"].values()):
                continue
            created.append(create_assignment_record(state, auth, data, due_date, series_id))
        if data["saveAsTemplate"]:
            template_id = new_id("template")
            state["templates"][template_id] = {
                "id": template_id,
                "householdId": auth.household_id,
                "childProfileId": data["childProfileId"] if data["type"] == "LADDER" else payload.get("templateChildId"),
                "name": data["templateName"],
                "fields": {k: v for k, v in data.items() if k not in {"dueDate", "occurrenceDates", "saveAsTemplate", "templateName"}},
                "archivedAt": None,
                "revision": 1,
                "createdAt": iso_now(),
            }
        for item in created:
            event = add_event(state, auth.household_id, "ASSIGNMENT_CREATED", item["childProfileId"], {"assignmentId": item["id"], "title": item["title"]}, "PARENT")
            notify(state, f"CHILD:{item['childProfileId']}", event, "Новое задание", item["title"], f"/child/today/{item['id']}")
        if series_id:
            return 201, {"seriesId": series_id, "createdCount": len(created), "assignments": [assignment_dto(state, item) for item in created]}
        return 201, assignment_dto(state, created[0])

    status_code, result, events = run_command(auth, "create-assignment", idempotency_key, handler)
    await broadcast_events(events)
    return JSONResponse(result, status_code=status_code)


@app.get("/api/assignments/{assignment_id}")
async def get_assignment(assignment_id: str, auth: AuthContext = Depends(current_auth)) -> dict[str, Any]:
    state = storage.load()
    item = state["assignments"].get(assignment_id)
    if not item:
        raise AppError(404, "NOT_FOUND", "Задание не найдено.")
    ensure_child_access(state, auth, item["childProfileId"])
    return assignment_dto(state, item, auth.role == "PARENT")


@app.patch("/api/assignments/{assignment_id}")
async def update_assignment(
    assignment_id: str,
    payload: dict[str, Any] = Body(...),
    auth: AuthContext = Depends(parent_only),
) -> dict[str, Any]:
    with storage.mutation() as (state, conn):
        item = state["assignments"].get(assignment_id)
        if not item:
            raise AppError(404, "NOT_FOUND", "Задание не найдено.")
        ensure_child_access(state, auth, item["childProfileId"])
        if item["status"] not in {"OPEN", "RETURNED", "DECLINED"}:
            raise AppError(409, "INVALID_STATE_TRANSITION", "Это задание уже нельзя редактировать.")
        expected = payload.get("expectedRevision")
        if expected is not None and int(expected) != int(item.get("revision", 0)):
            raise AppError(409, "REVISION_CONFLICT", "Задание изменилось на другом устройстве.")
        for field, min_len, max_len in [("title", 1, 120), ("details", 0, 1000), ("completionCriterion", 1, 500)]:
            if field in payload:
                item[field] = trimmed(payload.get(field), field, min_len, max_len, min_len > 0)
        if "dueDate" in payload:
            try:
                date.fromisoformat(str(payload["dueDate"]))
            except ValueError:
                raise AppError(422, "VALIDATION_ERROR", "Некорректная дата.", {"dueDate": "Некорректная дата"})
            item["dueDate"] = str(payload["dueDate"])
        if "dueTime" in payload:
            due_time = payload.get("dueTime") or None
            if due_time and not re.fullmatch(r"(?:[01]\d|2[0-3]):[0-5]\d", str(due_time)):
                raise AppError(422, "VALIDATION_ERROR", "Введите время в формате ЧЧ:ММ.", {"dueTime": "Некорректное время"})
            item["dueTime"] = due_time
        if "estimateMinutes" in payload:
            item["estimateMinutes"] = int_range(payload.get("estimateMinutes"), "estimateMinutes", 1, 240) if payload.get("estimateMinutes") not in (None, "") else None
        if "priority" in payload:
            if payload["priority"] not in {"LOW", "NORMAL", "HIGH"}:
                raise AppError(422, "VALIDATION_ERROR", "Некорректный приоритет.")
            item["priority"] = payload["priority"]
        if "xpReward" in payload:
            item["xpReward"] = int_range(payload.get("xpReward"), "xpReward", 1, 500)
        if "starsReward" in payload:
            item["starsReward"] = int_range(payload.get("starsReward"), "starsReward", 1, 100)
        item["revision"] += 1
        item["updatedAt"] = iso_now()
        add_event(state, auth.household_id, "ASSIGNMENT_UPDATED", item["childProfileId"], {"assignmentId": item["id"]}, "PARENT")
        return assignment_dto(state, item)


def validate_submission_evidence(state: dict[str, Any], auth: AuthContext, item: dict[str, Any], child_comment: str, file_ids: list[str]) -> None:
    if len(file_ids) > 5:
        raise AppError(422, "VALIDATION_ERROR", "Можно приложить не более пяти файлов.")
    total_size = 0
    for file_id in file_ids:
        file_item = state["files"].get(file_id)
        if not file_item or file_item.get("householdId") != auth.household_id or file_item.get("ownerChildId") != auth.child_id:
            raise AppError(404, "NOT_FOUND", "Файл не найден.")
        if file_item.get("purpose") != "ASSIGNMENT_EVIDENCE" or file_item.get("status") != "TEMPORARY":
            raise AppError(409, "FILE_ALREADY_ATTACHED", "Файл нельзя прикрепить к этому заданию.")
        total_size += int(file_item.get("size", 0))
    if total_size > 25 * 1024 * 1024:
        raise AppError(422, "FILE_TOO_LARGE", "Общий размер доказательств превышает 25 МБ.")
    if item.get("evidenceMode") == "REQUIRED":
        allowed = set(item.get("allowedEvidenceTypes", []))
        comment_ok = "COMMENT" in allowed and bool(child_comment.strip())
        file_ok = False
        for file_id in file_ids:
            mime = state["files"][file_id].get("mime", "")
            kind = "PHOTO" if mime.startswith("image/") else "PDF" if mime == "application/pdf" else "AUDIO" if mime.startswith("audio/") else "FILE"
            if kind in allowed:
                file_ok = True
        if not comment_ok and not file_ok:
            raise AppError(422, "VALIDATION_ERROR", "Добавьте обязательное доказательство выполнения.", {"evidence": "Нужно добавить комментарий или разрешённый файл"})


def approve_assignment_in_state(state: dict[str, Any], household_id: str, item: dict[str, Any], actor_role: str, comment: str = "") -> dict[str, Any]:
    if item.get("status") == "APPROVED":
        return assignment_dto(state, item)
    if item.get("status") != "SUBMITTED":
        raise AppError(409, "INVALID_STATE_TRANSITION", "Подтвердить можно только отправленное задание.")
    item["status"] = "APPROVED"
    item["approvedAt"] = iso_now()
    item["updatedAt"] = iso_now()
    item["revision"] += 1
    item["parentDecisionComment"] = comment
    if item["submissionVersions"]:
        item["submissionVersions"][-1]["status"] = "APPROVED"
        item["submissionVersions"][-1]["decidedAt"] = iso_now()
        item["submissionVersions"][-1]["decisionComment"] = comment
    apply_progress_delta(
        state,
        household_id,
        item["childProfileId"],
        "ASSIGNMENT_EARN",
        item["id"],
        int(item["xpReward"]),
        int(item["starsReward"]),
    )
    if item.get("type") == "LADDER" and item.get("goalId") and item.get("ladderStepId"):
        goal = state["goals"].get(item["goalId"])
        if goal:
            progress_map = goal.setdefault("stepProgress", {})
            progress_map[item["ladderStepId"]] = int(progress_map.get(item["ladderStepId"], 0)) + 1
            goal["revision"] += 1
            add_event(
                state,
                household_id,
                "GOAL_PROGRESS_UPDATED",
                item["childProfileId"],
                {"goalId": goal["id"], "stepId": item["ladderStepId"], "count": progress_map[item["ladderStepId"]]},
                actor_role,
            )
            recompute_goal_and_skill(state, household_id, goal["id"])
    recompute_streak(state, item["childProfileId"])
    event = add_event(state, household_id, "ASSIGNMENT_APPROVED", item["childProfileId"], {"assignmentId": item["id"], "title": item["title"]}, actor_role)
    notify(state, f"CHILD:{item['childProfileId']}", event, "Задание подтверждено", f"+{item['xpReward']} XP и +{item['starsReward']} ⭐", f"/child/today/{item['id']}")
    maybe_unlock_progress_achievements(state, household_id, item["childProfileId"])
    return assignment_dto(state, item)


@app.post("/api/assignments/{assignment_id}/submit")
async def submit_assignment(
    assignment_id: str,
    payload: dict[str, Any] = Body(default={}),
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    auth: AuthContext = Depends(child_only),
) -> JSONResponse:
    def handler(state: dict[str, Any], conn: sqlite3.Connection) -> tuple[int, dict[str, Any]]:
        item = state["assignments"].get(assignment_id)
        if not item:
            raise AppError(404, "NOT_FOUND", "Задание не найдено.")
        ensure_child_access(state, auth, item["childProfileId"])
        if item.get("status") not in {"OPEN", "RETURNED"}:
            raise AppError(409, "INVALID_STATE_TRANSITION", "Задание сейчас нельзя отправить.")
        child_comment = trimmed(payload.get("childComment"), "childComment", 0, 1000, False)
        file_ids = [str(x) for x in payload.get("fileIds", [])]
        validate_submission_evidence(state, auth, item, child_comment, file_ids)
        version = len(item["submissionVersions"]) + 1
        for file_id in file_ids:
            attach_file(state, file_id, auth.household_id, "CHILD", f"assignment:{assignment_id}:submission:{version}")
        submission = {
            "version": version,
            "childComment": child_comment,
            "fileIds": file_ids,
            "submittedAt": iso_now(),
            "status": "PENDING",
            "decisionComment": None,
        }
        item["submissionVersions"].append(submission)
        item["status"] = "SUBMITTED"
        item["updatedAt"] = iso_now()
        item["revision"] += 1
        event = add_event(state, auth.household_id, "ASSIGNMENT_SUBMITTED", item["childProfileId"], {"assignmentId": item["id"], "title": item["title"]}, "CHILD")
        for parent_id in state["households"][auth.household_id]["parentIds"]:
            notify(state, f"PARENT:{parent_id}", event, "Задание ждёт подтверждения", item["title"], f"/parent/plan/{item['id']}")
        if not item.get("requiresApproval") and item.get("type") == "GENERAL" and item.get("evidenceMode") != "REQUIRED":
            result = approve_assignment_in_state(state, auth.household_id, item, "SYSTEM")
        else:
            result = assignment_dto(state, item, False)
        return 200, result

    status_code, result, events = run_command(auth, f"submit-assignment:{assignment_id}", idempotency_key, handler)
    await broadcast_events(events)
    return JSONResponse(result, status_code=status_code)


@app.post("/api/assignments/{assignment_id}/decline")
async def decline_assignment(
    assignment_id: str,
    payload: dict[str, Any] = Body(default={}),
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    auth: AuthContext = Depends(child_only),
) -> JSONResponse:
    def handler(state: dict[str, Any], conn: sqlite3.Connection) -> tuple[int, dict[str, Any]]:
        item = state["assignments"].get(assignment_id)
        if not item:
            raise AppError(404, "NOT_FOUND", "Задание не найдено.")
        ensure_child_access(state, auth, item["childProfileId"])
        if item.get("status") != "OPEN":
            raise AppError(409, "INVALID_STATE_TRANSITION", "Сейчас нельзя отметить это задание как невыполненное.")
        item["status"] = "DECLINED"
        item["declineReason"] = {
            "code": payload.get("reasonCode"),
            "comment": trimmed(payload.get("comment"), "comment", 0, 300, False),
        }
        item["revision"] += 1
        item["updatedAt"] = iso_now()
        event = add_event(state, auth.household_id, "ASSIGNMENT_DECLINED", item["childProfileId"], {"assignmentId": item["id"]}, "CHILD")
        for parent_id in state["households"][auth.household_id]["parentIds"]:
            notify(state, f"PARENT:{parent_id}", event, "Сейчас не получается", item["title"], f"/parent/plan/{item['id']}")
        return 200, assignment_dto(state, item, False)

    status_code, result, events = run_command(auth, f"decline-assignment:{assignment_id}", idempotency_key, handler)
    await broadcast_events(events)
    return JSONResponse(result, status_code=status_code)


@app.post("/api/assignments/{assignment_id}/approve")
async def approve_assignment(
    assignment_id: str,
    payload: dict[str, Any] = Body(default={}),
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    auth: AuthContext = Depends(parent_only),
) -> JSONResponse:
    def handler(state: dict[str, Any], conn: sqlite3.Connection) -> tuple[int, dict[str, Any]]:
        item = state["assignments"].get(assignment_id)
        if not item:
            raise AppError(404, "NOT_FOUND", "Задание не найдено.")
        ensure_child_access(state, auth, item["childProfileId"])
        result = approve_assignment_in_state(
            state,
            auth.household_id,
            item,
            "PARENT",
            trimmed(payload.get("comment"), "comment", 0, 500, False),
        )
        return 200, {"assignment": result, "progress": progress_dto(state, item["childProfileId"])}

    status_code, result, events = run_command(auth, f"approve-assignment:{assignment_id}", idempotency_key, handler)
    await broadcast_events(events)
    return JSONResponse(result, status_code=status_code)


@app.post("/api/assignments/{assignment_id}/return")
async def return_assignment(
    assignment_id: str,
    payload: dict[str, Any] = Body(...),
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    auth: AuthContext = Depends(parent_only),
) -> JSONResponse:
    def handler(state: dict[str, Any], conn: sqlite3.Connection) -> tuple[int, dict[str, Any]]:
        item = state["assignments"].get(assignment_id)
        if not item:
            raise AppError(404, "NOT_FOUND", "Задание не найдено.")
        ensure_child_access(state, auth, item["childProfileId"])
        if item.get("status") != "SUBMITTED":
            raise AppError(409, "INVALID_STATE_TRANSITION", "Вернуть можно только отправленное задание.")
        reason = trimmed(payload.get("reason"), "reason", 1, 500, True)
        item["status"] = "RETURNED"
        item["returnReason"] = reason
        item["revision"] += 1
        item["updatedAt"] = iso_now()
        if item["submissionVersions"]:
            item["submissionVersions"][-1]["status"] = "RETURNED"
            item["submissionVersions"][-1]["decidedAt"] = iso_now()
            item["submissionVersions"][-1]["decisionComment"] = reason
        event = add_event(state, auth.household_id, "ASSIGNMENT_RETURNED", item["childProfileId"], {"assignmentId": item["id"], "reason": reason}, "PARENT")
        notify(state, f"CHILD:{item['childProfileId']}", event, "Задание возвращено", reason, f"/child/today/{item['id']}")
        return 200, assignment_dto(state, item)

    status_code, result, events = run_command(auth, f"return-assignment:{assignment_id}", idempotency_key, handler)
    await broadcast_events(events)
    return JSONResponse(result, status_code=status_code)


def parent_terminal_transition(
    state: dict[str, Any], auth: AuthContext, assignment_id: str, target: str, reason: str
) -> dict[str, Any]:
    item = state["assignments"].get(assignment_id)
    if not item:
        raise AppError(404, "NOT_FOUND", "Задание не найдено.")
    ensure_child_access(state, auth, item["childProfileId"])
    if item.get("status") not in {"OPEN", "RETURNED", "DECLINED"}:
        raise AppError(409, "INVALID_STATE_TRANSITION", "Недопустимый переход статуса.")
    item["status"] = target
    item["terminalReason"] = reason
    item["revision"] += 1
    item["updatedAt"] = iso_now()
    add_event(state, auth.household_id, f"ASSIGNMENT_{target}", item["childProfileId"], {"assignmentId": assignment_id}, "PARENT")
    return assignment_dto(state, item)


@app.post("/api/assignments/{assignment_id}/skip")
async def skip_assignment(
    assignment_id: str,
    payload: dict[str, Any] = Body(default={}),
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    auth: AuthContext = Depends(parent_only),
) -> JSONResponse:
    def handler(state: dict[str, Any], conn: sqlite3.Connection) -> tuple[int, dict[str, Any]]:
        return 200, parent_terminal_transition(state, auth, assignment_id, "SKIPPED", trimmed(payload.get("reason"), "reason", 0, 500, False))
    status_code, result, events = run_command(auth, f"skip-assignment:{assignment_id}", idempotency_key, handler)
    await broadcast_events(events)
    return JSONResponse(result, status_code=status_code)


@app.post("/api/assignments/{assignment_id}/cancel")
async def cancel_assignment(
    assignment_id: str,
    payload: dict[str, Any] = Body(default={}),
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    auth: AuthContext = Depends(parent_only),
) -> JSONResponse:
    def handler(state: dict[str, Any], conn: sqlite3.Connection) -> tuple[int, dict[str, Any]]:
        return 200, parent_terminal_transition(state, auth, assignment_id, "CANCELLED", trimmed(payload.get("reason"), "reason", 0, 500, False))
    status_code, result, events = run_command(auth, f"cancel-assignment:{assignment_id}", idempotency_key, handler)
    await broadcast_events(events)
    return JSONResponse(result, status_code=status_code)


@app.post("/api/assignments/{assignment_id}/reschedule")
async def reschedule_assignment(
    assignment_id: str,
    payload: dict[str, Any] = Body(...),
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    auth: AuthContext = Depends(parent_only),
) -> JSONResponse:
    def handler(state: dict[str, Any], conn: sqlite3.Connection) -> tuple[int, dict[str, Any]]:
        item = state["assignments"].get(assignment_id)
        if not item:
            raise AppError(404, "NOT_FOUND", "Задание не найдено.")
        ensure_child_access(state, auth, item["childProfileId"])
        if item.get("status") not in {"OPEN", "RETURNED", "DECLINED"}:
            raise AppError(409, "INVALID_STATE_TRANSITION", "Это задание нельзя перенести.")
        due_date = str(payload.get("dueDate", ""))
        try:
            date.fromisoformat(due_date)
        except ValueError:
            raise AppError(422, "VALIDATION_ERROR", "Некорректная дата.")
        item["dueDate"] = due_date
        item["dueTime"] = payload.get("dueTime") or None
        if item["status"] == "DECLINED" and payload.get("reopenDeclined"):
            item["status"] = "OPEN"
            item["declineReason"] = None
        item["revision"] += 1
        item["updatedAt"] = iso_now()
        add_event(state, auth.household_id, "ASSIGNMENT_UPDATED", item["childProfileId"], {"assignmentId": item["id"], "rescheduled": True}, "PARENT")
        return 200, assignment_dto(state, item)
    status_code, result, events = run_command(auth, f"reschedule-assignment:{assignment_id}", idempotency_key, handler)
    await broadcast_events(events)
    return JSONResponse(result, status_code=status_code)


@app.get("/api/assignments/{assignment_id}/submissions")
async def assignment_submissions(assignment_id: str, auth: AuthContext = Depends(current_auth)) -> list[dict[str, Any]]:
    state = storage.load()
    item = state["assignments"].get(assignment_id)
    if not item:
        raise AppError(404, "NOT_FOUND", "Задание не найдено.")
    ensure_child_access(state, auth, item["childProfileId"])
    result = []
    for submission in item.get("submissionVersions", []):
        result.append(
            {
                **submission,
                "files": [file_dto(state["files"][fid]) for fid in submission.get("fileIds", []) if fid in state["files"]],
            }
        )
    return result


@app.get("/api/assignment-series")
async def list_series(
    childId: str,
    includeArchived: bool = Query(False),
    cursor: str | None = Query(default=None),
    limit: int = Query(default=30, ge=1, le=100),
    auth: AuthContext = Depends(parent_only),
) -> dict[str, Any]:
    state = storage.load()
    ensure_child_access(state, auth, childId)
    result = [
        series
        for series in state["series"].values()
        if series.get("childProfileId") == childId and (includeArchived or series.get("status") != "ARCHIVED")
    ]
    result.sort(key=lambda item: (item.get("createdAt", ""), item.get("id", "")), reverse=True)
    return cursor_page(result, cursor, limit)


@app.patch("/api/assignment-series/{series_id}")
async def update_series(
    series_id: str,
    payload: dict[str, Any] = Body(...),
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    auth: AuthContext = Depends(parent_only),
) -> JSONResponse:
    def handler(state: dict[str, Any], conn: sqlite3.Connection) -> tuple[int, dict[str, Any]]:
        series = state["series"].get(series_id)
        if not series or series.get("householdId") != auth.household_id:
            raise AppError(404, "NOT_FOUND", "Серия не найдена.")
        expected = payload.get("expectedRevision")
        if expected is not None and int(expected) != int(series.get("revision", 0)):
            raise AppError(409, "REVISION_CONFLICT", "Серия изменилась.")
        template = series["template"]
        if "title" in payload:
            template["title"] = trimmed(payload.get("title"), "title", 1, 120, True)
        if "details" in payload:
            template["details"] = trimmed(payload.get("details"), "details", 0, 1000, False)
        if "completionCriterion" in payload:
            template["completionCriterion"] = trimmed(payload.get("completionCriterion"), "completionCriterion", 1, 500, True)
        if "dueTime" in payload:
            due_time = payload.get("dueTime") or None
            if due_time and not re.fullmatch(r"(?:[01]\d|2[0-3]):[0-5]\d", str(due_time)):
                raise AppError(422, "VALIDATION_ERROR", "Введите время в формате ЧЧ:ММ.", {"dueTime": "Некорректное время"})
            template["dueTime"] = due_time
        if "priority" in payload:
            if payload["priority"] not in {"LOW", "NORMAL", "HIGH"}:
                raise AppError(422, "VALIDATION_ERROR", "Некорректный приоритет.")
            template["priority"] = payload["priority"]
        if "xpReward" in payload:
            template["xpReward"] = int_range(payload.get("xpReward"), "xpReward", 1, 500)
        if "starsReward" in payload:
            template["starsReward"] = int_range(payload.get("starsReward"), "starsReward", 1, 100)
        if "recurrence" in payload:
            series["recurrence"] = payload["recurrence"]
            template["recurrence"] = payload["recurrence"]
        changed = 0
        scope = payload.get("scope", "FUTURE")
        if scope not in {"FUTURE", "ALL"}:
            raise AppError(422, "VALIDATION_ERROR", "Некорректная область изменения серии.")
        today = family_today(state, auth.household_id, series["childProfileId"])
        today_date = date.fromisoformat(today)
        desired_dates = set(series_window_dates(series, today_date, today_date + timedelta(days=30)))
        for assignment in state["assignments"].values():
            if assignment.get("seriesId") != series_id:
                continue
            if assignment.get("status") in {"SUBMITTED", "APPROVED", "SKIPPED", "CANCELLED"}:
                continue
            if scope == "FUTURE" and assignment.get("dueDate") < today:
                continue
            if "recurrence" in payload and assignment.get("dueDate") >= today and assignment.get("dueDate") not in desired_dates:
                assignment["status"] = "CANCELLED"
                assignment["terminalReason"] = "SERIES_SCHEDULE_CHANGED"
                assignment["revision"] += 1
                assignment["updatedAt"] = iso_now()
                changed += 1
                continue
            for field in ("title", "details", "completionCriterion", "dueTime", "priority", "xpReward", "starsReward"):
                if field in payload:
                    assignment[field] = template[field]
            assignment["revision"] += 1
            assignment["updatedAt"] = iso_now()
            changed += 1
        if "recurrence" in payload:
            existing_by_date = {
                item.get("dueDate"): item
                for item in state["assignments"].values()
                if item.get("seriesId") == series_id
            }
            series_auth = AuthContext("PARENT", auth.household_id, parent_id=series.get("creatorParentId") or auth.parent_id)
            for due_date in sorted(desired_dates):
                existing_item = existing_by_date.get(due_date)
                if existing_item:
                    if existing_item.get("status") == "CANCELLED" and existing_item.get("terminalReason") == "SERIES_SCHEDULE_CHANGED":
                        existing_item["status"] = "OPEN"
                        existing_item["terminalReason"] = None
                        existing_item["revision"] += 1
                        existing_item["updatedAt"] = iso_now()
                        changed += 1
                    continue
                created = create_assignment_record(state, series_auth, template, due_date, series_id)
                add_event(state, auth.household_id, "ASSIGNMENT_CREATED", series["childProfileId"], {"assignmentId": created["id"], "title": created["title"]}, "PARENT")
                changed += 1
        series["revision"] += 1
        add_event(state, auth.household_id, "ASSIGNMENT_SERIES_UPDATED", series["childProfileId"], {"seriesId": series_id, "changed": changed}, "PARENT")
        return 200, {"series": series, "changedCount": changed}
    status_code, result, events = run_command(auth, f"update-series:{series_id}", idempotency_key, handler)
    await broadcast_events(events)
    return JSONResponse(result, status_code=status_code)


@app.post("/api/assignment-series/{series_id}/archive")
async def archive_series(
    series_id: str,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    auth: AuthContext = Depends(parent_only),
) -> JSONResponse:
    def handler(state: dict[str, Any], conn: sqlite3.Connection) -> tuple[int, dict[str, Any]]:
        series = state["series"].get(series_id)
        if not series or series.get("householdId") != auth.household_id:
            raise AppError(404, "NOT_FOUND", "Серия не найдена.")
        series["status"] = "ARCHIVED"
        series["revision"] += 1
        add_event(state, auth.household_id, "ASSIGNMENT_SERIES_ARCHIVED", series["childProfileId"], {"seriesId": series_id}, "PARENT")
        return 200, series
    status_code, result, events = run_command(auth, f"archive-series:{series_id}", idempotency_key, handler)
    await broadcast_events(events)
    return JSONResponse(result, status_code=status_code)


@app.get("/api/assignment-templates")
async def list_templates(
    childId: str | None = Query(default=None),
    skillKey: str | None = Query(default=None),
    archived: bool = Query(False),
    search: str | None = Query(default=None),
    auth: AuthContext = Depends(parent_only),
) -> list[dict[str, Any]]:
    state = storage.load()
    result = []
    for template in state["templates"].values():
        if template.get("householdId") != auth.household_id:
            continue
        if childId and template.get("childProfileId") not in {None, childId}:
            continue
        if skillKey and template.get("fields", {}).get("skillKey") != skillKey:
            continue
        if not archived and template.get("archivedAt"):
            continue
        if search and search.lower() not in template.get("name", "").lower():
            continue
        result.append(template)
    return result


@app.post("/api/assignment-templates", status_code=201)
async def create_template(
    payload: dict[str, Any] = Body(...),
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    auth: AuthContext = Depends(parent_only),
) -> JSONResponse:
    def handler(state: dict[str, Any], conn: sqlite3.Connection) -> tuple[int, dict[str, Any]]:
        name = trimmed(payload.get("name"), "name", 1, 80, True)
        fields = payload.get("fields") or {}
        child_id = payload.get("childProfileId") or None
        if child_id:
            ensure_child_access(state, auth, child_id)
        template_id = new_id("template")
        item = {
            "id": template_id,
            "householdId": auth.household_id,
            "childProfileId": child_id,
            "name": name,
            "fields": fields,
            "archivedAt": None,
            "revision": 1,
            "createdAt": iso_now(),
        }
        state["templates"][template_id] = item
        return 201, item
    status_code, result, events = run_command(auth, "create-template", idempotency_key, handler)
    return JSONResponse(result, status_code=status_code)


@app.patch("/api/assignment-templates/{template_id}")
async def update_template(template_id: str, payload: dict[str, Any] = Body(...), auth: AuthContext = Depends(parent_only)) -> dict[str, Any]:
    with storage.mutation() as (state, conn):
        item = state["templates"].get(template_id)
        if not item or item.get("householdId") != auth.household_id:
            raise AppError(404, "NOT_FOUND", "Шаблон не найден.")
        expected = payload.get("expectedRevision")
        if expected is not None and int(expected) != int(item["revision"]):
            raise AppError(409, "REVISION_CONFLICT", "Шаблон изменился.")
        if "name" in payload:
            item["name"] = trimmed(payload.get("name"), "name", 1, 80, True)
        if "fields" in payload:
            item["fields"] = payload["fields"]
        item["revision"] += 1
        return item


@app.post("/api/assignment-templates/{template_id}/archive")
async def archive_template(
    template_id: str,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    auth: AuthContext = Depends(parent_only),
) -> JSONResponse:
    def handler(state: dict[str, Any], conn: sqlite3.Connection) -> tuple[int, dict[str, Any]]:
        item = state["templates"].get(template_id)
        if not item or item.get("householdId") != auth.household_id:
            raise AppError(404, "NOT_FOUND", "Шаблон не найден.")
        item["archivedAt"] = iso_now()
        item["revision"] += 1
        return 200, item
    status_code, result, events = run_command(auth, f"archive-template:{template_id}", idempotency_key, handler)
    return JSONResponse(result, status_code=status_code)


# --- Family rules, penalties, reversals and streaks -------------------------------

def rule_is_active(rule: dict[str, Any], local_date: str) -> bool:
    return (
        rule.get("status") == "ACTIVE"
        and rule.get("activeFrom", "0000-00-00") <= local_date
        and (not rule.get("activeUntil") or local_date <= rule.get("activeUntil"))
        and not rule.get("archivedAt")
    )


def rule_dto(state: dict[str, Any], rule: dict[str, Any], child_view: bool = False) -> dict[str, Any]:
    result = dict(rule)
    if child_view:
        result.pop("privateNote", None)
    result["applicationsLast30Days"] = sum(
        1
        for violation in state["violations"].values()
        if violation.get("ruleId") == rule["id"] and (parse_iso(violation.get("createdAt")) or datetime.min.replace(tzinfo=timezone.utc)) >= utc_now() - timedelta(days=30)
    )
    return result


def validate_rule_payload(state: dict[str, Any], auth: AuthContext, payload: dict[str, Any], existing: dict[str, Any] | None = None) -> dict[str, Any]:
    child_id = str(payload.get("childProfileId") or (existing or {}).get("childProfileId") or "")
    ensure_child_access(state, auth, child_id)
    target_role = payload.get("targetRole", (existing or {}).get("targetRole"))
    if target_role not in {"CHILD", "PARENT"}:
        raise AppError(422, "VALIDATION_ERROR", "Выберите адресата правила.")
    active_from = str(payload.get("activeFrom") or (existing or {}).get("activeFrom") or family_today(state, auth.household_id, child_id))
    try:
        date.fromisoformat(active_from)
    except ValueError:
        raise AppError(422, "VALIDATION_ERROR", "Некорректная дата начала.")
    active_until = payload.get("activeUntil") if "activeUntil" in payload else (existing or {}).get("activeUntil")
    if active_until:
        try:
            end = date.fromisoformat(str(active_until))
            require(end >= date.fromisoformat(active_from), 422, "VALIDATION_ERROR", "Дата окончания не может быть раньше начала.", "activeUntil")
        except ValueError:
            raise AppError(422, "VALIDATION_ERROR", "Некорректная дата окончания.")
    data = {
        "childProfileId": child_id,
        "targetRole": target_role,
        "title": trimmed(payload.get("title", (existing or {}).get("title")), "title", 1, 100, True),
        "description": trimmed(payload.get("description", (existing or {}).get("description")), "description", 1, 1000, True),
        "criterion": trimmed(payload.get("criterion", (existing or {}).get("criterion")), "criterion", 1, 500, True),
        "examples": trimmed(payload.get("examples", (existing or {}).get("examples")), "examples", 0, 1000, False),
        "activeFrom": active_from,
        "activeUntil": active_until or None,
        "status": payload.get("status", (existing or {}).get("status", "ACTIVE")),
        "xpPenalty": 0,
        "starsPenalty": 0,
        "resetStreak": False,
        "resetScope": "NONE",
        "targetGoalId": None,
        "targetSkillKey": None,
        "requiresEvidence": False,
        "xpCompensation": 0,
        "allowChildComment": True,
        "allowFiles": True,
    }
    if data["status"] not in {"ACTIVE", "PAUSED", "ARCHIVED"}:
        raise AppError(422, "VALIDATION_ERROR", "Некорректный статус правила.")
    if target_role == "CHILD":
        data["xpPenalty"] = int_range(payload.get("xpPenalty", (existing or {}).get("xpPenalty", 0)), "xpPenalty", 0, 500)
        data["starsPenalty"] = int_range(payload.get("starsPenalty", (existing or {}).get("starsPenalty", 0)), "starsPenalty", 0, 100)
        data["resetStreak"] = bool(payload.get("resetStreak", (existing or {}).get("resetStreak", False)))
        data["resetScope"] = payload.get("resetScope", (existing or {}).get("resetScope", "NONE"))
        if data["resetScope"] not in {"NONE", "CURRENT_STEP", "SELECTED_GOAL", "SELECTED_SKILL", "ALL_SKILLS"}:
            raise AppError(422, "VALIDATION_ERROR", "Некорректный масштаб сброса.")
        data["targetGoalId"] = payload.get("targetGoalId") or (existing or {}).get("targetGoalId")
        data["targetSkillKey"] = payload.get("targetSkillKey") or (existing or {}).get("targetSkillKey")
        data["requiresEvidence"] = bool(payload.get("requiresEvidence", (existing or {}).get("requiresEvidence", False)))
        if data["resetScope"] in {"CURRENT_STEP", "SELECTED_GOAL"}:
            goal = state["goals"].get(data["targetGoalId"])
            if not goal or goal.get("childProfileId") != child_id:
                raise AppError(422, "VALIDATION_ERROR", "Выберите цель для сброса.", {"targetGoalId": "Некорректная цель"})
        if data["resetScope"] == "SELECTED_SKILL" and data["targetSkillKey"] not in SKILL_KEYS:
            raise AppError(422, "VALIDATION_ERROR", "Выберите скилл для сброса.")
        if data["xpPenalty"] == 0 and data["starsPenalty"] == 0 and not data["resetStreak"] and data["resetScope"] == "NONE":
            raise AppError(422, "VALIDATION_ERROR", "У детского правила должно быть хотя бы одно последствие.")
    else:
        data["xpCompensation"] = int_range(payload.get("xpCompensation", (existing or {}).get("xpCompensation", 15)), "xpCompensation", 1, 500)
        data["allowChildComment"] = bool(payload.get("allowChildComment", (existing or {}).get("allowChildComment", True)))
        data["allowFiles"] = bool(payload.get("allowFiles", (existing or {}).get("allowFiles", True)))
    return data


@app.get("/api/rules")
async def list_rules(
    childId: str | None = Query(default=None),
    targetRole: str | None = Query(default=None),
    status: str | None = Query(default=None),
    auth: AuthContext = Depends(current_auth),
) -> list[dict[str, Any]]:
    state = storage.load()
    child_id = auth.child_id if auth.role == "CHILD" else childId
    if not child_id:
        raise AppError(422, "VALIDATION_ERROR", "Выберите ребёнка.")
    ensure_child_access(state, auth, child_id)
    result = []
    for rule in state["rules"].values():
        if rule.get("childProfileId") != child_id:
            continue
        if targetRole and rule.get("targetRole") != targetRole:
            continue
        if status and rule.get("status") != status:
            continue
        result.append(rule_dto(state, rule, auth.role == "CHILD"))
    result.sort(key=lambda item: (item.get("status") != "ACTIVE", item.get("createdAt")), reverse=False)
    return result


@app.post("/api/rules", status_code=201)
async def create_rule(
    payload: dict[str, Any] = Body(...),
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    auth: AuthContext = Depends(parent_only),
) -> JSONResponse:
    def handler(state: dict[str, Any], conn: sqlite3.Connection) -> tuple[int, dict[str, Any]]:
        data = validate_rule_payload(state, auth, payload)
        rule_id = new_id("rule")
        rule = {
            "id": rule_id,
            "householdId": auth.household_id,
            **data,
            "revision": 1,
            "createdAt": iso_now(),
            "updatedAt": iso_now(),
            "archivedAt": None,
        }
        state["rules"][rule_id] = rule
        event = add_event(state, auth.household_id, "RULE_CREATED", data["childProfileId"], {"ruleId": rule_id, "targetRole": data["targetRole"]}, "PARENT")
        notify(state, f"CHILD:{data['childProfileId']}", event, "Новое семейное правило", data["title"], "/child/rules")
        return 201, rule_dto(state, rule)
    status_code, result, events = run_command(auth, "create-rule", idempotency_key, handler)
    await broadcast_events(events)
    return JSONResponse(result, status_code=status_code)


@app.get("/api/rules/{rule_id}")
async def get_rule(rule_id: str, auth: AuthContext = Depends(current_auth)) -> dict[str, Any]:
    state = storage.load()
    rule = state["rules"].get(rule_id)
    if not rule:
        raise AppError(404, "NOT_FOUND", "Правило не найдено.")
    ensure_child_access(state, auth, rule["childProfileId"])
    return rule_dto(state, rule, auth.role == "CHILD")


@app.patch("/api/rules/{rule_id}")
async def update_rule(rule_id: str, payload: dict[str, Any] = Body(...), auth: AuthContext = Depends(parent_only)) -> dict[str, Any]:
    with storage.mutation() as (state, conn):
        rule = state["rules"].get(rule_id)
        if not rule:
            raise AppError(404, "NOT_FOUND", "Правило не найдено.")
        ensure_child_access(state, auth, rule["childProfileId"])
        expected = payload.get("expectedRevision")
        if expected is not None and int(expected) != int(rule.get("revision", 0)):
            raise AppError(409, "REVISION_CONFLICT", "Правило изменилось на другом устройстве.")
        data = validate_rule_payload(state, auth, payload, rule)
        rule.update(data)
        rule["revision"] += 1
        rule["updatedAt"] = iso_now()
        add_event(state, auth.household_id, "RULE_UPDATED", rule["childProfileId"], {"ruleId": rule_id}, "PARENT")
        return rule_dto(state, rule)


@app.post("/api/rules/{rule_id}/pause")
async def pause_rule(rule_id: str, auth: AuthContext = Depends(parent_only)) -> dict[str, Any]:
    with storage.mutation() as (state, conn):
        rule = state["rules"].get(rule_id)
        if not rule:
            raise AppError(404, "NOT_FOUND", "Правило не найдено.")
        ensure_child_access(state, auth, rule["childProfileId"])
        rule["status"] = "PAUSED" if rule.get("status") == "ACTIVE" else "ACTIVE"
        rule["revision"] += 1
        add_event(state, auth.household_id, "RULE_UPDATED", rule["childProfileId"], {"ruleId": rule_id, "status": rule["status"]}, "PARENT")
        return rule_dto(state, rule)


@app.post("/api/rules/{rule_id}/archive")
async def archive_rule(rule_id: str, auth: AuthContext = Depends(parent_only)) -> dict[str, Any]:
    with storage.mutation() as (state, conn):
        rule = state["rules"].get(rule_id)
        if not rule:
            raise AppError(404, "NOT_FOUND", "Правило не найдено.")
        ensure_child_access(state, auth, rule["childProfileId"])
        rule["status"] = "ARCHIVED"
        rule["archivedAt"] = iso_now()
        rule["revision"] += 1
        add_event(state, auth.household_id, "RULE_UPDATED", rule["childProfileId"], {"ruleId": rule_id, "archived": True}, "PARENT")
        return rule_dto(state, rule)


def reset_progress_by_rule(state: dict[str, Any], child_id: str, rule: dict[str, Any]) -> None:
    scope = rule.get("resetScope", "NONE")
    if scope == "NONE":
        return
    goals: list[dict[str, Any]] = []
    if scope in {"CURRENT_STEP", "SELECTED_GOAL"}:
        goal = state["goals"].get(rule.get("targetGoalId"))
        if goal and goal.get("childProfileId") == child_id:
            goals = [goal]
    elif scope == "SELECTED_SKILL":
        goals = [g for g in state["goals"].values() if g.get("childProfileId") == child_id and g.get("skillKey") == rule.get("targetSkillKey")]
    elif scope == "ALL_SKILLS":
        goals = [g for g in state["goals"].values() if g.get("childProfileId") == child_id]
    for goal in goals:
        if scope == "CURRENT_STEP":
            current = goal_progress(state, goal).get("currentStepId")
            if current:
                goal.setdefault("stepProgress", {})[current] = 0
        else:
            goal["stepProgress"] = {step["id"]: 0 for step in goal.get("steps", [])}
            goal["status"] = "ACTIVE"
            goal["completedAt"] = None
        goal["revision"] = int(goal.get("revision", 0)) + 1
    recompute_all_skills(state, child_id)


def progress_snapshot(state: dict[str, Any], child_id: str) -> dict[str, Any]:
    return {
        "progress": json.loads(json.dumps(state["progress"][child_id])),
        "goals": {
            gid: {
                "status": goal.get("status"),
                "completedAt": goal.get("completedAt"),
                "stepProgress": json.loads(json.dumps(goal.get("stepProgress", {}))),
                "revision": goal.get("revision"),
            }
            for gid, goal in state["goals"].items()
            if goal.get("childProfileId") == child_id
        },
        "skills": json.loads(json.dumps(state["skills"][child_id])),
        "equipped": json.loads(json.dumps(state["characters"][child_id]["equipped"])),
    }


@app.post("/api/rules/{rule_id}/child-violations", status_code=201)
async def apply_child_rule(
    rule_id: str,
    payload: dict[str, Any] = Body(...),
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    auth: AuthContext = Depends(parent_only),
) -> JSONResponse:
    def handler(state: dict[str, Any], conn: sqlite3.Connection) -> tuple[int, dict[str, Any]]:
        rule = state["rules"].get(rule_id)
        if not rule or rule.get("targetRole") != "CHILD":
            raise AppError(404, "NOT_FOUND", "Детское правило не найдено.")
        child_id = rule["childProfileId"]
        ensure_child_access(state, auth, child_id)
        if not rule_is_active(rule, family_today(state, auth.household_id, child_id)):
            raise AppError(409, "RULE_NOT_ACTIVE", "Правило сейчас не активно.")
        occurred_at = parse_iso(str(payload.get("occurredAt", "")))
        if not occurred_at or occurred_at > utc_now() + timedelta(minutes=1):
            raise AppError(422, "VALIDATION_ERROR", "Укажите прошедшие дату и время нарушения.")
        comment = trimmed(payload.get("comment"), "comment", 1, 1000, True)
        if payload.get("confirmation") is not True:
            raise AppError(422, "VALIDATION_ERROR", "Подтвердите понимание последствий.")
        file_ids = [str(x) for x in payload.get("fileIds", [])]
        if rule.get("requiresEvidence") and not file_ids:
            raise AppError(422, "VALIDATION_ERROR", "К этому правилу нужно приложить доказательство.")
        if rule.get("resetScope") in {"SELECTED_GOAL", "SELECTED_SKILL", "ALL_SKILLS"} and payload.get("confirmTitle") != rule["title"]:
            raise AppError(422, "VALIDATION_ERROR", "Для большого сброса введите название правила.", {"confirmTitle": "Название не совпадает"})
        violation_id = new_id("violation")
        for file_id in file_ids:
            item = state["files"].get(file_id)
            if not item or item.get("purpose") != "RULE_VIOLATION_EVIDENCE" or item.get("ownerParentId") != auth.parent_id:
                raise AppError(404, "NOT_FOUND", "Файл не найден.")
            attach_file(state, file_id, auth.household_id, "PARENT", f"violation:{violation_id}")
        snapshot = progress_snapshot(state, child_id)
        tx = apply_progress_delta(
            state,
            auth.household_id,
            child_id,
            "RULE_CHILD_PENALTY",
            violation_id,
            -int(rule.get("xpPenalty", 0)),
            -int(rule.get("starsPenalty", 0)),
        )
        if rule.get("resetStreak"):
            state["progress"][child_id]["currentStreak"] = 0
        reset_progress_by_rule(state, child_id, rule)
        violation = {
            "id": violation_id,
            "ruleId": rule_id,
            "ruleSnapshot": {k: v for k, v in rule.items() if k not in {"revision"}},
            "childProfileId": child_id,
            "targetRole": "CHILD",
            "requesterRole": "PARENT",
            "actorId": auth.parent_id,
            "occurredAt": occurred_at.isoformat(),
            "description": comment,
            "fileIds": file_ids,
            "status": "APPLIED",
            "configuredXpDelta": -int(rule.get("xpPenalty", 0)),
            "configuredStarsDelta": -int(rule.get("starsPenalty", 0)),
            "actualXpDelta": tx["xpDelta"],
            "actualStarsDelta": tx["starsDelta"],
            "resetScope": rule.get("resetScope"),
            "snapshot": snapshot,
            "reversedAt": None,
            "createdAt": iso_now(),
        }
        state["violations"][violation_id] = violation
        event = add_event(
            state,
            auth.household_id,
            "RULE_VIOLATION_APPLIED",
            child_id,
            {"violationId": violation_id, "ruleId": rule_id, "xpDelta": tx["xpDelta"], "starsDelta": tx["starsDelta"]},
            "PARENT",
        )
        notify(state, f"CHILD:{child_id}", event, "Применено семейное правило", f"{rule['title']}: {tx['xpDelta']} XP, {tx['starsDelta']} ⭐", "/child/rules")
        return 201, {"violation": violation, "progress": progress_dto(state, child_id)}
    status_code, result, events = run_command(auth, f"apply-rule:{rule_id}", idempotency_key, handler)
    await broadcast_events(events)
    return JSONResponse(result, status_code=status_code)


@app.post("/api/rules/{rule_id}/parent-violation-requests", status_code=201)
async def request_parent_rule_violation(
    rule_id: str,
    payload: dict[str, Any] = Body(...),
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    auth: AuthContext = Depends(child_only),
) -> JSONResponse:
    def handler(state: dict[str, Any], conn: sqlite3.Connection) -> tuple[int, dict[str, Any]]:
        rule = state["rules"].get(rule_id)
        if not rule or rule.get("targetRole") != "PARENT":
            raise AppError(404, "NOT_FOUND", "Правило для взрослого не найдено.")
        ensure_child_access(state, auth, rule["childProfileId"])
        if not rule_is_active(rule, family_today(state, auth.household_id, auth.child_id)):
            raise AppError(409, "RULE_NOT_ACTIVE", "Правило сейчас не активно.")
        description = trimmed(payload.get("description"), "description", 1, 1000, True)
        occurred_at = parse_iso(str(payload.get("occurredAt", ""))) or utc_now()
        if occurred_at > utc_now() + timedelta(minutes=1):
            raise AppError(422, "VALIDATION_ERROR", "Нельзя указать будущее время.")
        file_ids = [str(x) for x in payload.get("fileIds", [])]
        if file_ids and not rule.get("allowFiles", True):
            raise AppError(422, "VALIDATION_ERROR", "Это правило не разрешает файлы.")
        violation_id = new_id("violation")
        for file_id in file_ids:
            item = state["files"].get(file_id)
            if not item or item.get("purpose") != "RULE_VIOLATION_EVIDENCE" or item.get("ownerChildId") != auth.child_id:
                raise AppError(404, "NOT_FOUND", "Файл не найден.")
            attach_file(state, file_id, auth.household_id, "CHILD", f"violation:{violation_id}")
        violation = {
            "id": violation_id,
            "ruleId": rule_id,
            "ruleSnapshot": {k: v for k, v in rule.items() if k not in {"revision"}},
            "childProfileId": auth.child_id,
            "targetRole": "PARENT",
            "requesterRole": "CHILD",
            "actorId": auth.child_id,
            "occurredAt": occurred_at.isoformat(),
            "description": description,
            "fileIds": file_ids,
            "status": "PENDING",
            "possibleXp": int(rule.get("xpCompensation", 0)),
            "decisionComment": None,
            "createdAt": iso_now(),
        }
        state["violations"][violation_id] = violation
        event = add_event(state, auth.household_id, "PARENT_VIOLATION_REQUESTED", auth.child_id, {"violationId": violation_id, "ruleId": rule_id}, "CHILD")
        for parent_id in state["households"][auth.household_id]["parentIds"]:
            notify(state, f"PARENT:{parent_id}", event, "Запрос по правилу взрослого", rule["title"], "/parent/rules")
        return 201, violation
    status_code, result, events = run_command(auth, f"request-parent-rule:{rule_id}", idempotency_key, handler)
    await broadcast_events(events)
    return JSONResponse(result, status_code=status_code)


@app.get("/api/rule-violations")
async def list_violations(
    childId: str | None = Query(default=None),
    status: str | None = Query(default=None),
    targetRole: str | None = Query(default=None),
    cursor: str | None = Query(default=None),
    limit: int = Query(default=30, ge=1, le=100),
    auth: AuthContext = Depends(current_auth),
) -> dict[str, Any]:
    state = storage.load()
    child_id = auth.child_id if auth.role == "CHILD" else childId
    if not child_id:
        raise AppError(422, "VALIDATION_ERROR", "Выберите ребёнка.")
    ensure_child_access(state, auth, child_id)
    result = []
    for item in state["violations"].values():
        if item.get("childProfileId") != child_id:
            continue
        if status and item.get("status") != status:
            continue
        if targetRole and item.get("targetRole") != targetRole:
            continue
        safe = dict(item)
        if auth.role == "CHILD":
            safe.pop("snapshot", None)
        safe["files"] = [file_dto(state["files"][fid]) for fid in item.get("fileIds", []) if fid in state["files"]]
        result.append(safe)
    result.sort(key=lambda item: (item.get("createdAt", ""), item.get("id", "")), reverse=True)
    return cursor_page(result, cursor, limit)


@app.post("/api/rule-violations/{violation_id}/approve")
async def approve_parent_violation(
    violation_id: str,
    payload: dict[str, Any] = Body(default={}),
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    auth: AuthContext = Depends(parent_only),
) -> JSONResponse:
    def handler(state: dict[str, Any], conn: sqlite3.Connection) -> tuple[int, dict[str, Any]]:
        violation = state["violations"].get(violation_id)
        if not violation or violation.get("targetRole") != "PARENT":
            raise AppError(404, "NOT_FOUND", "Запрос не найден.")
        ensure_child_access(state, auth, violation["childProfileId"])
        if violation.get("status") != "PENDING":
            raise AppError(409, "INVALID_STATE_TRANSITION", "По запросу уже принято решение.")
        rule = state["rules"].get(violation["ruleId"])
        xp = int((rule or violation["ruleSnapshot"]).get("xpCompensation", violation.get("possibleXp", 0)))
        tx = apply_progress_delta(state, auth.household_id, violation["childProfileId"], "RULE_ADULT_COMPENSATION", violation_id, xp, 0)
        violation["status"] = "APPROVED"
        violation["decisionComment"] = trimmed(payload.get("comment"), "comment", 0, 500, False)
        violation["decidedAt"] = iso_now()
        violation["actualXpDelta"] = tx["xpDelta"]
        event = add_event(state, auth.household_id, "PARENT_VIOLATION_APPROVED", violation["childProfileId"], {"violationId": violation_id, "xpDelta": tx["xpDelta"]}, "PARENT")
        notify(state, f"CHILD:{violation['childProfileId']}", event, "Запрос подтверждён", f"Начислено +{tx['xpDelta']} XP", "/child/rules")
        return 200, {"violation": violation, "progress": progress_dto(state, violation["childProfileId"])}
    status_code, result, events = run_command(auth, f"approve-violation:{violation_id}", idempotency_key, handler)
    await broadcast_events(events)
    return JSONResponse(result, status_code=status_code)


@app.post("/api/rule-violations/{violation_id}/reject")
async def reject_parent_violation(
    violation_id: str,
    payload: dict[str, Any] = Body(...),
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    auth: AuthContext = Depends(parent_only),
) -> JSONResponse:
    def handler(state: dict[str, Any], conn: sqlite3.Connection) -> tuple[int, dict[str, Any]]:
        violation = state["violations"].get(violation_id)
        if not violation or violation.get("targetRole") != "PARENT":
            raise AppError(404, "NOT_FOUND", "Запрос не найден.")
        ensure_child_access(state, auth, violation["childProfileId"])
        if violation.get("status") != "PENDING":
            raise AppError(409, "INVALID_STATE_TRANSITION", "По запросу уже принято решение.")
        reason = trimmed(payload.get("reason"), "reason", 1, 500, True)
        violation["status"] = "REJECTED"
        violation["decisionComment"] = reason
        violation["decidedAt"] = iso_now()
        event = add_event(state, auth.household_id, "PARENT_VIOLATION_REJECTED", violation["childProfileId"], {"violationId": violation_id, "reason": reason}, "PARENT")
        notify(state, f"CHILD:{violation['childProfileId']}", event, "Запрос рассмотрен", reason, "/child/rules")
        return 200, violation
    status_code, result, events = run_command(auth, f"reject-violation:{violation_id}", idempotency_key, handler)
    await broadcast_events(events)
    return JSONResponse(result, status_code=status_code)


@app.post("/api/rule-violations/{violation_id}/withdraw")
async def withdraw_violation(
    violation_id: str,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    auth: AuthContext = Depends(child_only),
) -> JSONResponse:
    def handler(state: dict[str, Any], conn: sqlite3.Connection) -> tuple[int, dict[str, Any]]:
        violation = state["violations"].get(violation_id)
        if not violation:
            raise AppError(404, "NOT_FOUND", "Запрос не найден.")
        ensure_child_access(state, auth, violation["childProfileId"])
        if violation.get("status") != "PENDING":
            raise AppError(409, "INVALID_STATE_TRANSITION", "Запрос уже рассмотрен.")
        violation["status"] = "WITHDRAWN"
        violation["decidedAt"] = iso_now()
        return 200, violation
    status_code, result, events = run_command(auth, f"withdraw-violation:{violation_id}", idempotency_key, handler)
    await broadcast_events(events)
    return JSONResponse(result, status_code=status_code)


@app.post("/api/rule-violations/{violation_id}/reverse")
async def reverse_violation(
    violation_id: str,
    payload: dict[str, Any] = Body(...),
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    auth: AuthContext = Depends(parent_only),
) -> JSONResponse:
    def handler(state: dict[str, Any], conn: sqlite3.Connection) -> tuple[int, dict[str, Any]]:
        violation = state["violations"].get(violation_id)
        if not violation or violation.get("targetRole") != "CHILD":
            raise AppError(404, "NOT_FOUND", "Нарушение не найдено.")
        child_id = violation["childProfileId"]
        ensure_child_access(state, auth, child_id)
        if violation.get("reversedAt"):
            return 200, {"violation": violation, "progress": progress_dto(state, child_id)}
        reason = trimmed(payload.get("reason"), "reason", 1, 500, True)
        snapshot = violation.get("snapshot")
        if not snapshot:
            raise AppError(409, "INVALID_STATE_TRANSITION", "Для этого нарушения нет снимка восстановления.")
        before = state["progress"][child_id]
        restored_progress = json.loads(json.dumps(snapshot["progress"]))
        state["progress"][child_id] = restored_progress
        for goal_id, goal_snapshot in snapshot.get("goals", {}).items():
            if goal_id in state["goals"]:
                state["goals"][goal_id]["status"] = goal_snapshot["status"]
                state["goals"][goal_id]["completedAt"] = goal_snapshot["completedAt"]
                state["goals"][goal_id]["stepProgress"] = json.loads(json.dumps(goal_snapshot["stepProgress"]))
                state["goals"][goal_id]["revision"] = int(state["goals"][goal_id].get("revision", 0)) + 1
        state["skills"][child_id] = json.loads(json.dumps(snapshot["skills"]))
        state["characters"][child_id]["equipped"] = json.loads(json.dumps(snapshot.get("equipped", {})))
        tx = {
            "id": new_id("tx"),
            "childProfileId": child_id,
            "type": "RULE_REVERSE",
            "sourceId": violation_id,
            "xpDelta": restored_progress["xp"] - before["xp"],
            "starsDelta": restored_progress["stars"] - before["stars"],
            "xpBefore": before["xp"],
            "starsBefore": before["stars"],
            "xpAfter": restored_progress["xp"],
            "starsAfter": restored_progress["stars"],
            "createdAt": iso_now(),
        }
        state["transactions"].append(tx)
        violation["reversedAt"] = iso_now()
        violation["reverseReason"] = reason
        violation["status"] = "REVERSED"
        event = add_event(state, auth.household_id, "PROGRESS_RESET_REVERSED", child_id, {"violationId": violation_id}, "PARENT")
        notify(state, f"CHILD:{child_id}", event, "Последствия правила отменены", reason, "/child/path")
        return 200, {"violation": violation, "progress": progress_dto(state, child_id)}
    status_code, result, events = run_command(auth, f"reverse-violation:{violation_id}", idempotency_key, handler)
    await broadcast_events(events)
    return JSONResponse(result, status_code=status_code)


@app.get("/api/children/{child_id}/streak")
async def get_streak(child_id: str, auth: AuthContext = Depends(current_auth)) -> dict[str, Any]:
    with storage.mutation() as (state, conn):
        ensure_child_access(state, auth, child_id)
        recompute_streak(state, child_id)
        progress = state["progress"][child_id]
        return {
            "current": progress["currentStreak"],
            "max": progress["maxStreak"],
            "settings": progress["streakSettings"],
            "qualifiedDays": progress["qualifiedDays"],
        }


@app.patch("/api/children/{child_id}/streak-settings")
async def update_streak_settings(
    child_id: str,
    payload: dict[str, Any] = Body(...),
    auth: AuthContext = Depends(parent_only),
) -> dict[str, Any]:
    with storage.mutation() as (state, conn):
        ensure_child_access(state, auth, child_id)
        settings = state["progress"][child_id]["streakSettings"]
        settings["enabled"] = bool(payload.get("enabled", settings.get("enabled", True)))
        settings["minimumApprovedTasks"] = int_range(payload.get("minimumApprovedTasks", settings.get("minimumApprovedTasks", 1)), "minimumApprovedTasks", 1, 20)
        weekdays = [int(x) for x in payload.get("weekdays", settings.get("weekdays", list(range(7))))]
        if not weekdays or any(x < 0 or x > 6 for x in weekdays):
            raise AppError(422, "VALIDATION_ERROR", "Выберите хотя бы один день недели.")
        settings["weekdays"] = sorted(set(weekdays))
        settings["graceDaysPerMonth"] = int_range(payload.get("graceDaysPerMonth", settings.get("graceDaysPerMonth", 0)), "graceDaysPerMonth", 0, 3)
        settings["visibleToChild"] = bool(payload.get("visibleToChild", settings.get("visibleToChild", True)))
        recompute_streak(state, child_id)
        add_event(state, auth.household_id, "STREAK_UPDATED", child_id, {"settings": True}, "PARENT")
        return {
            "current": state["progress"][child_id]["currentStreak"],
            "max": state["progress"][child_id]["maxStreak"],
            "settings": settings,
        }


@app.post("/api/children/{child_id}/streak/recalculate")
async def recalc_streak(child_id: str, auth: AuthContext = Depends(parent_only)) -> dict[str, Any]:
    with storage.mutation() as (state, conn):
        ensure_child_access(state, auth, child_id)
        recompute_streak(state, child_id)
        add_event(state, auth.household_id, "STREAK_UPDATED", child_id, {"manual": True}, "PARENT")
        return {
            "current": state["progress"][child_id]["currentStreak"],
            "max": state["progress"][child_id]["maxStreak"],
            "settings": state["progress"][child_id]["streakSettings"],
        }


# --- Store, real rewards, artifacts and character --------------------------------

def validate_store_item_payload(payload: dict[str, Any], existing: dict[str, Any] | None = None) -> dict[str, Any]:
    stock_mode = payload.get("stockMode", (existing or {}).get("stockMode", "LIMITED"))
    if stock_mode not in {"LIMITED", "UNLIMITED"}:
        raise AppError(422, "VALIDATION_ERROR", "Некорректный режим остатка.")
    stock_quantity = payload.get("stockQuantity", (existing or {}).get("stockQuantity"))
    if stock_mode == "LIMITED":
        stock_quantity = int_range(stock_quantity if stock_quantity is not None else 0, "stockQuantity", 0, 99)
    else:
        stock_quantity = None
    return {
        "title": trimmed(payload.get("title", (existing or {}).get("title")), "title", 1, 80, True),
        "description": trimmed(payload.get("description", (existing or {}).get("description")), "description", 0, 500, False),
        "priceStars": int_range(payload.get("priceStars", (existing or {}).get("priceStars")), "priceStars", 1, 9999),
        "stockMode": stock_mode,
        "stockQuantity": stock_quantity,
        "isVisible": bool(payload.get("isVisible", (existing or {}).get("isVisible", True))),
        "sortOrder": int_range(payload.get("sortOrder", (existing or {}).get("sortOrder", 100)), "sortOrder", 0, 999),
    }


@app.get("/api/store/items")
async def list_store_items(
    childId: str | None = Query(default=None),
    includeHidden: bool = Query(False),
    includeArchived: bool = Query(False),
    auth: AuthContext = Depends(current_auth),
) -> list[dict[str, Any]]:
    state = storage.load()
    child_id = auth.child_id if auth.role == "CHILD" else childId
    if child_id:
        ensure_child_access(state, auth, child_id)
    result = []
    for item in state["storeItems"].values():
        if item.get("householdId") != auth.household_id:
            continue
        if auth.role == "CHILD":
            if not item.get("isVisible") or item.get("archivedAt"):
                continue
        else:
            if not includeHidden and not item.get("isVisible"):
                continue
            if not includeArchived and item.get("archivedAt"):
                continue
        result.append(store_item_dto(state, item, child_id))
    result.sort(key=lambda item: (item.get("sortOrder", 100), item.get("title")))
    return result


@app.post("/api/store/items", status_code=201)
async def create_store_item(
    payload: dict[str, Any] = Body(...),
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    auth: AuthContext = Depends(parent_only),
) -> JSONResponse:
    def handler(state: dict[str, Any], conn: sqlite3.Connection) -> tuple[int, dict[str, Any]]:
        data = validate_store_item_payload(payload)
        item_id = new_id("reward")
        image_file_id = payload.get("imageFileId") or None
        if image_file_id:
            attach_file(state, image_file_id, auth.household_id, "PARENT", f"store-item:{item_id}:image")
        item = {
            "id": item_id,
            "householdId": auth.household_id,
            **data,
            "imageFileId": image_file_id,
            "archivedAt": None,
            "revision": 1,
            "createdAt": iso_now(),
            "updatedAt": iso_now(),
        }
        state["storeItems"][item_id] = item
        add_event(state, auth.household_id, "STORE_ITEM_UPDATED", None, {"itemId": item_id, "created": True}, "PARENT")
        return 201, store_item_dto(state, item)
    status_code, result, events = run_command(auth, "create-store-item", idempotency_key, handler)
    await broadcast_events(events)
    return JSONResponse(result, status_code=status_code)


@app.patch("/api/store/items/{item_id}")
async def update_store_item(item_id: str, payload: dict[str, Any] = Body(...), auth: AuthContext = Depends(parent_only)) -> dict[str, Any]:
    with storage.mutation() as (state, conn):
        item = state["storeItems"].get(item_id)
        if not item or item.get("householdId") != auth.household_id:
            raise AppError(404, "NOT_FOUND", "Товар не найден.")
        expected = payload.get("expectedRevision")
        if expected is not None and int(expected) != int(item.get("revision", 0)):
            raise AppError(409, "REVISION_CONFLICT", "Товар изменился.")
        data = validate_store_item_payload(payload, item)
        if data["stockMode"] == "LIMITED":
            outstanding = sum(1 for order in state["orders"].values() if order.get("itemId") == item_id and order.get("status") == "REQUESTED")
            if data["stockQuantity"] is not None and data["stockQuantity"] < 0:
                raise AppError(422, "VALIDATION_ERROR", "Некорректный остаток.")
            # stockQuantity stores currently available stock, so no additional outstanding invariant is needed.
        item.update(data)
        if payload.get("imageFileId"):
            old = item.get("imageFileId")
            attach_file(state, payload["imageFileId"], auth.household_id, "PARENT", f"store-item:{item_id}:image")
            item["imageFileId"] = payload["imageFileId"]
            orphan_file(state, old)
        if payload.get("removeImage"):
            orphan_file(state, item.get("imageFileId"))
            item["imageFileId"] = None
        item["revision"] += 1
        item["updatedAt"] = iso_now()
        add_event(state, auth.household_id, "STORE_ITEM_UPDATED", None, {"itemId": item_id}, "PARENT")
        return store_item_dto(state, item)


@app.post("/api/store/items/{item_id}/archive")
async def archive_store_item(
    item_id: str,
    payload: dict[str, Any] = Body(default={}),
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    auth: AuthContext = Depends(parent_only),
) -> JSONResponse:
    def handler(state: dict[str, Any], conn: sqlite3.Connection) -> tuple[int, dict[str, Any]]:
        item = state["storeItems"].get(item_id)
        if not item or item.get("householdId") != auth.household_id:
            raise AppError(404, "NOT_FOUND", "Товар не найден.")
        item["archivedAt"] = iso_now()
        item["isVisible"] = False
        item["archiveReason"] = trimmed(payload.get("reason"), "reason", 0, 500, False)
        item["revision"] += 1
        add_event(state, auth.household_id, "STORE_ITEM_UPDATED", None, {"itemId": item_id, "archived": True}, "PARENT")
        return 200, store_item_dto(state, item)
    status_code, result, events = run_command(auth, f"archive-store-item:{item_id}", idempotency_key, handler)
    await broadcast_events(events)
    return JSONResponse(result, status_code=status_code)


@app.post("/api/store/items/{item_id}/restore")
async def restore_store_item(
    item_id: str,
    payload: dict[str, Any] = Body(default={}),
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    auth: AuthContext = Depends(parent_only),
) -> JSONResponse:
    def handler(state: dict[str, Any], conn: sqlite3.Connection) -> tuple[int, dict[str, Any]]:
        item = state["storeItems"].get(item_id)
        if not item or item.get("householdId") != auth.household_id:
            raise AppError(404, "NOT_FOUND", "Товар не найден.")
        item["archivedAt"] = None
        item["isVisible"] = bool(payload.get("isVisible", True))
        item["revision"] += 1
        add_event(state, auth.household_id, "STORE_ITEM_UPDATED", None, {"itemId": item_id, "restored": True}, "PARENT")
        return 200, store_item_dto(state, item)
    status_code, result, events = run_command(auth, f"restore-store-item:{item_id}", idempotency_key, handler)
    await broadcast_events(events)
    return JSONResponse(result, status_code=status_code)


@app.post("/api/store/items/{item_id}/purchase", status_code=201)
async def purchase_store_item(
    item_id: str,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    auth: AuthContext = Depends(child_only),
) -> JSONResponse:
    def handler(state: dict[str, Any], conn: sqlite3.Connection) -> tuple[int, dict[str, Any]]:
        item = state["storeItems"].get(item_id)
        if not item or item.get("householdId") != auth.household_id:
            raise AppError(404, "NOT_FOUND", "Товар не найден.")
        if not item.get("isVisible") or item.get("archivedAt"):
            raise AppError(409, "INVALID_STATE_TRANSITION", "Товар недоступен.")
        if item.get("stockMode") == "LIMITED" and int(item.get("stockQuantity") or 0) <= 0:
            raise AppError(409, "OUT_OF_STOCK", "Товар закончился.")
        progress = state["progress"][auth.child_id]
        if int(progress["stars"]) < int(item["priceStars"]):
            raise AppError(409, "INSUFFICIENT_STARS", "Недостаточно звёзд.")
        order_id = new_id("order")
        order = {
            "id": order_id,
            "householdId": auth.household_id,
            "childProfileId": auth.child_id,
            "itemId": item_id,
            "itemSnapshot": {"title": item["title"], "description": item["description"], "imageFileId": item.get("imageFileId")},
            "priceStars": int(item["priceStars"]),
            "status": "REQUESTED",
            "createdAt": iso_now(),
            "fulfilledAt": None,
            "cancelledAt": None,
            "fulfillmentComment": None,
        }
        state["orders"][order_id] = order
        if item.get("stockMode") == "LIMITED":
            item["stockQuantity"] = int(item.get("stockQuantity") or 0) - 1
            item["revision"] += 1
        tx = apply_progress_delta(state, auth.household_id, auth.child_id, "REAL_REWARD_PURCHASE", order_id, 0, -int(item["priceStars"]))
        event = add_event(state, auth.household_id, "STORE_ORDER_CREATED", auth.child_id, {"orderId": order_id, "itemId": item_id}, "CHILD")
        for parent_id in state["households"][auth.household_id]["parentIds"]:
            notify(state, f"PARENT:{parent_id}", event, "Новый заказ", item["title"], "/parent/rewards")
        unlock_achievement(state, auth.household_id, auth.child_id, "FIRST_PURCHASE", "Первая покупка за звёзды")
        return 201, {"order": order, "progress": progress_dto(state, auth.child_id), "transaction": tx}
    status_code, result, events = run_command(auth, f"purchase-store-item:{item_id}", idempotency_key, handler)
    await broadcast_events(events)
    return JSONResponse(result, status_code=status_code)


@app.get("/api/store/orders")
async def list_orders(
    childId: str | None = Query(default=None),
    status: str | None = Query(default=None),
    cursor: str | None = Query(default=None),
    limit: int = Query(default=30, ge=1, le=100),
    auth: AuthContext = Depends(current_auth),
) -> dict[str, Any]:
    state = storage.load()
    child_id = auth.child_id if auth.role == "CHILD" else childId
    if not child_id:
        raise AppError(422, "VALIDATION_ERROR", "Выберите ребёнка.")
    ensure_child_access(state, auth, child_id)
    result = []
    for order in state["orders"].values():
        if order.get("childProfileId") != child_id:
            continue
        if status and order.get("status") != status:
            continue
        result.append(order)
    result.sort(key=lambda item: (item.get("createdAt", ""), item.get("id", "")), reverse=True)
    return cursor_page(result, cursor, limit)


@app.get("/api/store/orders/{order_id}")
async def get_order(order_id: str, auth: AuthContext = Depends(current_auth)) -> dict[str, Any]:
    state = storage.load()
    order = state["orders"].get(order_id)
    if not order:
        raise AppError(404, "NOT_FOUND", "Заказ не найден.")
    ensure_child_access(state, auth, order["childProfileId"])
    return order


@app.post("/api/store/orders/{order_id}/fulfill")
async def fulfill_order(
    order_id: str,
    payload: dict[str, Any] = Body(default={}),
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    auth: AuthContext = Depends(parent_only),
) -> JSONResponse:
    def handler(state: dict[str, Any], conn: sqlite3.Connection) -> tuple[int, dict[str, Any]]:
        order = state["orders"].get(order_id)
        if not order or order.get("householdId") != auth.household_id:
            raise AppError(404, "NOT_FOUND", "Заказ не найден.")
        if order.get("status") != "REQUESTED":
            raise AppError(409, "INVALID_STATE_TRANSITION", "Заказ уже обработан.")
        order["status"] = "FULFILLED"
        order["fulfilledAt"] = iso_now()
        order["fulfillmentComment"] = trimmed(payload.get("comment"), "comment", 0, 300, False)
        event = add_event(state, auth.household_id, "STORE_ORDER_FULFILLED", order["childProfileId"], {"orderId": order_id}, "PARENT")
        notify(state, f"CHILD:{order['childProfileId']}", event, "Награда выдана", order["itemSnapshot"]["title"], "/child/store")
        return 200, order
    status_code, result, events = run_command(auth, f"fulfill-order:{order_id}", idempotency_key, handler)
    await broadcast_events(events)
    return JSONResponse(result, status_code=status_code)


@app.post("/api/store/orders/{order_id}/cancel")
async def cancel_order(
    order_id: str,
    payload: dict[str, Any] = Body(default={}),
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    auth: AuthContext = Depends(parent_only),
) -> JSONResponse:
    def handler(state: dict[str, Any], conn: sqlite3.Connection) -> tuple[int, dict[str, Any]]:
        order = state["orders"].get(order_id)
        if not order or order.get("householdId") != auth.household_id:
            raise AppError(404, "NOT_FOUND", "Заказ не найден.")
        if order.get("status") == "CANCELLED":
            return 200, {"order": order, "progress": progress_dto(state, order["childProfileId"])}
        if order.get("status") != "REQUESTED":
            raise AppError(409, "INVALID_STATE_TRANSITION", "Этот заказ нельзя отменить.")
        order["status"] = "CANCELLED"
        order["cancelledAt"] = iso_now()
        order["cancelReason"] = trimmed(payload.get("reason"), "reason", 0, 500, False)
        item = state["storeItems"].get(order["itemId"])
        if item and item.get("stockMode") == "LIMITED":
            item["stockQuantity"] = min(99, int(item.get("stockQuantity") or 0) + 1)
            item["revision"] += 1
        apply_progress_delta(state, auth.household_id, order["childProfileId"], "STORE_REFUND", order_id, 0, int(order["priceStars"]))
        event = add_event(state, auth.household_id, "STORE_ORDER_CANCELLED", order["childProfileId"], {"orderId": order_id}, "PARENT")
        notify(state, f"CHILD:{order['childProfileId']}", event, "Заказ отменён", f"Возвращено {order['priceStars']} ⭐", "/child/store")
        return 200, {"order": order, "progress": progress_dto(state, order["childProfileId"])}
    status_code, result, events = run_command(auth, f"cancel-order:{order_id}", idempotency_key, handler)
    await broadcast_events(events)
    return JSONResponse(result, status_code=status_code)


def validate_artifact_payload(payload: dict[str, Any], existing: dict[str, Any] | None = None) -> dict[str, Any]:
    slot = payload.get("slot", (existing or {}).get("slot"))
    rarity = payload.get("rarity", (existing or {}).get("rarity", "COMMON"))
    if slot not in ARTIFACT_SLOTS:
        raise AppError(422, "VALIDATION_ERROR", "Выберите слот артефакта.")
    if rarity not in {"COMMON", "RARE", "EPIC", "LEGENDARY"}:
        raise AppError(422, "VALIDATION_ERROR", "Выберите редкость.")
    return {
        "title": trimmed(payload.get("title", (existing or {}).get("title")), "title", 1, 80, True),
        "description": trimmed(payload.get("description", (existing or {}).get("description")), "description", 0, 500, False),
        "slot": slot,
        "rarity": rarity,
        "priceStars": int_range(payload.get("priceStars", (existing or {}).get("priceStars")), "priceStars", 1, 9999),
        "requiredLevel": int_range(payload.get("requiredLevel", (existing or {}).get("requiredLevel", 1)), "requiredLevel", 1, 10),
        "isVisible": bool(payload.get("isVisible", (existing or {}).get("isVisible", True))),
        "sortOrder": int_range(payload.get("sortOrder", (existing or {}).get("sortOrder", 100)), "sortOrder", 0, 999),
        "disableEquippingForOwners": bool(payload.get("disableEquippingForOwners", (existing or {}).get("disableEquippingForOwners", False))),
    }


@app.get("/api/artifacts")
async def list_artifacts(
    childId: str | None = Query(default=None),
    includeHidden: bool = Query(False),
    includeArchived: bool = Query(False),
    auth: AuthContext = Depends(current_auth),
) -> list[dict[str, Any]]:
    state = storage.load()
    child_id = auth.child_id if auth.role == "CHILD" else childId
    if child_id:
        ensure_child_access(state, auth, child_id)
    result = []
    for item in state["artifacts"].values():
        if item.get("householdId") != auth.household_id:
            continue
        owned = child_id and item["id"] in state["ownedArtifacts"].get(child_id, [])
        if auth.role == "CHILD" and not owned:
            if not item.get("isVisible") or item.get("archivedAt"):
                continue
        else:
            if not includeHidden and not item.get("isVisible") and not owned:
                continue
            if not includeArchived and item.get("archivedAt") and not owned:
                continue
        result.append(artifact_dto(state, item, child_id))
    result.sort(key=lambda item: (item.get("sortOrder", 100), item.get("title")))
    return result


@app.post("/api/artifacts", status_code=201)
async def create_artifact(
    payload: dict[str, Any] = Body(...),
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    auth: AuthContext = Depends(parent_only),
) -> JSONResponse:
    def handler(state: dict[str, Any], conn: sqlite3.Connection) -> tuple[int, dict[str, Any]]:
        data = validate_artifact_payload(payload)
        artifact_id = new_id("artifact")
        image_file_id = payload.get("imageFileId") or None
        if image_file_id:
            attach_file(state, image_file_id, auth.household_id, "PARENT", f"artifact:{artifact_id}:image")
        item = {
            "id": artifact_id,
            "householdId": auth.household_id,
            **data,
            "imageFileId": image_file_id,
            "archivedAt": None,
            "revision": 1,
            "createdAt": iso_now(),
            "updatedAt": iso_now(),
        }
        state["artifacts"][artifact_id] = item
        add_event(state, auth.household_id, "ARTIFACT_UPDATED", None, {"artifactId": artifact_id, "created": True}, "PARENT")
        return 201, artifact_dto(state, item)
    status_code, result, events = run_command(auth, "create-artifact", idempotency_key, handler)
    await broadcast_events(events)
    return JSONResponse(result, status_code=status_code)


@app.patch("/api/artifacts/{artifact_id}")
async def update_artifact(artifact_id: str, payload: dict[str, Any] = Body(...), auth: AuthContext = Depends(parent_only)) -> dict[str, Any]:
    with storage.mutation() as (state, conn):
        item = state["artifacts"].get(artifact_id)
        if not item or item.get("householdId") != auth.household_id:
            raise AppError(404, "NOT_FOUND", "Артефакт не найден.")
        expected = payload.get("expectedRevision")
        if expected is not None and int(expected) != int(item.get("revision", 0)):
            raise AppError(409, "REVISION_CONFLICT", "Артефакт изменился.")
        item.update(validate_artifact_payload(payload, item))
        if payload.get("imageFileId"):
            old = item.get("imageFileId")
            attach_file(state, payload["imageFileId"], auth.household_id, "PARENT", f"artifact:{artifact_id}:image")
            item["imageFileId"] = payload["imageFileId"]
            orphan_file(state, old)
        if payload.get("removeImage"):
            orphan_file(state, item.get("imageFileId"))
            item["imageFileId"] = None
        item["revision"] += 1
        item["updatedAt"] = iso_now()
        add_event(state, auth.household_id, "ARTIFACT_UPDATED", None, {"artifactId": artifact_id}, "PARENT")
        return artifact_dto(state, item)


@app.post("/api/artifacts/{artifact_id}/archive")
async def archive_artifact(
    artifact_id: str,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    auth: AuthContext = Depends(parent_only),
) -> JSONResponse:
    def handler(state: dict[str, Any], conn: sqlite3.Connection) -> tuple[int, dict[str, Any]]:
        item = state["artifacts"].get(artifact_id)
        if not item or item.get("householdId") != auth.household_id:
            raise AppError(404, "NOT_FOUND", "Артефакт не найден.")
        item["archivedAt"] = iso_now()
        item["isVisible"] = False
        item["revision"] += 1
        return 200, artifact_dto(state, item)
    status_code, result, events = run_command(auth, f"archive-artifact:{artifact_id}", idempotency_key, handler)
    return JSONResponse(result, status_code=status_code)


@app.post("/api/artifacts/{artifact_id}/restore")
async def restore_artifact(
    artifact_id: str,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    auth: AuthContext = Depends(parent_only),
) -> JSONResponse:
    def handler(state: dict[str, Any], conn: sqlite3.Connection) -> tuple[int, dict[str, Any]]:
        item = state["artifacts"].get(artifact_id)
        if not item or item.get("householdId") != auth.household_id:
            raise AppError(404, "NOT_FOUND", "Артефакт не найден.")
        item["archivedAt"] = None
        item["isVisible"] = True
        item["revision"] += 1
        return 200, artifact_dto(state, item)
    status_code, result, events = run_command(auth, f"restore-artifact:{artifact_id}", idempotency_key, handler)
    return JSONResponse(result, status_code=status_code)


@app.post("/api/artifacts/{artifact_id}/purchase", status_code=201)
async def purchase_artifact(
    artifact_id: str,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    auth: AuthContext = Depends(child_only),
) -> JSONResponse:
    def handler(state: dict[str, Any], conn: sqlite3.Connection) -> tuple[int, dict[str, Any]]:
        item = state["artifacts"].get(artifact_id)
        if not item or item.get("householdId") != auth.household_id:
            raise AppError(404, "NOT_FOUND", "Артефакт не найден.")
        if item.get("archivedAt") or not item.get("isVisible"):
            raise AppError(409, "INVALID_STATE_TRANSITION", "Артефакт недоступен.")
        if artifact_id in state["ownedArtifacts"].get(auth.child_id, []):
            raise AppError(409, "INVALID_STATE_TRANSITION", "Артефакт уже куплен.")
        level = character_level(state["progress"][auth.child_id]["xp"])
        if level < int(item["requiredLevel"]):
            raise AppError(409, "INVALID_STATE_TRANSITION", "Нужен более высокий уровень персонажа.")
        if state["progress"][auth.child_id]["stars"] < int(item["priceStars"]):
            raise AppError(409, "INSUFFICIENT_STARS", "Недостаточно звёзд.")
        state["ownedArtifacts"].setdefault(auth.child_id, []).append(artifact_id)
        tx = apply_progress_delta(state, auth.household_id, auth.child_id, "ARTIFACT_PURCHASE", artifact_id, 0, -int(item["priceStars"]))
        event = add_event(state, auth.household_id, "ARTIFACT_PURCHASED", auth.child_id, {"artifactId": artifact_id}, "CHILD")
        for parent_id in state["households"][auth.household_id]["parentIds"]:
            notify(state, f"PARENT:{parent_id}", event, "Куплен артефакт", item["title"], "/parent/rewards")
        unlock_achievement(state, auth.household_id, auth.child_id, "FIRST_PURCHASE", "Первая покупка за звёзды")
        return 201, {"artifact": artifact_dto(state, item, auth.child_id), "progress": progress_dto(state, auth.child_id), "transaction": tx}
    status_code, result, events = run_command(auth, f"purchase-artifact:{artifact_id}", idempotency_key, handler)
    await broadcast_events(events)
    return JSONResponse(result, status_code=status_code)


@app.get("/api/children/{child_id}/artifacts")
async def child_artifacts(child_id: str, auth: AuthContext = Depends(current_auth)) -> dict[str, Any]:
    state = storage.load()
    ensure_child_access(state, auth, child_id)
    return {
        "owned": [artifact_dto(state, state["artifacts"][aid], child_id) for aid in state["ownedArtifacts"].get(child_id, []) if aid in state["artifacts"]],
        "equipped": character_dto(state, child_id)["equipment"],
    }


@app.post("/api/children/{child_id}/artifacts/{artifact_id}/equip")
async def equip_artifact(
    child_id: str,
    artifact_id: str,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    auth: AuthContext = Depends(child_only),
) -> JSONResponse:
    def handler(state: dict[str, Any], conn: sqlite3.Connection) -> tuple[int, dict[str, Any]]:
        ensure_child_access(state, auth, child_id)
        if child_id != auth.child_id:
            raise AppError(404, "NOT_FOUND", "Объект не найден.")
        artifact = state["artifacts"].get(artifact_id)
        if not artifact or artifact.get("householdId") != auth.household_id or artifact_id not in state["ownedArtifacts"].get(child_id, []):
            raise AppError(404, "NOT_FOUND", "Артефакт не найден в инвентаре.")
        if artifact.get("archivedAt") and artifact.get("disableEquippingForOwners"):
            raise AppError(409, "INVALID_STATE_TRANSITION", "Этот артефакт больше нельзя надевать.")
        level = character_level(state["progress"][child_id]["xp"])
        if level < int(artifact["requiredLevel"]):
            raise AppError(409, "INVALID_STATE_TRANSITION", "Уровень персонажа недостаточен.")
        character = state["characters"][child_id]
        character["equipped"][artifact["slot"]] = artifact_id
        character["revision"] += 1
        character["updatedAt"] = iso_now()
        add_event(state, auth.household_id, "ARTIFACT_EQUIPPED", child_id, {"artifactId": artifact_id, "slot": artifact["slot"]}, "CHILD")
        return 200, character_dto(state, child_id)
    status_code, result, events = run_command(auth, f"equip-artifact:{child_id}:{artifact_id}", idempotency_key, handler)
    await broadcast_events(events)
    return JSONResponse(result, status_code=status_code)


@app.post("/api/children/{child_id}/artifacts/{artifact_id}/unequip")
async def unequip_artifact(
    child_id: str,
    artifact_id: str,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    auth: AuthContext = Depends(child_only),
) -> JSONResponse:
    def handler(state: dict[str, Any], conn: sqlite3.Connection) -> tuple[int, dict[str, Any]]:
        ensure_child_access(state, auth, child_id)
        character = state["characters"][child_id]
        for slot, current_id in list(character["equipped"].items()):
            if current_id == artifact_id:
                character["equipped"][slot] = None
                add_event(state, auth.household_id, "ARTIFACT_UNEQUIPPED", child_id, {"artifactId": artifact_id, "slot": slot}, "CHILD")
        character["revision"] += 1
        character["updatedAt"] = iso_now()
        return 200, character_dto(state, child_id)
    status_code, result, events = run_command(auth, f"unequip-artifact:{child_id}:{artifact_id}", idempotency_key, handler)
    await broadcast_events(events)
    return JSONResponse(result, status_code=status_code)


@app.get("/api/children/{child_id}/character")
async def get_character(child_id: str, auth: AuthContext = Depends(current_auth)) -> dict[str, Any]:
    state = storage.load()
    ensure_child_access(state, auth, child_id)
    return character_dto(state, child_id)


@app.patch("/api/children/{child_id}/character")
async def update_character(
    child_id: str,
    payload: dict[str, Any] = Body(...),
    auth: AuthContext = Depends(child_only),
) -> dict[str, Any]:
    with storage.mutation() as (state, conn):
        ensure_child_access(state, auth, child_id)
        if child_id != auth.child_id:
            raise AppError(404, "NOT_FOUND", "Объект не найден.")
        character = state["characters"][child_id]
        expected = payload.get("expectedRevision")
        if expected is not None and int(expected) != int(character.get("revision", 0)):
            raise AppError(409, "REVISION_CONFLICT", "Персонаж изменился на другом устройстве.")
        if "name" in payload:
            character["name"] = trimmed(payload.get("name"), "name", 1, 40, True)
        if "motto" in payload:
            character["motto"] = trimmed(payload.get("motto"), "motto", 0, 120, False)
        if "frameColor" in payload:
            if payload["frameColor"] not in {"cyan", "blue", "violet", "pink", "green", "amber"}:
                raise AppError(422, "VALIDATION_ERROR", "Выберите цвет рамки.")
            character["frameColor"] = payload["frameColor"]
        if "basePlaceholderKey" in payload:
            if payload["basePlaceholderKey"] not in {"murzala-front", "murzala-portrait"}:
                raise AppError(422, "VALIDATION_ERROR", "Некорректный системный образ.")
            character["basePlaceholderKey"] = payload["basePlaceholderKey"]
        if payload.get("portraitFileId"):
            file_item = state["files"].get(payload["portraitFileId"])
            if not file_item or file_item.get("ownerChildId") != child_id:
                raise AppError(404, "NOT_FOUND", "Портрет не найден.")
            old = character.get("portraitFileId")
            attach_file(state, payload["portraitFileId"], auth.household_id, "CHILD", f"character:{child_id}:portrait")
            character["portraitFileId"] = payload["portraitFileId"]
            orphan_file(state, old)
        if payload.get("removePortrait"):
            orphan_file(state, character.get("portraitFileId"))
            character["portraitFileId"] = None
        character["revision"] += 1
        character["updatedAt"] = iso_now()
        add_event(state, auth.household_id, "CHARACTER_UPDATED", child_id, {}, "CHILD")
        return character_dto(state, child_id)


@app.get("/api/children/{child_id}/character/events")
async def character_events(child_id: str, auth: AuthContext = Depends(current_auth)) -> list[dict[str, Any]]:
    state = storage.load()
    ensure_child_access(state, auth, child_id)
    types = {"CHARACTER_LEVEL_CHANGED", "ARTIFACT_PURCHASED", "ARTIFACT_EQUIPPED", "ARTIFACT_UNEQUIPPED", "CHARACTER_UPDATED"}
    return [event for event in reversed(state["events"]) if event.get("childProfileId") == child_id and event.get("type") in types][:50]


# --- Files and protected graphic assets ------------------------------------------

def detect_mime(path: Path, original_name: str, declared: str | None) -> str:
    with path.open("rb") as handle:
        head = handle.read(64)
    if head.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if head.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if head.startswith(b"RIFF") and head[8:12] == b"WEBP":
        return "image/webp"
    if len(head) >= 12 and head[4:8] == b"ftyp" and head[8:12] in {b"heic", b"heix", b"hevc", b"hevx", b"mif1", b"msf1"}:
        return "image/heic"
    if head.startswith(b"%PDF"):
        return "application/pdf"
    if head.startswith(b"ID3") or (len(head) >= 2 and head[0] == 0xFF and head[1] & 0xE0 == 0xE0):
        return "audio/mpeg"
    if len(head) >= 12 and head[4:8] == b"ftyp":
        return "audio/mp4"
    if head.startswith(b"\x1aE\xdf\xa3"):
        return "audio/webm"
    try:
        sample = path.read_bytes()[:8192]
        sample.decode("utf-8")
        if b"\x00" not in sample:
            return "text/plain"
    except Exception:
        pass
    guessed, _ = mimetypes.guess_type(original_name)
    return guessed or declared or "application/octet-stream"


def process_graphic(file_dir: Path, original_path: Path) -> tuple[int, int, dict[str, Any]]:
    try:
        with Image.open(original_path) as image:
            image = ImageOps.exif_transpose(image)
            width, height = image.size
            if width < 128 or height < 128 or width > 8000 or height > 8000 or width * height > 40_000_000:
                raise AppError(422, "IMAGE_DIMENSIONS_INVALID", "Изображение должно быть от 128×128 до 8000×8000 и не более 40 Мп.")
            if image.mode not in {"RGB", "RGBA"}:
                image = image.convert("RGBA" if "A" in image.getbands() else "RGB")
            display = image.copy()
            display.thumbnail((1600, 1600), Image.Resampling.LANCZOS)
            display_path = file_dir / "display.webp"
            display.save(display_path, format="WEBP", quality=88, method=6)
            thumb = ImageOps.fit(image, (256, 256), method=Image.Resampling.LANCZOS, centering=(0.5, 0.5))
            thumb_path = file_dir / "thumbnail.webp"
            thumb.save(thumb_path, format="WEBP", quality=85, method=6)
            return width, height, {
                "display": {"path": str(display_path), "mime": "image/webp", "size": display_path.stat().st_size, "width": display.width, "height": display.height},
                "thumbnail": {"path": str(thumb_path), "mime": "image/webp", "size": thumb_path.stat().st_size, "width": 256, "height": 256},
            }
    except AppError:
        raise
    except Exception as exc:
        raise AppError(422, "IMAGE_PROCESSING_FAILED", "Изображение не удалось безопасно обработать.") from exc


def file_dto(item: dict[str, Any]) -> dict[str, Any]:
    result = {
        "id": item["id"],
        "purpose": item["purpose"],
        "originalName": item["originalName"],
        "mime": item["mime"],
        "size": item["size"],
        "status": item["status"],
        "processingStatus": item.get("processingStatus"),
        "width": item.get("width"),
        "height": item.get("height"),
        "createdAt": item["createdAt"],
        "thumbnailUrl": f"/api/files/{item['id']}/content?variant=thumbnail" if item.get("variants", {}).get("thumbnail") else None,
        "displayUrl": f"/api/files/{item['id']}/content?variant=display" if item.get("variants", {}).get("display") else None,
        "contentUrl": f"/api/files/{item['id']}/content?variant=original",
    }
    return result


def can_access_file(state: dict[str, Any], auth: AuthContext, item: dict[str, Any]) -> bool:
    if item.get("householdId") != auth.household_id:
        return False
    if auth.role == "PARENT":
        return True
    if item.get("status") == "TEMPORARY":
        return item.get("ownerChildId") == auth.child_id
    if item.get("status") != "ATTACHED":
        return False
    if item.get("ownerChildId") == auth.child_id:
        return True

    attached_to = str(item.get("attachedTo") or "")
    parts = attached_to.split(":")
    kind = parts[0] if parts else ""
    if kind == "skill" and len(parts) >= 2:
        return parts[1] == auth.child_id
    if kind in {"store-item", "artifact"}:
        return True
    if kind == "character" and len(parts) >= 2:
        return parts[1] == auth.child_id
    if kind == "assignment" and len(parts) >= 2:
        assignment = state["assignments"].get(parts[1])
        return bool(assignment and assignment.get("childProfileId") == auth.child_id)
    if kind == "message" and len(parts) >= 2:
        message_id = parts[1]
        return any(
            conversation.get("childProfileId") == auth.child_id
            and any(message.get("id") == message_id for message in conversation.get("messages", []))
            for conversation in state["conversations"].values()
        )
    if kind == "violation" and len(parts) >= 2:
        violation = state["violations"].get(parts[1])
        return bool(violation and violation.get("childProfileId") == auth.child_id)
    return False


@app.post("/api/files", status_code=201)
async def upload_file(
    request: Request,
    purpose: str = Form(...),
    file: UploadFile = File(...),
    clientId: str | None = Form(default=None),
    auth: AuthContext = Depends(current_auth),
) -> dict[str, Any]:
    consume_rate_limit(f"upload:{auth.actor_scope}", 120, 10)
    if purpose not in ALLOWED_PURPOSES:
        raise AppError(422, "VALIDATION_ERROR", "Некорректное назначение файла.")
    original_name = Path(file.filename or "file").name
    if original_name.lower().endswith(".svg") or (file.content_type or "").lower() == "image/svg+xml":
        raise AppError(422, "FILE_TYPE_NOT_ALLOWED", "SVG не принимается.")
    file_id = new_id("file")
    file_dir = UPLOADS_DIR / file_id
    file_dir.mkdir(parents=True, exist_ok=False)
    original_path = file_dir / "original.bin"
    size = 0
    sha = hashlib.sha256()
    try:
        with original_path.open("wb") as output:
            while True:
                chunk = await file.read(1024 * 1024)
                if not chunk:
                    break
                size += len(chunk)
                if size > MAX_FILE_BYTES:
                    raise AppError(413, "FILE_TOO_LARGE", "Файл больше 10 МБ.")
                sha.update(chunk)
                output.write(chunk)
        mime = detect_mime(original_path, original_name, file.content_type)
        allowed = {
            "image/jpeg",
            "image/png",
            "image/webp",
            "image/heic",
            "application/pdf",
            "text/plain",
            "audio/mpeg",
            "audio/mp4",
            "audio/webm",
        }
        if mime not in allowed:
            raise AppError(422, "FILE_TYPE_NOT_ALLOWED", "Этот тип файла не разрешён.")
        if purpose == "GRAPHIC_ASSET" and not mime.startswith("image/"):
            raise AppError(422, "FILE_TYPE_NOT_ALLOWED", "Для графики нужно изображение JPEG, PNG, WebP или HEIC.")
        width = height = None
        variants: dict[str, Any] = {}
        processing_status = None
        if purpose == "GRAPHIC_ASSET":
            width, height, variants = process_graphic(file_dir, original_path)
            processing_status = "READY"
        item = {
            "id": file_id,
            "householdId": auth.household_id,
            "ownerParentId": auth.parent_id if auth.role == "PARENT" else None,
            "ownerChildId": auth.child_id if auth.role == "CHILD" else None,
            "ownerRole": auth.role,
            "purpose": purpose,
            "originalName": original_name[:255],
            "originalPath": str(original_path),
            "mime": mime,
            "size": size,
            "sha256": sha.hexdigest(),
            "status": "TEMPORARY",
            "processingStatus": processing_status,
            "width": width,
            "height": height,
            "variants": variants,
            "clientId": clientId,
            "attachedTo": None,
            "createdAt": iso_now(),
        }
        with storage.mutation() as (state, conn):
            state["files"][file_id] = item
        return file_dto(item)
    except Exception:
        shutil.rmtree(file_dir, ignore_errors=True)
        raise
    finally:
        await file.close()


@app.get("/api/files/{file_id}")
async def get_file_metadata(file_id: str, auth: AuthContext = Depends(current_auth)) -> dict[str, Any]:
    state = storage.load()
    item = state["files"].get(file_id)
    if not item or not can_access_file(state, auth, item):
        raise AppError(404, "NOT_FOUND", "Файл не найден.")
    return file_dto(item)


@app.get("/api/files/{file_id}/content")
async def get_file_content(
    file_id: str,
    variant: str = Query(default="original"),
    auth: AuthContext = Depends(current_auth),
) -> FileResponse:
    state = storage.load()
    item = state["files"].get(file_id)
    if not item or not can_access_file(state, auth, item):
        raise AppError(404, "NOT_FOUND", "Файл не найден.")
    if variant == "original":
        path = Path(item["originalPath"])
        mime = item["mime"]
        filename = item["originalName"]
    elif variant in {"thumbnail", "display"}:
        info = item.get("variants", {}).get(variant)
        if not info:
            raise AppError(404, "NOT_FOUND", "Вариант файла не найден.")
        path = Path(info["path"])
        mime = info["mime"]
        filename = f"{variant}.webp"
    else:
        raise AppError(422, "VALIDATION_ERROR", "Некорректный вариант файла.")
    if not path.exists():
        raise AppError(404, "FILE_MISSING", "Файл временно недоступен.")
    disposition = "inline" if mime.startswith("image/") or mime == "application/pdf" or mime.startswith("audio/") else "attachment"
    return FileResponse(path, media_type=mime, filename=filename, content_disposition_type=disposition)


@app.delete("/api/files/{file_id}", status_code=204)
async def delete_file(file_id: str, auth: AuthContext = Depends(current_auth)) -> Response:
    with storage.mutation() as (state, conn):
        item = state["files"].get(file_id)
        if not item or item.get("householdId") != auth.household_id:
            raise AppError(404, "NOT_FOUND", "Файл не найден.")
        owner_matches = (auth.role == "PARENT" and item.get("ownerParentId") == auth.parent_id) or (auth.role == "CHILD" and item.get("ownerChildId") == auth.child_id)
        if not owner_matches or item.get("status") != "TEMPORARY":
            raise AppError(409, "INVALID_STATE_TRANSITION", "Можно удалить только собственный временный файл.")
        state["files"].pop(file_id, None)
        path = Path(item["originalPath"]).parent
    shutil.rmtree(path, ignore_errors=True)
    return Response(status_code=204)


@app.post("/api/files/{file_id}/abort", status_code=204)
async def abort_file(file_id: str, auth: AuthContext = Depends(current_auth)) -> Response:
    return await delete_file(file_id, auth)


@app.post("/api/files/cleanup")
async def cleanup_files(auth: AuthContext = Depends(parent_only)) -> dict[str, Any]:
    cutoff_temp = utc_now() - timedelta(hours=24)
    cutoff_orphan = utc_now() - timedelta(hours=24)
    removed: list[tuple[str, Path]] = []
    with storage.mutation() as (state, conn):
        for file_id, item in list(state["files"].items()):
            if item.get("householdId") != auth.household_id:
                continue
            created = parse_iso(item.get("createdAt")) or utc_now()
            orphaned = parse_iso(item.get("orphanedAt")) or utc_now()
            if (item.get("status") == "TEMPORARY" and created < cutoff_temp) or (item.get("status") == "ORPHANED" and orphaned < cutoff_orphan):
                removed.append((file_id, Path(item["originalPath"]).parent))
                state["files"].pop(file_id, None)
    for _, path in removed:
        shutil.rmtree(path, ignore_errors=True)
    return {"removedCount": len(removed)}


# --- Chat, notifications, progress dashboards and realtime -----------------------

def conversation_unread_count(conversation: dict[str, Any], role: str) -> int:
    last_read_id = conversation.get("read", {}).get(role)
    messages = conversation.get("messages", [])
    if not last_read_id:
        return sum(1 for message in messages if message.get("authorRole") != role and not message.get("deletedAt"))
    seen = False
    count = 0
    for message in messages:
        if seen and message.get("authorRole") != role and not message.get("deletedAt"):
            count += 1
        if message.get("id") == last_read_id:
            seen = True
    return count


def message_cursor_reaches(conversation: dict[str, Any], cursor_id: str | None, message_id: str) -> bool:
    if not cursor_id:
        return False
    ids = [item["id"] for item in conversation.get("messages", [])]
    try:
        return ids.index(cursor_id) >= ids.index(message_id)
    except ValueError:
        return False


def message_delivery_status(conversation: dict[str, Any], message: dict[str, Any]) -> str:
    recipient_role = "CHILD" if message.get("authorRole") == "PARENT" else "PARENT"
    if message_cursor_reaches(conversation, conversation.get("read", {}).get(recipient_role), message["id"]):
        return "READ"
    if message_cursor_reaches(conversation, conversation.get("delivered", {}).get(recipient_role), message["id"]):
        return "DELIVERED"
    return "SENT"


def safe_message(
    state: dict[str, Any],
    message: dict[str, Any],
    auth: AuthContext,
    conversation: dict[str, Any] | None = None,
) -> dict[str, Any]:
    if message.get("hiddenAt") and auth.role == "CHILD":
        return {
            "id": message["id"],
            "conversationId": message["conversationId"],
            "authorRole": message["authorRole"],
            "text": "Сообщение скрыто взрослым",
            "fileIds": [],
            "files": [],
            "replyToMessageId": None,
            "deletedAt": message.get("deletedAt"),
            "hiddenAt": message.get("hiddenAt"),
            "createdAt": message["createdAt"],
            "deliveryStatus": message_delivery_status(conversation, message) if conversation else "SENT",
        }
    result = dict(message)
    if message.get("deletedAt"):
        result["text"] = "Сообщение удалено"
        result["fileIds"] = []
    result["files"] = [file_dto(state["files"][fid]) for fid in result.get("fileIds", []) if fid in state["files"]]
    result["deliveryStatus"] = message_delivery_status(conversation, message) if conversation else "SENT"
    return result


@app.get("/api/conversations")
async def list_conversations(auth: AuthContext = Depends(current_auth)) -> list[dict[str, Any]]:
    state = storage.load()
    result = []
    child_ids = [auth.child_id] if auth.role == "CHILD" else state["households"][auth.household_id]["childIds"]
    for child_id in child_ids:
        child = state["children"].get(child_id)
        conversation = state["conversations"].get(child_id)
        if child and conversation:
            result.append(
                {
                    "id": conversation["id"],
                    "childProfileId": child_id,
                    "title": child["displayName"],
                    "unread": conversation_unread_count(conversation, auth.role),
                    "lastMessage": safe_message(state, conversation["messages"][-1], auth, conversation) if conversation["messages"] else None,
                }
            )
    return result


def conversation_for_id(state: dict[str, Any], conversation_id: str) -> dict[str, Any] | None:
    return next((conversation for conversation in state["conversations"].values() if conversation.get("id") == conversation_id), None)


@app.get("/api/conversations/{conversation_id}/messages")
async def get_messages(
    conversation_id: str,
    before: str | None = Query(default=None),
    after: str | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=100),
    auth: AuthContext = Depends(current_auth),
) -> dict[str, Any]:
    if before and after:
        raise AppError(422, "VALIDATION_ERROR", "Используйте только один cursor сообщений.")
    with storage.mutation() as (state, conn):
        conversation = conversation_for_id(state, conversation_id)
        if not conversation:
            raise AppError(404, "NOT_FOUND", "Чат не найден.")
        ensure_child_access(state, auth, conversation["childProfileId"])
        all_messages = conversation["messages"]
        visible_messages = all_messages
        next_before = None
        next_after = None
        if before:
            idx = next((i for i, message in enumerate(all_messages) if message["id"] == before), None)
            if idx is None:
                raise AppError(422, "VALIDATION_ERROR", "Cursor сообщений устарел.")
            visible_messages = all_messages[:idx]
            page = visible_messages[-limit:]
            next_before = page[0]["id"] if len(visible_messages) > len(page) and page else None
        elif after:
            idx = next((i for i, message in enumerate(all_messages) if message["id"] == after), None)
            if idx is None:
                raise AppError(422, "VALIDATION_ERROR", "Cursor сообщений устарел.")
            visible_messages = all_messages[idx + 1 :]
            page = visible_messages[:limit]
            next_after = page[-1]["id"] if len(visible_messages) > len(page) and page else None
        else:
            page = visible_messages[-limit:]
            next_before = page[0]["id"] if len(visible_messages) > len(page) and page else None

        if page:
            delivered = conversation.setdefault("delivered", {"PARENT": None, "CHILD": None})
            current = delivered.get(auth.role)
            ids = [message["id"] for message in all_messages]
            last_id = page[-1]["id"]
            if not current or current not in ids or ids.index(last_id) > ids.index(current):
                delivered[auth.role] = last_id
                add_event(
                    state,
                    auth.household_id,
                    "CHAT_DELIVERY_UPDATED",
                    conversation["childProfileId"],
                    {"conversationId": conversation_id, "role": auth.role, "lastDeliveredMessageId": last_id},
                    auth.role,
                )
        return {
            "items": [safe_message(state, message, auth, conversation) for message in page],
            "nextBefore": next_before,
            "nextAfter": next_after,
            "unread": conversation_unread_count(conversation, auth.role),
            "readReceipts": dict(conversation.get("read", {})),
            "deliveryReceipts": dict(conversation.get("delivered", {})),
        }


@app.post("/api/conversations/{conversation_id}/messages", status_code=201)
async def create_message(
    conversation_id: str,
    payload: dict[str, Any] = Body(...),
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    auth: AuthContext = Depends(current_auth),
) -> JSONResponse:
    client_message_id = trimmed(payload.get("clientMessageId"), "clientMessageId", 8, 120, True)
    effective_key = idempotency_key or client_message_id
    def handler(state: dict[str, Any], conn: sqlite3.Connection) -> tuple[int, dict[str, Any]]:
        conversation = conversation_for_id(state, conversation_id)
        if not conversation:
            raise AppError(404, "NOT_FOUND", "Чат не найден.")
        ensure_child_access(state, auth, conversation["childProfileId"])
        existing = next(
            (
                message
                for message in conversation["messages"]
                if message.get("clientMessageId") == client_message_id
                and message.get("authorRole") == auth.role
                and message.get("authorId") == (auth.parent_id or auth.child_id)
            ),
            None,
        )
        if existing:
            return 200, safe_message(state, existing, auth, conversation)
        text = trimmed(payload.get("text"), "text", 0, 2000, False)
        file_ids = [str(x) for x in payload.get("fileIds", [])]
        if not text and not file_ids:
            raise AppError(422, "VALIDATION_ERROR", "Введите текст или добавьте файл.")
        if len(file_ids) > 3:
            raise AppError(422, "VALIDATION_ERROR", "Можно приложить не более трёх файлов.")
        total = 0
        for file_id in file_ids:
            file_item = state["files"].get(file_id)
            owner_matches = file_item and (
                (auth.role == "PARENT" and file_item.get("ownerParentId") == auth.parent_id)
                or (auth.role == "CHILD" and file_item.get("ownerChildId") == auth.child_id)
            )
            if not owner_matches or file_item.get("purpose") != "CHAT_ATTACHMENT" or file_item.get("status") != "TEMPORARY":
                raise AppError(404, "NOT_FOUND", "Файл не найден.")
            total += int(file_item["size"])
        if total > 15 * 1024 * 1024:
            raise AppError(422, "FILE_TOO_LARGE", "Общий размер файлов превышает 15 МБ.")
        reply_to = payload.get("replyToMessageId") or None
        if reply_to and not any(message["id"] == reply_to for message in conversation["messages"]):
            raise AppError(422, "VALIDATION_ERROR", "Ответ относится к другому чату.")
        message_id = new_id("message")
        for file_id in file_ids:
            attach_file(state, file_id, auth.household_id, auth.role, f"message:{message_id}")
        message = {
            "id": message_id,
            "conversationId": conversation_id,
            "authorRole": auth.role,
            "authorId": auth.parent_id or auth.child_id,
            "text": text,
            "fileIds": file_ids,
            "replyToMessageId": reply_to,
            "clientMessageId": client_message_id,
            "deletedAt": None,
            "hiddenAt": None,
            "hiddenReason": None,
            "createdAt": iso_now(),
        }
        conversation["messages"].append(message)
        conversation["read"][auth.role] = message_id
        event = add_event(state, auth.household_id, "CHAT_MESSAGE_CREATED", conversation["childProfileId"], {"conversationId": conversation_id, "messageId": message_id}, auth.role)
        if auth.role == "CHILD":
            for parent_id in state["households"][auth.household_id]["parentIds"]:
                notify(state, f"PARENT:{parent_id}", event, "Новое сообщение", text[:90] or "Файл", "/parent/chat")
        else:
            notify(state, f"CHILD:{conversation['childProfileId']}", event, "Новое сообщение", text[:90] or "Файл", "/child/chat")
        return 201, safe_message(state, message, auth, conversation)
    status_code, result, events = run_command(auth, f"chat-message:{conversation_id}", effective_key, handler)
    await broadcast_events(events)
    return JSONResponse(result, status_code=status_code)


@app.post("/api/conversations/{conversation_id}/read")
async def mark_conversation_read(
    conversation_id: str,
    payload: dict[str, Any] = Body(...),
    auth: AuthContext = Depends(current_auth),
) -> dict[str, Any]:
    with storage.mutation() as (state, conn):
        conversation = conversation_for_id(state, conversation_id)
        if not conversation:
            raise AppError(404, "NOT_FOUND", "Чат не найден.")
        ensure_child_access(state, auth, conversation["childProfileId"])
        last_id = str(payload.get("lastReadMessageId", ""))
        ids = [message["id"] for message in conversation["messages"]]
        if last_id not in ids:
            raise AppError(422, "VALIDATION_ERROR", "Сообщение не найдено в чате.")
        current = conversation["read"].get(auth.role)
        if current and ids.index(last_id) <= ids.index(current):
            return {"lastReadMessageId": current, "unread": conversation_unread_count(conversation, auth.role)}
        conversation["read"][auth.role] = last_id
        conversation.setdefault("delivered", {"PARENT": None, "CHILD": None})[auth.role] = last_id
        add_event(state, auth.household_id, "CHAT_READ_UPDATED", conversation["childProfileId"], {"conversationId": conversation_id, "role": auth.role, "lastReadMessageId": last_id}, auth.role)
        return {"lastReadMessageId": last_id, "unread": 0}


@app.delete("/api/messages/{message_id}")
async def delete_message(message_id: str, auth: AuthContext = Depends(current_auth)) -> dict[str, Any]:
    with storage.mutation() as (state, conn):
        conversation = next((c for c in state["conversations"].values() if any(m["id"] == message_id for m in c["messages"])), None)
        if not conversation:
            raise AppError(404, "NOT_FOUND", "Сообщение не найдено.")
        ensure_child_access(state, auth, conversation["childProfileId"])
        message = next(m for m in conversation["messages"] if m["id"] == message_id)
        if message.get("authorId") != (auth.parent_id or auth.child_id):
            raise AppError(403, "FORBIDDEN", "Можно удалить только своё сообщение.")
        created = parse_iso(message["createdAt"]) or utc_now()
        if utc_now() - created > timedelta(minutes=15):
            raise AppError(409, "INVALID_STATE_TRANSITION", "Сообщение можно удалить только в течение 15 минут.")
        message["deletedAt"] = iso_now()
        message["text"] = ""
        event = add_event(state, auth.household_id, "CHAT_MESSAGE_DELETED", conversation["childProfileId"], {"messageId": message_id}, auth.role)
        return safe_message(state, message, auth, conversation)


@app.post("/api/messages/{message_id}/hide")
async def hide_message(message_id: str, payload: dict[str, Any] = Body(...), auth: AuthContext = Depends(parent_only)) -> dict[str, Any]:
    with storage.mutation() as (state, conn):
        conversation = next((c for c in state["conversations"].values() if any(m["id"] == message_id for m in c["messages"])), None)
        if not conversation:
            raise AppError(404, "NOT_FOUND", "Сообщение не найдено.")
        ensure_child_access(state, auth, conversation["childProfileId"])
        message = next(m for m in conversation["messages"] if m["id"] == message_id)
        message["hiddenAt"] = iso_now()
        message["hiddenReason"] = trimmed(payload.get("reason"), "reason", 1, 500, True)
        add_event(state, auth.household_id, "CHAT_MESSAGE_HIDDEN", conversation["childProfileId"], {"messageId": message_id}, "PARENT")
        return safe_message(state, message, auth, conversation)


@app.get("/api/notifications")
async def get_notifications(
    unreadOnly: bool = Query(False),
    cursor: str | None = Query(default=None),
    limit: int = Query(default=30, ge=1, le=100),
    auth: AuthContext = Depends(current_auth),
) -> dict[str, Any]:
    state = storage.load()
    key = f"{auth.role}:{auth.parent_id or auth.child_id}"
    items = state["notifications"].get(key, [])
    if unreadOnly:
        items = [item for item in items if not item.get("readAt")]
    result = list(reversed(items))
    return cursor_page(result, cursor, limit)


@app.post("/api/notifications/{notification_id}/read")
async def read_notification(notification_id: str, auth: AuthContext = Depends(current_auth)) -> dict[str, Any]:
    with storage.mutation() as (state, conn):
        key = f"{auth.role}:{auth.parent_id or auth.child_id}"
        item = next((item for item in state["notifications"].get(key, []) if item["id"] == notification_id), None)
        if not item:
            raise AppError(404, "NOT_FOUND", "Уведомление не найдено.")
        item["readAt"] = item.get("readAt") or iso_now()
        return item


@app.post("/api/notifications/read-all")
async def read_all_notifications(auth: AuthContext = Depends(current_auth)) -> dict[str, Any]:
    with storage.mutation() as (state, conn):
        key = f"{auth.role}:{auth.parent_id or auth.child_id}"
        count = 0
        for item in state["notifications"].get(key, []):
            if not item.get("readAt"):
                item["readAt"] = iso_now()
                count += 1
        return {"readCount": count}


def event_title(event: dict[str, Any]) -> str:
    labels = {
        "ASSIGNMENT_CREATED": "Назначено задание",
        "ASSIGNMENT_SUBMITTED": "Задание отправлено",
        "ASSIGNMENT_APPROVED": "Задание подтверждено",
        "ASSIGNMENT_RETURNED": "Задание возвращено",
        "ASSIGNMENT_DECLINED": "Сейчас не получается",
        "PROGRESS_UPDATED": "Изменился баланс",
        "GOAL_PROGRESS_UPDATED": "Продвинулась лестница",
        "GOAL_COMPLETED": "Цель завершена",
        "SKILL_LEVEL_CHANGED": "Изменился уровень скилла",
        "STORE_ORDER_CREATED": "Куплена награда",
        "STORE_ORDER_FULFILLED": "Награда выдана",
        "STORE_ORDER_CANCELLED": "Заказ отменён",
        "ARTIFACT_PURCHASED": "Куплен артефакт",
        "ARTIFACT_EQUIPPED": "Артефакт надет",
        "RULE_VIOLATION_APPLIED": "Применено семейное правило",
        "PARENT_VIOLATION_APPROVED": "Запрос по правилу подтверждён",
        "ACHIEVEMENT_UNLOCKED": "Открыто достижение",
        "CHAT_MESSAGE_CREATED": "Новое сообщение",
        "CHARACTER_LEVEL_CHANGED": "Изменился уровень персонажа",
    }
    return labels.get(event.get("type"), event.get("type", "Событие"))


@app.get("/api/children/{child_id}/progress")
async def progress_dashboard(
    child_id: str,
    dateFrom: str | None = Query(default=None),
    dateTo: str | None = Query(default=None),
    skill: str | None = Query(default=None),
    auth: AuthContext = Depends(current_auth),
) -> dict[str, Any]:
    state = storage.load()
    ensure_child_access(state, auth, child_id)
    if dateFrom and dateTo:
        try:
            start = date.fromisoformat(dateFrom)
            end = date.fromisoformat(dateTo)
            if end < start or (end - start).days > 366:
                raise ValueError
        except ValueError:
            raise AppError(422, "VALIDATION_ERROR", "Диапазон должен быть не больше 366 дней.")
    assignments = [item for item in state["assignments"].values() if item.get("childProfileId") == child_id]
    if dateFrom:
        assignments = [item for item in assignments if item.get("dueDate") >= dateFrom]
    if dateTo:
        assignments = [item for item in assignments if item.get("dueDate") <= dateTo]
    if skill:
        assignments = [item for item in assignments if item.get("skillKey") == skill]
    txs = [tx for tx in state["transactions"] if tx.get("childProfileId") == child_id]
    if dateFrom:
        txs = [tx for tx in txs if tx.get("createdAt", "")[:10] >= dateFrom]
    if dateTo:
        txs = [tx for tx in txs if tx.get("createdAt", "")[:10] <= dateTo]
    counts: dict[str, int] = {}
    for assignment in assignments:
        counts[assignment["status"]] = counts.get(assignment["status"], 0) + 1
    positive_xp = sum(max(0, int(tx.get("xpDelta", 0))) for tx in txs)
    positive_stars = sum(max(0, int(tx.get("starsDelta", 0))) for tx in txs)
    negative_xp = -sum(min(0, int(tx.get("xpDelta", 0))) for tx in txs)
    negative_stars = -sum(min(0, int(tx.get("starsDelta", 0))) for tx in txs)
    completed_goals = sum(
        1
        for goal in state["goals"].values()
        if goal.get("childProfileId") == child_id and goal.get("status") == "COMPLETED" and (not skill or goal.get("skillKey") == skill)
    )
    return {
        "generatedAt": iso_now(),
        "revision": state["progress"][child_id]["revision"],
        "progress": progress_dto(state, child_id),
        "earned": {"xp": positive_xp, "stars": positive_stars},
        "spentOrPenalized": {"xp": negative_xp, "stars": negative_stars},
        "streak": {"current": state["progress"][child_id]["currentStreak"], "max": state["progress"][child_id]["maxStreak"]},
        "assignmentCounts": counts,
        "skills": [skill_summary(state, child_id, key) for key in sorted(SKILL_KEYS, key=lambda key: state["skills"][child_id][key]["order"])],
        "completedGoals": completed_goals,
        "pendingOrders": sum(1 for order in state["orders"].values() if order.get("childProfileId") == child_id and order.get("status") == "REQUESTED"),
        "ownedArtifacts": len(state["ownedArtifacts"].get(child_id, [])),
        "equippedArtifacts": sum(1 for aid in state["characters"][child_id]["equipped"].values() if aid),
        "violations": sum(1 for violation in state["violations"].values() if violation.get("childProfileId") == child_id),
        "achievements": state["achievements"].get(child_id, []),
    }


@app.get("/api/children/{child_id}/achievements")
async def achievements(
    child_id: str,
    cursor: str | None = Query(default=None),
    limit: int = Query(default=30, ge=1, le=100),
    auth: AuthContext = Depends(current_auth),
) -> dict[str, Any]:
    state = storage.load()
    ensure_child_access(state, auth, child_id)
    result = sorted(state["achievements"].get(child_id, []), key=lambda item: (item["unlockedAt"], item["key"]), reverse=True)
    return cursor_page(result, cursor, limit, "key")


@app.get("/api/children/{child_id}/events")
async def child_events(
    child_id: str,
    type: str | None = Query(default=None),
    skillKey: str | None = Query(default=None),
    dateFrom: str | None = Query(default=None),
    dateTo: str | None = Query(default=None),
    cursor: str | None = Query(default=None),
    limit: int = Query(default=30, ge=1, le=100),
    auth: AuthContext = Depends(current_auth),
) -> dict[str, Any]:
    state = storage.load()
    ensure_child_access(state, auth, child_id)
    result = []
    for event in reversed(state["events"]):
        if event.get("childProfileId") not in {None, child_id}:
            continue
        if event.get("householdId") != auth.household_id:
            continue
        if type and event.get("type") != type:
            continue
        if skillKey and event.get("payload", {}).get("skillKey") != skillKey:
            continue
        if dateFrom and event.get("occurredAt", "")[:10] < dateFrom:
            continue
        if dateTo and event.get("occurredAt", "")[:10] > dateTo:
            continue
        safe = {
            "eventId": event["eventId"],
            "type": event["type"],
            "title": event_title(event),
            "occurredAt": event["occurredAt"],
            "actorRole": event.get("actorRole"),
            "payload": event.get("payload", {}),
            "revision": event.get("revision"),
        }
        result.append(safe)
    return cursor_page(result, cursor, limit, "eventId")


@app.websocket("/ws")
async def websocket_endpoint(websocket: WebSocket) -> None:
    row = get_session_by_token(websocket.cookies.get("ns_session"))
    if not row:
        await websocket.close(code=4401)
        return
    household_id = row["household_id"]
    await manager.connect(household_id, websocket)
    try:
        await websocket.send_json({"type": "connected", "occurredAt": iso_now()})
        while True:
            message = await websocket.receive_text()
            if message == "ping":
                await websocket.send_text("pong")
    except WebSocketDisconnect:
        await manager.disconnect(household_id, websocket)
    except Exception:
        await manager.disconnect(household_id, websocket)


@app.get("/api/dev/demo-credentials")
async def demo_credentials(request: Request) -> dict[str, Any]:
    client_host = request.client.host if request.client else ""
    if not DEMO_MODE or client_host not in {"127.0.0.1", "::1", "localhost"}:
        raise AppError(404, "NOT_FOUND", "Маршрут не найден.")
    return {
        "parent": {"email": "demo@luna.local", "password": "Parent12345"},
        "child": {"login": "murzala", "password": "Child12345"},
    }


app.mount("/assets", StaticFiles(directory=STATIC_DIR / "assets"), name="assets")


@app.get("/", response_class=HTMLResponse)
async def index() -> FileResponse:
    return FileResponse(STATIC_DIR / "index.html")


@app.get("/{path:path}", response_class=HTMLResponse)
async def spa_fallback(path: str) -> FileResponse:
    if path.startswith("api/"):
        raise AppError(404, "NOT_FOUND", "Маршрут не найден.")
    return FileResponse(STATIC_DIR / "index.html")


if __name__ == "__main__":
    import uvicorn

    uvicorn.run("main:app", host="0.0.0.0", port=int(os.getenv("PORT", "8000")), reload=False)
