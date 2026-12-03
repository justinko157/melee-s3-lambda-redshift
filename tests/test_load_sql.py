import pytest

import transform
from load_sql import COLUMNS, build_statements, table_for_key

L = "2026-12-02 06:00:00"


def test_columns_match_transform_rows():
    assert list(transform.tournament_row({}, L).keys()) == COLUMNS["tournaments"]
    assert list(transform.event_row({}, 1, L).keys()) == COLUMNS["events"]
    assert list(transform.set_row({"slots": []}, 1, L).keys()) == COLUMNS["sets"]


def test_table_for_key_plain():
    assert table_for_key("raw/melee/events/dt=2026-11-30/part-20261202T060000Z.json") == "events"


def test_table_for_key_decodes_url_encoding():
    assert table_for_key("raw/melee/sets/dt%3D2026-11-30/part-20261202T060000Z.json") == "sets"


@pytest.mark.parametrize("key", [
    "raw/melee/players/dt=2026-11-30/p.json",
    "raw/other/sets/dt=2026-11-30/p.json",
    "raw/melee/sets/p.json",
    "raw/melee/sets/dt=2026-11-30/p.csv",
    "raw/melee/sets/dt=2026-11-30/sub/p.json",
])
def test_table_for_key_rejects_unknown(key):
    with pytest.raises(ValueError):
        table_for_key(key)


def test_build_statements_uses_iam_role_and_stage():
    s = build_statements("sets", "s3://b/raw/melee/sets/dt=2026-11-30/p.json", "arn:aws:iam::1:role/r")
    assert len(s) == 4
    assert s[0] == "CREATE TEMP TABLE stage_sets (LIKE melee.sets);"
    assert s[1].startswith("COPY stage_sets FROM 's3://b/raw/melee/sets/dt=2026-11-30/p.json'")
    assert "IAM_ROLE 'arn:aws:iam::1:role/r'" in s[1] and "FORMAT JSON 'auto'" in s[1]
    assert "TIMEFORMAT 'auto'" in s[1] and "TRUNCATECOLUMNS" in s[1]
    assert s[2] == "DELETE FROM melee.sets USING stage_sets WHERE melee.sets.id = stage_sets.id;"
    assert s[3].startswith("INSERT INTO melee.sets (" + ", ".join(COLUMNS["sets"]) + ")")
    assert "ROW_NUMBER() OVER (PARTITION BY id ORDER BY loaded_at DESC)" in s[3]


def test_insert_derived_table_has_alias():
    # Redshift rejects "subquery in FROM must have an alias"
    s = build_statements("events", "s3://b/raw/melee/events/dt=2026-11-30/p.json", "arn:r")
    assert s[3].endswith(") AS dedup WHERE rn = 1;")


def test_build_statements_rejects_quote_in_uri():
    with pytest.raises(ValueError):
        build_statements("sets", "s3://b/raw/melee/sets/dt=2026-11-30/it's.json", "arn:r")
