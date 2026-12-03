import json

import pytest

from startgg_client import StartggClient, StartggError


class FakePost:
    """Scripted transport: returns queued (status, body) and records requests."""

    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = []

    def __call__(self, body: bytes, headers: dict):
        self.calls.append((json.loads(body), headers))
        status, payload = self.responses.pop(0)
        return status, payload if isinstance(payload, bytes) else json.dumps(payload).encode()


def make(responses, **kw):
    post = FakePost(responses)
    sleeps = []
    kw.setdefault("clock", lambda: 1000.0)
    client = StartggClient("tok", post=post, sleep=sleeps.append, **kw)
    return client, post, sleeps


def test_query_sends_bearer_and_returns_data():
    client, post, _ = make([(200, {"data": {"x": 1}})])
    assert client.query("query{x}", {"a": 1}) == {"x": 1}
    body, headers = post.calls[0]
    assert headers["Authorization"] == "Bearer tok"
    assert body == {"query": "query{x}", "variables": {"a": 1}}


def test_query_raises_on_graphql_errors():
    client, _, _ = make([(200, {"errors": [{"message": "bad"}]})])
    with pytest.raises(StartggError, match="bad"):
        client.query("q", {})


def test_query_raises_on_other_http_status():
    client, _, _ = make([(401, b"unauthorized")])
    with pytest.raises(StartggError, match="401"):
        client.query("q", {})


def test_query_retries_429_then_succeeds():
    client, post, sleeps = make([(429, b""), (200, {"data": {}})])
    assert client.query("q", {}) == {}
    assert len(post.calls) == 2
    assert any(s >= 1 for s in sleeps)


def test_query_retries_5xx():
    client, post, _ = make([(502, b""), (200, {"data": {"ok": True}})])
    assert client.query("q", {}) == {"ok": True}
    assert len(post.calls) == 2


def test_query_gives_up_after_max_retries():
    client, _, _ = make([(429, b"")] * 3, max_retries=2)
    with pytest.raises(StartggError):
        client.query("q", {})


def test_throttle_sleeps_between_calls():
    times = iter([100.0, 100.0, 100.3, 100.3])
    client, _, sleeps = make([(200, {"data": {}}), (200, {"data": {}})],
                             clock=lambda: next(times), min_interval=0.8)
    client.query("q", {})
    client.query("q", {})
    assert sleeps and abs(sleeps[-1] - 0.5) < 1e-9


def _tpage(total, ids):
    return {"data": {"tournaments": {"pageInfo": {"totalPages": total},
                                     "nodes": [{"id": i, "events": []} for i in ids]}}}


def test_iter_tournaments_paginates():
    client, post, _ = make([(200, _tpage(2, [1, 2])), (200, _tpage(2, [3]))])
    assert [t["id"] for t in client.iter_tournaments(10, 20)] == [1, 2, 3]
    first, second = post.calls[0][0]["variables"], post.calls[1][0]["variables"]
    assert first["page"] == 1 and second["page"] == 2
    assert first["after"] == 10 and first["before"] == 20


def test_iter_tournaments_handles_null_nodes():
    client, _, _ = make([(200, {"data": {"tournaments": {"pageInfo": {"totalPages": 0}, "nodes": None}}})])
    assert list(client.iter_tournaments(10, 20)) == []


def test_iter_sets_paginates_and_handles_null_event():
    client, _, _ = make([(200, {"data": {"event": None}})])
    assert list(client.iter_sets(5)) == []
    page = lambda ids: {"data": {"event": {"sets": {"pageInfo": {"totalPages": 2},
                                                     "nodes": [{"id": i} for i in ids]}}}}
    client, post, _ = make([(200, page([1])), (200, page([2]))])
    assert [s["id"] for s in client.iter_sets(5)] == [1, 2]
    assert post.calls[1][0]["variables"] == {"eventId": 5, "page": 2, "perPage": 50}
