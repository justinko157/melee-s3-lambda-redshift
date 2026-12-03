"""Extract Lambda: start.gg -> NDJSON files in S3.

Triggered by EventBridge Scheduler (payload {}: extracts yesterday, UTC) or invoked by hand
with {"start_date": "YYYY-MM-DD", "end_date": "YYYY-MM-DD"} to backfill.
"""
import logging
import os
from datetime import date, datetime, time, timedelta, timezone
from typing import Callable

import boto3
from botocore.exceptions import ClientError

from startgg_client import MELEE_ID, StartggClient
from transform import event_row, set_row, to_ndjson, tournament_row

log = logging.getLogger()
log.setLevel(logging.INFO)

MAX_SPAN_DAYS = 31
TIME_RESERVE_MS = 120_000  # stop fetching with 2 minutes left so the S3 writes still happen
TABLES = ("tournaments", "events", "sets")


def resolve_window(event: dict, now: datetime) -> tuple[date, date]:
    start_s, end_s = event.get("start_date"), event.get("end_date")
    if start_s is None and end_s is None:
        yesterday = (now.astimezone(timezone.utc) - timedelta(days=1)).date()
        return yesterday, yesterday
    if start_s is None or end_s is None:
        raise ValueError("give both start_date and end_date, or neither")
    start, end = date.fromisoformat(start_s), date.fromisoformat(end_s)
    if start > end:
        raise ValueError(f"start_date {start} is after end_date {end}")
    if (end - start).days + 1 > MAX_SPAN_DAYS:
        raise ValueError(f"window is longer than {MAX_SPAN_DAYS} days")
    return start, end


def s3_key(table: str, end: date, run_ts: str) -> str:
    return f"raw/melee/{table}/dt={end.isoformat()}/part-{run_ts}.json"


def _midnight(d: date) -> int:
    return int(datetime.combine(d, time.min, tzinfo=timezone.utc).timestamp())


def run_extract(client, put_object: Callable[[str, bytes], None], start: date, end: date,
                run_ts: str, loaded_at: str, max_tournaments: int,
                out_of_time: Callable[[], bool] = lambda: False) -> dict:
    lo, hi = _midnight(start), _midnight(end + timedelta(days=1))
    # start.gg filters on startAt, so look back a week to catch multi-day events ending in the window.
    after = _midnight(start - timedelta(days=7))
    out = {t: [] for t in TABLES}
    truncated = False

    for t in client.iter_tournaments(after, hi):
        end_at = t.get("endAt")
        if end_at is None or not (lo <= end_at < hi):
            continue
        if len(out["tournaments"]) >= max_tournaments or out_of_time():
            truncated = True
            break
        out["tournaments"].append(tournament_row(t, loaded_at))
        for e in t.get("events") or []:
            if (e.get("videogame") or {}).get("id") != MELEE_ID:
                continue
            out["events"].append(event_row(e, t["id"], loaded_at))
            for s in client.iter_sets(e["id"]):
                if s.get("completedAt") is not None:
                    out["sets"].append(set_row(s, e["id"], loaded_at))

    if truncated:
        log.warning("stopped early (max_tournaments=%d or Lambda time budget); window %s..%s truncated",
                    max_tournaments, start, end)

    keys = []
    for table in TABLES:
        if out[table]:
            key = s3_key(table, end, run_ts)
            put_object(key, to_ndjson(out[table]))
            keys.append(key)
            log.info("wrote %d rows to %s", len(out[table]), key)

    return {**{t: len(out[t]) for t in TABLES}, "keys": keys, "truncated": truncated}


def _get_token(secret_arn: str) -> str:
    try:
        return boto3.client("secretsmanager").get_secret_value(SecretId=secret_arn)["SecretString"]
    except ClientError as e:
        if e.response["Error"]["Code"] == "ResourceNotFoundException":
            raise RuntimeError("start.gg token not set — run scripts/put_token.sh") from e
        raise


def lambda_handler(event, context):
    now = datetime.now(timezone.utc)
    start, end = resolve_window(event or {}, now)
    bucket = os.environ["BUCKET"]
    token = _get_token(os.environ["SECRET_ARN"])
    s3 = boto3.client("s3")

    def put_object(key: str, body: bytes) -> None:
        s3.put_object(Bucket=bucket, Key=key, Body=body, ContentType="application/x-ndjson")

    log.info("extracting tournaments ending %s..%s", start, end)
    result = run_extract(
        StartggClient(token), put_object, start, end,
        run_ts=now.strftime("%Y%m%dT%H%M%SZ"),
        loaded_at=now.strftime("%Y-%m-%d %H:%M:%S"),
        max_tournaments=int(os.environ.get("MAX_TOURNAMENTS", "200")),
        out_of_time=lambda: context is not None
        and context.get_remaining_time_in_millis() < TIME_RESERVE_MS,
    )
    return {"start_date": start.isoformat(), "end_date": end.isoformat(), **result}
