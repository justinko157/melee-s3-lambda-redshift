"""Flatten start.gg GraphQL nodes into row dicts whose keys match Redshift columns."""
import json
from datetime import datetime, timezone


def ts(unix: int | None) -> str | None:
    """Unix seconds -> 'YYYY-MM-DD HH:MM:SS' (UTC)."""
    if unix is None:
        return None
    return datetime.fromtimestamp(unix, tz=timezone.utc).strftime("%Y-%m-%d %H:%M:%S")


def tournament_row(node: dict, loaded_at: str) -> dict:
    return {
        "id": node.get("id"),
        "name": node.get("name"),
        "slug": node.get("slug"),
        "city": node.get("city"),
        "country_code": node.get("countryCode"),
        "start_at": ts(node.get("startAt")),
        "end_at": ts(node.get("endAt")),
        "num_attendees": node.get("numAttendees"),
        "loaded_at": loaded_at,
    }


def event_row(node: dict, tournament_id: int, loaded_at: str) -> dict:
    return {
        "id": node.get("id"),
        "tournament_id": tournament_id,
        "name": node.get("name"),
        "num_entrants": node.get("numEntrants"),
        "start_at": ts(node.get("startAt")),
        "loaded_at": loaded_at,
    }


def _slot(slots: list, i: int) -> tuple:
    """(entrant_id, entrant_name, score) for slot i; Nones when missing (byes, empty slots)."""
    slot = slots[i] if i < len(slots) and slots[i] else {}
    entrant = slot.get("entrant") or {}
    score = (((slot.get("standing") or {}).get("stats") or {}).get("score") or {}).get("value")
    return entrant.get("id"), entrant.get("name"), score


def set_row(node: dict, event_id: int, loaded_at: str) -> dict:
    slots = node.get("slots") or []
    e1_id, e1_name, e1_score = _slot(slots, 0)
    e2_id, e2_name, e2_score = _slot(slots, 1)
    set_id = node.get("id")
    return {
        "id": None if set_id is None else str(set_id),
        "event_id": event_id,
        "round_number": node.get("round"),
        "full_round_text": node.get("fullRoundText"),
        "winner_entrant_id": node.get("winnerId"),
        "entrant1_id": e1_id,
        "entrant1_name": e1_name,
        "entrant1_score": e1_score,
        "entrant2_id": e2_id,
        "entrant2_name": e2_name,
        "entrant2_score": e2_score,
        "display_score": node.get("displayScore"),
        "completed_at": ts(node.get("completedAt")),
        "loaded_at": loaded_at,
    }


def to_ndjson(rows: list[dict]) -> bytes:
    """One JSON object per line — the shape Redshift COPY FORMAT JSON 'auto' expects."""
    return "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows).encode("utf-8")
