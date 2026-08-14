from __future__ import annotations

from typing import Any, Iterable


CHARACTER_LEVEL_THRESHOLDS = (0, 100, 250, 450, 700, 1000, 1400, 1850, 2350, 2900)


def character_level(xp: int) -> int:
    xp = max(0, int(xp))
    level = 1
    for index, threshold in enumerate(CHARACTER_LEVEL_THRESHOLDS, start=1):
        if xp >= threshold:
            level = index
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
