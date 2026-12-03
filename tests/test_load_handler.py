import pytest

import load_handler
from load_handler import LoadError, run_load


class FakeDataClient:
    """Each submit consumes the next list of statuses; describe_statement walks through it."""

    def __init__(self, runs):
        self.runs = [list(r) for r in runs]
        self.submitted = []
        self.current = None

    def batch_execute_statement(self, WorkgroupName, Database, Sqls):
        self.submitted.append({"WorkgroupName": WorkgroupName, "Database": Database, "Sqls": Sqls})
        self.current = self.runs.pop(0)
        return {"Id": f"stmt-{len(self.submitted)}"}

    def describe_statement(self, Id):
        status = self.current.pop(0) if len(self.current) > 1 else self.current[0]
        if isinstance(status, tuple):
            return {"Id": Id, "Status": status[0], "Error": status[1]}
        return {"Id": Id, "Status": status}


def call(client, **kw):
    sleeps = []
    kw.setdefault("poll_interval", 2)
    result = run_load(client, "wg", "dev", ["SELECT 1;"], sleep=sleeps.append, **kw)
    return result, sleeps


def test_run_load_polls_until_finished():
    client = FakeDataClient([["SUBMITTED", "STARTED", "FINISHED"]])
    sid, sleeps = call(client)
    assert sid == "stmt-1"
    assert sleeps == [2, 2]
    assert client.submitted[0] == {"WorkgroupName": "wg", "Database": "dev", "Sqls": ["SELECT 1;"]}


def test_run_load_raises_on_failure():
    client = FakeDataClient([[("FAILED", "S3ServiceException: Access Denied")]])
    with pytest.raises(LoadError, match="Access Denied"):
        call(client)
    assert len(client.submitted) == 1


def test_run_load_raises_on_abort():
    client = FakeDataClient([[("ABORTED", "")]])
    with pytest.raises(LoadError):
        call(client)


def test_run_load_retries_serializable_violation():
    client = FakeDataClient([[("FAILED", "ERROR: 1023 DETAIL: Serializable isolation violation on table")],
                             ["FINISHED"]])
    sid, _ = call(client)
    assert sid == "stmt-2" and len(client.submitted) == 2


def test_run_load_gives_up_after_max_attempts():
    err = ("FAILED", "Serializable isolation violation")
    client = FakeDataClient([[err], [err], [err]])
    with pytest.raises(LoadError, match="Serializable"):
        call(client, max_attempts=3)
    assert len(client.submitted) == 3


def test_run_load_times_out():
    client = FakeDataClient([["STARTED"]])
    with pytest.raises(LoadError, match="timeout"):
        call(client, timeout=5, poll_interval=2)


def s3_event(key, bucket="bkt"):
    return {"Records": [{"eventSource": "aws:s3", "s3": {"bucket": {"name": bucket}, "object": {"key": key}}}]}


def test_handler_builds_decoded_s3_uri(monkeypatch):
    client = FakeDataClient([["FINISHED"]])
    monkeypatch.setenv("WORKGROUP", "melee")
    monkeypatch.setenv("DATABASE", "dev")
    monkeypatch.setenv("COPY_ROLE_ARN", "arn:aws:iam::1:role/melee-redshift-copy")
    monkeypatch.setattr(load_handler.boto3, "client", lambda name, **kw: client)
    ids = load_handler.lambda_handler(s3_event("raw/melee/events/dt%3D2026-11-30/part-x.json"), None)
    assert ids == ["stmt-1"]
    copy_sql = client.submitted[0]["Sqls"][1]
    assert "s3://bkt/raw/melee/events/dt=2026-11-30/part-x.json" in copy_sql
    assert "arn:aws:iam::1:role/melee-redshift-copy" in copy_sql
    assert client.submitted[0]["WorkgroupName"] == "melee"
