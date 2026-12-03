"""Minimal throttled client for the start.gg GraphQL API (stdlib only)."""
import json
import time
import urllib.error
import urllib.request
from typing import Callable, Iterator

ENDPOINT = "https://api.start.gg/gql/alpha"
MELEE_ID = 1

TOURNAMENTS_QUERY = """
query Tournaments($page:Int!,$perPage:Int!,$after:Timestamp!,$before:Timestamp!){
  tournaments(query:{page:$page,perPage:$perPage,sortBy:"startAt asc",
    filter:{past:true,videogameIds:[1],afterDate:$after,beforeDate:$before}}){
    pageInfo{totalPages}
    nodes{id name slug city countryCode startAt endAt numAttendees
      events(filter:{videogameId:[1]}){id name numEntrants startAt videogame{id}}}}}
"""

SETS_QUERY = """
query EventSets($eventId:ID!,$page:Int!,$perPage:Int!){
  event(id:$eventId){sets(page:$page,perPage:$perPage,sortType:STANDARD){
    pageInfo{totalPages}
    nodes{id round fullRoundText displayScore completedAt winnerId
      slots{entrant{id name} standing{stats{score{value}}}}}}}}
"""


class StartggError(Exception):
    pass


def _urllib_post(body: bytes, headers: dict) -> tuple[int, bytes]:
    req = urllib.request.Request(ENDPOINT, data=body, headers=headers, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            return resp.status, resp.read()
    except urllib.error.HTTPError as e:
        return e.code, e.read()


class StartggClient:
    def __init__(
        self,
        token: str,
        post: Callable[[bytes, dict], tuple[int, bytes]] | None = None,
        min_interval: float = 0.8,  # keeps us under start.gg's ~80 requests/min
        sleep: Callable[[float], None] = time.sleep,
        max_retries: int = 5,
        clock: Callable[[], float] = time.monotonic,
    ):
        self._token = token
        self._post = post or _urllib_post
        self._min_interval = min_interval
        self._sleep = sleep
        self._max_retries = max_retries
        self._clock = clock
        self._last: float | None = None

    def _throttle(self) -> None:
        now = self._clock()
        if self._last is not None and now - self._last < self._min_interval:
            self._sleep(self._min_interval - (now - self._last))
        self._last = self._clock()

    def query(self, query: str, variables: dict) -> dict:
        body = json.dumps({"query": query, "variables": variables}).encode()
        headers = {
            "Authorization": f"Bearer {self._token}",
            "Content-Type": "application/json",
            "User-Agent": "melee-pipeline/1.0",
        }
        for attempt in range(self._max_retries + 1):
            self._throttle()
            status, raw = self._post(body, headers)
            if status == 429 or status >= 500:
                if attempt < self._max_retries:
                    self._sleep(2 ** attempt)
                    continue
                raise StartggError(f"start.gg HTTP {status} after {attempt + 1} attempts")
            if status != 200:
                raise StartggError(f"start.gg HTTP {status}: {raw[:200]!r}")
            payload = json.loads(raw)
            if payload.get("errors"):
                raise StartggError("; ".join(e.get("message", str(e)) for e in payload["errors"]))
            return payload.get("data") or {}
        raise StartggError("unreachable")  # pragma: no cover

    def _paginate(self, query: str, variables: dict, path: Callable[[dict], dict | None]) -> Iterator[dict]:
        page, total = 1, 1
        while page <= total:
            conn = path(self.query(query, {**variables, "page": page}))
            if not conn:
                return
            total = (conn.get("pageInfo") or {}).get("totalPages") or 0
            yield from conn.get("nodes") or []
            page += 1

    def iter_tournaments(self, after_ts: int, before_ts: int, per_page: int = 20) -> Iterator[dict]:
        return self._paginate(
            TOURNAMENTS_QUERY,
            {"perPage": per_page, "after": after_ts, "before": before_ts},
            lambda d: d.get("tournaments"),
        )

    def iter_sets(self, event_id: int, per_page: int = 50) -> Iterator[dict]:
        return self._paginate(
            SETS_QUERY,
            {"eventId": event_id, "perPage": per_page},
            lambda d: (d.get("event") or {}).get("sets"),
        )
