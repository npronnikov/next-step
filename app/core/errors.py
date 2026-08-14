from __future__ import annotations

import re
from typing import Any


class AppError(Exception):
    """Stable application error translated by the HTTP boundary."""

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
        raise AppError(
            422,
            "VALIDATION_ERROR",
            "Проверьте поля формы.",
            {field: "10–128 символов, минимум одна буква и одна цифра"},
        )
    return value


def valid_login(value: str, field: str = "login") -> str:
    normalized = value.strip().lower()
    if not re.fullmatch(r"[a-z0-9._-]{3,32}", normalized):
        raise AppError(
            422,
            "VALIDATION_ERROR",
            "Проверьте поля формы.",
            {field: "3–32 латинских символа, цифры, точка, _ или -"},
        )
    return normalized


def valid_email(value: str, field: str = "email") -> str:
    normalized = value.strip().lower()
    if len(normalized) > 254 or not re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+", normalized):
        raise AppError(422, "VALIDATION_ERROR", "Проверьте поля формы.", {field: "Введите корректный email"})
    return normalized
