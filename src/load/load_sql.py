"""SQL for loading one S3 file into a melee.* table: stage -> COPY -> dedup -> delete/insert."""
import re
from urllib.parse import unquote_plus

COLUMNS: dict[str, list[str]] = {
    "tournaments": ["id", "name", "slug", "city", "country_code", "start_at", "end_at",
                    "num_attendees", "loaded_at"],
    "events": ["id", "tournament_id", "name", "num_entrants", "start_at", "loaded_at"],
    "sets": ["id", "event_id", "round_number", "full_round_text", "winner_entrant_id",
             "entrant1_id", "entrant1_name", "entrant1_score",
             "entrant2_id", "entrant2_name", "entrant2_score",
             "display_score", "completed_at", "loaded_at"],
}

_KEY_RE = re.compile(r"^raw/melee/(?P<table>[a-z_]+)/dt=\d{4}-\d{2}-\d{2}/[^/]+\.json$")


def table_for_key(key: str) -> str:
    """Map an S3 object key (URL-encoded, as S3 events deliver it) to its target table."""
    m = _KEY_RE.match(unquote_plus(key))
    if not m or m["table"] not in COLUMNS:
        raise ValueError(f"not a melee raw-data key: {key!r}")
    return m["table"]


def build_statements(table: str, s3_uri: str, iam_role_arn: str) -> list[str]:
    """Statements for one BatchExecuteStatement call (the Data API runs them as one transaction)."""
    if table not in COLUMNS:
        raise ValueError(f"unknown table {table!r}")
    if "'" in s3_uri or "'" in iam_role_arn:
        raise ValueError("quote characters are not allowed in the S3 URI or role ARN")
    target, stage = f"melee.{table}", f"stage_{table}"
    cols = ", ".join(COLUMNS[table])
    return [
        f"CREATE TEMP TABLE {stage} (LIKE {target});",
        f"COPY {stage} FROM '{s3_uri}' IAM_ROLE '{iam_role_arn}' "
        f"FORMAT JSON 'auto' TIMEFORMAT 'auto' TRUNCATECOLUMNS;",
        f"DELETE FROM {target} USING {stage} WHERE {target}.id = {stage}.id;",
        f"INSERT INTO {target} ({cols}) SELECT {cols} FROM ("
        f"SELECT *, ROW_NUMBER() OVER (PARTITION BY id ORDER BY loaded_at DESC) AS rn "
        f"FROM {stage}) AS dedup WHERE rn = 1;",
    ]
