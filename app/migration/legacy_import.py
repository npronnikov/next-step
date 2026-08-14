from __future__ import annotations

import json
import sqlite3
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any, Iterable, Optional, TypeVar

from sqlalchemy.orm import Session

from app.core.time import parse_iso
from app.db import models


ModelT = TypeVar("ModelT")


def timestamp(value: Any, fallback: Optional[datetime] = None) -> datetime:
    parsed = parse_iso(str(value)) if value else None
    return parsed or fallback or datetime.now(timezone.utc)


def calendar_date(value: Any) -> Optional[date]:
    if not value:
        return None
    return date.fromisoformat(str(value)[:10])


def load_legacy_state(path: Path) -> tuple[dict[str, Any], list[sqlite3.Row], list[sqlite3.Row]]:
    connection = sqlite3.connect(path)
    connection.row_factory = sqlite3.Row
    try:
        row = connection.execute("SELECT json FROM app_state WHERE id=1").fetchone()
        if not row:
            raise RuntimeError(f"Legacy app_state not found in {path}")
        state = json.loads(row["json"])
        sessions = list(connection.execute("SELECT * FROM sessions"))
        password_tokens = list(connection.execute("SELECT * FROM password_tokens"))
        return state, sessions, password_tokens
    finally:
        connection.close()


def put(session: Session, instance: ModelT) -> ModelT:
    return session.merge(instance)


def import_legacy_database(session: Session, path: Path) -> dict[str, int]:
    state, legacy_sessions, legacy_password_tokens = load_legacy_state(path)
    counts: dict[str, int] = {}

    def count(name: str, amount: int = 1) -> None:
        counts[name] = counts.get(name, 0) + amount

    for item in state.get("households", {}).values():
        put(session, models.Household(
            id=item["id"],
            name=item["name"],
            timezone=item.get("timezone") or "UTC",
            revision=int(item.get("revision", 1)),
            created_at=timestamp(item.get("createdAt")),
            updated_at=timestamp(item.get("updatedAt"), timestamp(item.get("createdAt"))),
        ))
        count("households")
    session.flush()

    for item in state.get("parents", {}).values():
        put(session, models.ParentAccount(
            id=item["id"], household_id=item["householdId"],
            display_name=item.get("displayName") or "Родитель",
            email=item.get("email") or item.get("emailNormalized") or "",
            email_normalized=item.get("emailNormalized") or str(item.get("email", "")).lower(),
            password_hash=item.get("passwordHash") or "!migrated-without-password!",
            status=item.get("status") or "ACTIVE",
            created_at=timestamp(item.get("createdAt")), updated_at=timestamp(item.get("updatedAt")) if item.get("updatedAt") else None,
        ))
        count("parents")

    for item in state.get("children", {}).values():
        put(session, models.ChildProfile(
            id=item["id"], household_id=item["householdId"],
            display_name=item.get("displayName") or "Ребёнок", short_name=item.get("shortName") or "",
            login=item.get("login") or item.get("loginNormalized") or item["id"],
            login_normalized=item.get("loginNormalized") or str(item.get("login", item["id"])).lower(),
            password_hash=item.get("passwordHash"), timezone=item.get("timezone"),
            daily_focus_limit=int(item.get("dailyFocusLimit", 3)), status=item.get("status") or "ACTIVE",
            revision=int(item.get("revision", 1)), last_seen_at=timestamp(item.get("lastSeenAt")) if item.get("lastSeenAt") else None,
            created_at=timestamp(item.get("createdAt")), updated_at=timestamp(item.get("updatedAt")) if item.get("updatedAt") else None,
        ))
        count("children")
    session.flush()

    for child_id, item in state.get("progress", {}).items():
        child = state["children"].get(child_id, {})
        put(session, models.ChildProgress(
            child_id=child_id, household_id=child.get("householdId"), xp=int(item.get("xp", 0)),
            stars=int(item.get("stars", 0)), revision=int(item.get("revision", 1)),
            current_streak=int(item.get("currentStreak", 0)), max_streak=int(item.get("maxStreak", 0)),
            streak_settings=item.get("streakSettings") or {}, updated_at=timestamp(item.get("updatedAt")),
        ))
        count("progress")

    for child_id, skill_map in state.get("skills", {}).items():
        household_id = state["children"][child_id]["householdId"]
        for key, item in skill_map.items():
            put(session, models.SkillConfig(
                id=f"{child_id}:{key}", household_id=household_id, child_id=child_id, skill_key=key,
                name=item.get("displayName") or key, short_name=item.get("shortName") or key,
                description=item.get("description") or "", icon=item.get("icon") or "•",
                color=item.get("color") or "default", sort_order=int(item.get("order", 0)),
                thresholds=item.get("thresholds") or [], revision=int(item.get("revision", 1)),
            ))
            count("skills")

    for item in state.get("goals", {}).values():
        child_id = item["childProfileId"]
        household_id = state["children"][child_id]["householdId"]
        put(session, models.Goal(
            id=item["id"], household_id=household_id, child_id=child_id,
            skill_key=item.get("skillKey") or "", name=item.get("name") or "Цель",
            description=item.get("description") or "", private_note=item.get("privateNote") or "",
            ladder_name=item.get("ladderName") or "", status=item.get("status") or "ACTIVE",
            revision=int(item.get("revision", 1)), created_at=timestamp(item.get("createdAt")),
            updated_at=timestamp(item.get("updatedAt")) if item.get("updatedAt") else None,
        ))
        for position, step in enumerate(item.get("steps") or []):
            step_id = step.get("id") or f"{item['id']}:step:{position}"
            put(session, models.GoalStep(
                id=step_id, household_id=household_id, goal_id=item["id"],
                position=int(step.get("order", position)), title=step.get("title") or "Шаг",
                instruction=step.get("instruction") or "", completion_criterion=step.get("completionCriterion") or "",
                required_repetitions=int(step.get("requiredRepetitions", 1)),
                completed_repetitions=int((item.get("stepProgress") or {}).get(step_id, 0)),
                suggested_xp=int(step.get("suggestedXp", 0)), suggested_stars=int(step.get("suggestedStars", 0)),
            ))
            count("goal_steps")
        count("goals")
    session.flush()

    for item in state.get("series", {}).values():
        child_id = item["childProfileId"]
        put(session, models.AssignmentSeries(
            id=item["id"], household_id=item.get("householdId") or state["children"][child_id]["householdId"],
            child_id=child_id, creator_parent_id=item.get("creatorParentId"), status=item.get("status") or "ACTIVE",
            recurrence=item.get("recurrence") or {}, template=item.get("template") or {},
            revision=int(item.get("revision", 1)), created_at=timestamp(item.get("createdAt")),
            updated_at=timestamp(item.get("updatedAt")) if item.get("updatedAt") else None,
        ))
        count("series")

    for item in state.get("templates", {}).values():
        household_id = item.get("householdId") or next(iter(state["households"]))
        put(session, models.AssignmentTemplate(
            id=item["id"], household_id=household_id, creator_parent_id=item.get("creatorParentId"),
            title=item.get("title") or "Шаблон", status=item.get("status") or "ACTIVE", template=item,
            revision=int(item.get("revision", 1)), created_at=timestamp(item.get("createdAt")),
            updated_at=timestamp(item.get("updatedAt")) if item.get("updatedAt") else None,
        ))
        count("templates")
    session.flush()

    for item in state.get("assignments", {}).values():
        child_id = item["childProfileId"]
        household_id = state["children"][child_id]["householdId"]
        put(session, models.Assignment(
            id=item["id"], household_id=household_id, child_id=child_id,
            creator_parent_id=item.get("creatorParentId"), series_id=item.get("seriesId"), goal_id=item.get("goalId"),
            goal_step_id=item.get("ladderStepId"), type=item.get("type") or "GENERAL", skill_key=item.get("skillKey"),
            title=item.get("title") or "Задание", details=item.get("details") or "",
            completion_criterion=item.get("completionCriterion") or "", private_note=item.get("privateNote") or "",
            due_date=calendar_date(item.get("dueDate")) or date.today(), due_time=item.get("dueTime"),
            priority=item.get("priority") or "NORMAL", status=item.get("status") or "OPEN",
            xp_reward=int(item.get("xpReward", 0)), stars_reward=int(item.get("starsReward", 0)),
            requires_approval=bool(item.get("requiresApproval", True)), evidence_mode=item.get("evidenceMode") or "NONE",
            revision=int(item.get("revision", 1)), created_at=timestamp(item.get("createdAt")),
            updated_at=timestamp(item.get("updatedAt")) if item.get("updatedAt") else None,
        ))
        for index, submission in enumerate(item.get("submissionVersions") or [], start=1):
            version = int(submission.get("version", index))
            put(session, models.Submission(
                id=f"{item['id']}:submission:{version}", household_id=household_id,
                assignment_id=item["id"], child_id=child_id, version=version,
                comment=submission.get("childComment") or "", status=submission.get("status") or "PENDING",
                file_ids=submission.get("fileIds") or [], submitted_at=timestamp(submission.get("submittedAt")),
            ))
            count("submissions")
        count("assignments")
    session.flush()

    for item in state.get("rules", {}).values():
        child_id = item["childProfileId"]
        consequence = {key: item.get(key) for key in (
            "criterion", "examples", "xpPenalty", "starsPenalty", "resetStreak", "resetScope",
            "targetGoalId", "targetSkillKey", "requiresEvidence", "xpCompensation", "allowChildComment", "allowFiles",
        )}
        put(session, models.FamilyRule(
            id=item["id"], household_id=item.get("householdId") or state["children"][child_id]["householdId"],
            child_id=child_id, title=item.get("title") or "Правило", description=item.get("description") or "",
            target_role=item.get("targetRole") or "CHILD", status=item.get("status") or "ACTIVE",
            consequence=consequence, active_from=calendar_date(item.get("activeFrom")), active_until=calendar_date(item.get("activeUntil")),
            revision=int(item.get("revision", 1)), created_at=timestamp(item.get("createdAt")),
            updated_at=timestamp(item.get("updatedAt")) if item.get("updatedAt") else None,
        ))
        count("rules")
    session.flush()

    for item in state.get("violations", {}).values():
        child_id = item["childProfileId"]
        household_id = item.get("householdId") or state["children"][child_id]["householdId"]
        put(session, models.RuleViolation(
            id=item["id"], household_id=household_id, child_id=child_id, rule_id=item["ruleId"],
            status=item.get("status") or "PENDING", target_role=item.get("targetRole") or "CHILD",
            reason=item.get("reason") or item.get("comment") or "", snapshot=item,
            created_at=timestamp(item.get("createdAt")), resolved_at=timestamp(item.get("resolvedAt")) if item.get("resolvedAt") else None,
        ))
        count("violations")

    for item in state.get("storeItems", {}).values():
        put(session, models.StoreItem(
            id=item["id"], household_id=item["householdId"], name=item.get("title") or "Награда",
            description=item.get("description") or "", price=int(item.get("priceStars", 0)),
            status="ARCHIVED" if item.get("archivedAt") else "ACTIVE",
            inventory=item.get("stockQuantity") if item.get("stockMode") != "UNLIMITED" else None,
            image_file_id=item.get("imageFileId"), visibility={"isVisible": bool(item.get("isVisible", True)), "sortOrder": item.get("sortOrder", 0)},
            revision=int(item.get("revision", 1)), created_at=timestamp(item.get("createdAt")),
            updated_at=timestamp(item.get("updatedAt")) if item.get("updatedAt") else None,
        ))
        count("store_items")
    session.flush()

    for item in state.get("orders", {}).values():
        child_id = item["childProfileId"]
        put(session, models.StoreOrder(
            id=item["id"], household_id=item.get("householdId") or state["children"][child_id]["householdId"],
            child_id=child_id, item_id=item["itemId"], status=item.get("status") or "REQUESTED",
            price=int(item.get("priceStars", item.get("price", 0))), revision=int(item.get("revision", 1)),
            created_at=timestamp(item.get("createdAt")), updated_at=timestamp(item.get("updatedAt")) if item.get("updatedAt") else None,
        ))
        count("orders")

    for item in state.get("artifacts", {}).values():
        put(session, models.Artifact(
            id=item["id"], household_id=item["householdId"], name=item.get("title") or "Артефакт",
            description=item.get("description") or "", slot=item.get("slot") or "AURA", rarity=item.get("rarity") or "COMMON",
            price=int(item.get("priceStars", 0)), required_level=int(item.get("requiredLevel", 1)),
            status="ARCHIVED" if item.get("archivedAt") else "ACTIVE", image_file_id=item.get("imageFileId"),
            revision=int(item.get("revision", 1)), created_at=timestamp(item.get("createdAt")),
            updated_at=timestamp(item.get("updatedAt")) if item.get("updatedAt") else None,
        ))
        count("artifacts")
    session.flush()

    for child_id, owned_items in state.get("ownedArtifacts", {}).items():
        household_id = state["children"][child_id]["householdId"]
        for item in owned_items:
            artifact_id = item.get("artifactId") or item.get("id")
            put(session, models.OwnedArtifact(
                id=item.get("ownedArtifactId") or f"{child_id}:{artifact_id}", household_id=household_id,
                child_id=child_id, artifact_id=artifact_id, acquired_at=timestamp(item.get("acquiredAt")),
                equipped=bool(item.get("equipped", False)),
            ))
            count("owned_artifacts")

    for child_id, item in state.get("characters", {}).items():
        household_id = state["children"][child_id]["householdId"]
        put(session, models.CharacterProfile(
            child_id=child_id, household_id=household_id, name=item.get("name") or "Персонаж",
            motto=item.get("motto") or "", color=item.get("frameColor") or "violet",
            base=item.get("basePlaceholderKey") or "default", portrait_file_id=item.get("portraitFileId"),
            equipped=item.get("equipped") or {}, revision=int(item.get("revision", 1)), updated_at=timestamp(item.get("updatedAt")),
        ))
        for slot, artifact_id in (item.get("equipped") or {}).items():
            if artifact_id:
                put(session, models.EquippedArtifact(
                    id=f"{child_id}:{slot}", household_id=household_id, child_id=child_id,
                    artifact_id=artifact_id, slot=slot, equipped_at=timestamp(item.get("updatedAt")),
                ))
                count("equipped_artifacts")
        count("characters")
    session.flush()

    for item in state.get("conversations", {}).values():
        conversation_id = item["id"]
        household_id = item["householdId"]
        put(session, models.Conversation(
            id=conversation_id, household_id=household_id, child_id=item["childProfileId"],
            created_at=timestamp(item.get("createdAt")),
        ))
        for message in item.get("messages") or []:
            put(session, models.Message(
                id=message["id"], household_id=household_id, conversation_id=conversation_id,
                author_role=message.get("authorRole") or "SYSTEM", author_id=message.get("authorId") or "system",
                text=message.get("text") or "", file_ids=message.get("fileIds") or [],
                reply_to_message_id=message.get("replyToMessageId"), client_message_id=message.get("clientMessageId"),
                hidden_at=timestamp(message.get("hiddenAt")) if message.get("hiddenAt") else None,
                deleted_at=timestamp(message.get("deletedAt")) if message.get("deletedAt") else None,
                created_at=timestamp(message.get("createdAt")),
            ))
            count("messages")
        session.flush()
        for role in ("PARENT", "CHILD"):
            put(session, models.MessageReceipt(
                id=f"{conversation_id}:{role}", household_id=household_id, conversation_id=conversation_id,
                reader_role=role, delivered_message_id=(item.get("delivered") or {}).get(role),
                read_message_id=(item.get("read") or {}).get(role), updated_at=timestamp(item.get("updatedAt")),
            ))
            count("message_receipts")
        count("conversations")

    for item in state.get("files", {}).values():
        put(session, models.FileObject(
            id=item["id"], household_id=item["householdId"], owner_role=item.get("ownerRole") or "PARENT",
            owner_parent_id=item.get("ownerParentId"), owner_child_id=item.get("ownerChildId"),
            purpose=item.get("purpose") or "UNKNOWN", status=item.get("status") or "TEMPORARY",
            original_name=item.get("originalName") or "file", mime=item.get("mime") or "application/octet-stream",
            size=int(item.get("size", 0)), storage_key=item.get("originalPath") or item["id"],
            attached_to=item.get("attachedTo"), variants=item.get("variants") or {}, created_at=timestamp(item.get("createdAt")),
        ))
        count("files")

    for recipient_key, items in state.get("notifications", {}).items():
        actor_id = recipient_key.split(":", 1)[-1]
        actor = state.get("parents", {}).get(actor_id) or state.get("children", {}).get(actor_id) or {}
        household_id = actor.get("householdId")
        if not household_id:
            continue
        for item in items:
            put(session, models.Notification(
                id=item["id"], household_id=household_id, recipient_key=recipient_key,
                unique_key=item.get("uniqueKey") or item["id"], type=item.get("type") or "UNKNOWN",
                title=item.get("title") or "", body=item.get("body") or "", target=item.get("target") or "/",
                created_at=timestamp(item.get("createdAt")), read_at=timestamp(item.get("readAt")) if item.get("readAt") else None,
            ))
            count("notifications")

    for item in state.get("events", []):
        event_id = f"event_{item.get('eventId')}"
        occurred_at = timestamp(item.get("occurredAt"))
        put(session, models.DomainEvent(
            id=event_id, household_id=item["householdId"], child_id=item.get("childProfileId"),
            type=item.get("type") or "UNKNOWN", revision=item.get("revision"), actor_role=item.get("actorRole"),
            payload=item.get("payload") or {}, occurred_at=occurred_at,
        ))
        put(session, models.OutboxEvent(
            id=f"outbox_{event_id}", household_id=item["householdId"], event_id=event_id,
            event_type=item.get("type") or "UNKNOWN", payload=item, attempts=0,
            created_at=occurred_at, published_at=occurred_at,
        ))
        count("events")

    for index, item in enumerate(state.get("transactions", []), start=1):
        child_id = item.get("childProfileId") or item.get("childId")
        if not child_id or child_id not in state.get("children", {}):
            continue
        put(session, models.LedgerEntry(
            id=item.get("id") or f"legacy_transaction_{index}", household_id=state["children"][child_id]["householdId"],
            child_id=child_id, entry_type=item.get("type") or "LEGACY", source_id=item.get("sourceId") or str(index),
            xp_delta=int(item.get("xpDelta", 0)), stars_delta=int(item.get("starsDelta", 0)),
            balance_after=int(item.get("balanceAfter", item.get("starsAfter", 0))), actor_role=item.get("actorRole"),
            payload=item, created_at=timestamp(item.get("createdAt") or item.get("occurredAt")),
        ))
        count("ledger_entries")

    for child_id, items in state.get("achievements", {}).items():
        household_id = state["children"][child_id]["householdId"]
        for item in items:
            key = item.get("key") or item.get("id")
            put(session, models.Achievement(
                id=item.get("id") or f"{child_id}:{key}", household_id=household_id, child_id=child_id,
                achievement_key=key, title=item.get("title") or key, payload=item,
                unlocked_at=timestamp(item.get("unlockedAt") or item.get("createdAt")),
            ))
            count("achievements")

    for row in legacy_sessions:
        put(session, models.AuthSession(
            token_hash=row["token_hash"], household_id=row["household_id"], role=row["role"],
            parent_id=row["parent_id"], child_id=row["child_id"], device_name=row["device_name"],
            expires_at=timestamp(row["expires_at"]), last_seen_at=timestamp(row["last_seen_at"]),
            revoked_at=timestamp(row["revoked_at"]) if row["revoked_at"] else None,
            created_at=timestamp(row["created_at"]),
        ))
        count("sessions")

    for row in legacy_password_tokens:
        child = state.get("children", {}).get(row["child_id"])
        if not child:
            continue
        put(session, models.PasswordToken(
            token_hash=row["token_hash"], household_id=child["householdId"], child_id=row["child_id"],
            purpose=row["purpose"], expires_at=timestamp(row["expires_at"]),
            used_at=timestamp(row["used_at"]) if row["used_at"] else None,
            revoked_at=timestamp(row["revoked_at"]) if row["revoked_at"] else None,
            created_at=timestamp(row["created_at"]),
        ))
        count("password_tokens")

    session.flush()
    return counts
