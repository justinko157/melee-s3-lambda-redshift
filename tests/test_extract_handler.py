import json
from datetime import date, datetime, timezone

import pytest
from botocore.exceptions import ClientError

import extract_handler
from extract_handler import resolve_window, run_extract, s3_key

UTC = timezone.utc
RUN_TS = "20261202T060000Z"
LOADED = "2026-12-02 06:00:00"


def unix(y, m, d, h=0):
    return int(datetime(y, m, d, h, tzinfo=UTC).timestamp())


def tourney(tid, end, events=None):
    return {"id": tid, "name": f"T{tid}", "slug": f"t/{tid}", "city": None, "countryCode": "US",
            "startAt": end - 3600, "endAt": end, "numAttendees": 10,
            "events": events if events is not None else [
                {"id": tid * 10, "name": "Melee Singles", "numEntrants": 8, "startAt": end - 3600,
                 "videogame": {"id": 1}}]}


def a_set(sid, completed=unix(2026, 11, 29, 20)):
    return {"id": sid, "round": 1, "fullRoundText": "W1", "displayScore": "A 2 - B 0",
            "completedAt": completed, "winnerId": 1,
            "slots": [{"entrant": {"id": 1, "name": "A"}, "standing": {"stats": {"score": {"value": 2}}}},
                      {"entrant": {"id": 2, "name": "B"}, "standing": {"stats": {"score": {"value": 0}}}}]}


class FakeClient:
    def __init__(self, tournaments, sets_by_event=None):
        self.tournaments = tournaments
        self.sets_by_event = sets_by_event or {}
        self.tournament_args = None
        self.set_calls = []

    def iter_tournaments(self, after_ts, before_ts):
        self.tournament_args = (after_ts, before_ts)
        return iter(self.tournaments)

    def iter_sets(self, event_id):
        self.set_calls.append(event_id)
        return iter(self.sets_by_event.get(event_id, [a_set(f"{event_id}-1")]))


def run(client, start=date(2026, 11, 29), end=date(2026, 11, 30), max_tournaments=25):
    written = {}
    result = run_extract(client, lambda k, b: written.__setitem__(k, b), start, end,
                         RUN_TS, LOADED, max_tournaments)
    return result, written


def rows(blob):
    return [json.loads(line) for line in blob.decode().splitlines()]


def test_resolve_window_default_is_yesterday():
    now = datetime(2026, 12, 2, 6, tzinfo=UTC)
    assert resolve_window({}, now) == (date(2026, 12, 1), date(2026, 12, 1))
    # EventBridge Scheduler sends the configured input ({}); other keys are ignored
    assert resolve_window({"source": "x"}, now) == (date(2026, 12, 1), date(2026, 12, 1))


def test_resolve_window_backfill():
    now = datetime(2026, 12, 2, 6, tzinfo=UTC)
    ev = {"start_date": "2026-11-28", "end_date": "2026-11-30"}
    assert resolve_window(ev, now) == (date(2026, 11, 28), date(2026, 11, 30))


@pytest.mark.parametrize("ev", [
    {"start_date": "2026-11-30", "end_date": "2026-11-28"},   # inverted
    {"start_date": "2026-10-01", "end_date": "2026-11-01"},   # 32 days
    {"start_date": "2026-11-30"},                             # half a range
])
def test_resolve_window_rejects_bad_ranges(ev):
    with pytest.raises(ValueError):
        resolve_window(ev, datetime(2026, 12, 2, tzinfo=UTC))


def test_s3_key():
    assert s3_key("sets", date(2026, 11, 30), RUN_TS) == \
        "raw/melee/sets/dt=2026-11-30/part-20261202T060000Z.json"


def test_run_extract_queries_widened_window():
    client = FakeClient([])
    run(client)
    assert client.tournament_args == (unix(2026, 11, 22), unix(2026, 12, 1))


def test_run_extract_filters_by_end_date():
    client = FakeClient([tourney(1, unix(2026, 11, 28, 23)),   # ends day before start: out
                         tourney(2, unix(2026, 11, 30, 23)),   # ends on end date: in
                         tourney(3, unix(2026, 12, 1, 1))])    # ends after end date: out
    result, written = run(client)
    assert result["tournaments"] == 1
    assert [r["id"] for r in rows(written[s3_key("tournaments", date(2026, 11, 30), RUN_TS)])] == [2]


def test_run_extract_writes_three_tables_in_order():
    result, written = run(FakeClient([tourney(1, unix(2026, 11, 29, 22))]))
    assert result["keys"] == [s3_key(t, date(2026, 11, 30), RUN_TS) for t in ("tournaments", "events", "sets")]
    assert list(written) == result["keys"]
    assert (result["tournaments"], result["events"], result["sets"]) == (1, 1, 1)
    set_rows = rows(written[result["keys"][2]])
    assert set_rows[0]["event_id"] == 10 and set_rows[0]["loaded_at"] == LOADED


def test_run_extract_skips_uncompleted_sets():
    client = FakeClient([tourney(1, unix(2026, 11, 29, 22))],
                        {10: [a_set("10-1"), a_set("preview_10_1", completed=None)]})
    result, written = run(client)
    assert result["sets"] == 1
    assert [r["id"] for r in rows(written[result["keys"][2]])] == ["10-1"]


def test_run_extract_drops_non_melee_events():
    events = [{"id": 10, "name": "Melee", "numEntrants": 8, "startAt": 1, "videogame": {"id": 1}},
              {"id": 11, "name": "Ultimate", "numEntrants": 8, "startAt": 1, "videogame": {"id": 1386}}]
    client = FakeClient([tourney(1, unix(2026, 11, 29, 22), events)])
    result, _ = run(client)
    assert result["events"] == 1 and client.set_calls == [10]


def test_run_extract_empty_window_writes_nothing():
    result, written = run(FakeClient([]))
    assert written == {}
    assert result == {"tournaments": 0, "events": 0, "sets": 0, "keys": [], "truncated": False}


def test_run_extract_caps_and_flags_truncated():
    client = FakeClient([tourney(i, unix(2026, 11, 29, 22)) for i in (1, 2, 3)])
    result, _ = run(client, max_tournaments=2)
    assert result["tournaments"] == 2 and result["truncated"] is True
    assert client.set_calls == [10, 20]


def test_run_extract_stops_when_out_of_time_and_still_writes():
    client = FakeClient([tourney(i, unix(2026, 11, 29, 22)) for i in (1, 2, 3)])
    checks = iter([False, False, True])
    written = {}
    result = run_extract(client, lambda k, b: written.__setitem__(k, b), date(2026, 11, 29),
                         date(2026, 11, 30), RUN_TS, LOADED, max_tournaments=200,
                         out_of_time=lambda: next(checks))
    assert result["tournaments"] == 2 and result["truncated"] is True
    assert len(written) == 3  # what was gathered before the deadline is still saved


def test_handler_missing_token_message(monkeypatch):
    class FakeSecrets:
        def get_secret_value(self, SecretId):
            raise ClientError({"Error": {"Code": "ResourceNotFoundException", "Message": "no value"}},
                              "GetSecretValue")

    monkeypatch.setenv("BUCKET", "b")
    monkeypatch.setenv("SECRET_ARN", "arn:secret")
    monkeypatch.setattr(extract_handler.boto3, "client",
                        lambda name, **kw: FakeSecrets() if name == "secretsmanager" else object())
    with pytest.raises(RuntimeError, match="put_token.sh"):
        extract_handler.lambda_handler({}, None)
