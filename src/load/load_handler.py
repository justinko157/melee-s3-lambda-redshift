"""Load Lambda: triggered by S3 ObjectCreated on raw/melee/*.json.

Runs COPY through the Redshift Data API. Redshift reads the file with its own IAM role
(COPY ... IAM_ROLE); this Lambda never reads S3 itself.
"""
import logging
import os
import time
from urllib.parse import unquote_plus

import boto3

from load_sql import build_statements, table_for_key

log = logging.getLogger()
log.setLevel(logging.INFO)

RETRYABLE = "Serializable isolation violation"


class LoadError(Exception):
    pass


def run_load(client, workgroup: str, database: str, sqls: list[str], sleep=time.sleep,
             poll_interval: float = 2.0, timeout: float = 300, max_attempts: int = 3) -> str:
    for attempt in range(1, max_attempts + 1):
        stmt_id = client.batch_execute_statement(
            WorkgroupName=workgroup, Database=database, Sqls=sqls)["Id"]
        waited = 0.0
        while True:
            desc = client.describe_statement(Id=stmt_id)
            status = desc["Status"]
            if status == "FINISHED":
                return stmt_id
            if status in ("FAILED", "ABORTED"):
                error = desc.get("Error") or status
                if RETRYABLE in error and attempt < max_attempts:
                    log.warning("statement %s hit a concurrent load; retry %d", stmt_id, attempt)
                    sleep(2 ** attempt)
                    break
                raise LoadError(f"statement {stmt_id} {status}: {error}")
            if waited >= timeout:
                raise LoadError(f"timeout waiting for statement {stmt_id}")
            sleep(poll_interval)
            waited += poll_interval
    raise LoadError("unreachable")  # pragma: no cover


def lambda_handler(event, context):
    client = boto3.client("redshift-data")
    workgroup, database = os.environ["WORKGROUP"], os.environ["DATABASE"]
    role_arn = os.environ["COPY_ROLE_ARN"]
    ids = []
    for record in event.get("Records", []):
        bucket = record["s3"]["bucket"]["name"]
        raw_key = record["s3"]["object"]["key"]
        table = table_for_key(raw_key)
        s3_uri = f"s3://{bucket}/{unquote_plus(raw_key)}"
        log.info("loading %s into melee.%s", s3_uri, table)
        stmt_id = run_load(client, workgroup, database, build_statements(table, s3_uri, role_arn))
        log.info("FINISHED %s (statement %s)", s3_uri, stmt_id)
        ids.append(stmt_id)
    return ids
