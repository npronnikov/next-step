from __future__ import annotations

from typing import Any

from pydantic import BaseModel, ConfigDict, Field


def to_camel(value: str) -> str:
    first, *rest = value.split("_")
    return first + "".join(part.capitalize() for part in rest)


class ApiModel(BaseModel):
    """Strict public API model using the existing camelCase wire format."""

    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True, extra="forbid")

    def payload(self, *, exclude_unset: bool = False) -> dict[str, Any]:
        return self.model_dump(by_alias=True, exclude_unset=exclude_unset)


class RegisterRequest(ApiModel):
    parent_name: str
    email: str
    password: str
    household_name: str
    child_name: str
    child_login: str
    timezone: str
    privacy_accepted: bool
    remember_device: bool = True


class ParentLoginRequest(ApiModel):
    email: str
    password: str
    remember_device: bool = True
    device_name: str | None = None


class ChildLoginRequest(ApiModel):
    login: str
    password: str
    remember_device: bool = True
    device_name: str | None = None


class HouseholdUpdateRequest(ApiModel):
    name: str | None = None
    timezone: str | None = None
    expected_revision: int = Field(ge=0)


class ChildCreateRequest(ApiModel):
    display_name: str
    login: str
    short_name: str = ""
    timezone: str | None = None
    daily_focus_limit: int = Field(default=3, ge=1, le=10)


class ErrorResponse(ApiModel):
    status_code: int
    code: str
    message: str
    field_errors: dict[str, str] = Field(default_factory=dict)
    request_id: str
