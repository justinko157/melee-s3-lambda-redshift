# Melee data pipeline: S3 + Lambda + Redshift `COPY`

A practice project for the classic AWS ingestion pattern. It pulls Super Smash Bros. Melee
tournament data from the [start.gg](https://start.gg) GraphQL API, lands it in S3, and
loads it into Redshift Serverless with `COPY ... IAM_ROLE`. All infrastructure is Terraform,
so a practice session is `apply` → play → `destroy`.

```
EventBridge Scheduler (daily 06:00 UTC)        ← trigger #1: time
   │  (or: aws lambda invoke with a date range = manual backfill)
   ▼
melee-extract Lambda ── start.gg GraphQL (token from Secrets Manager)
   │  writes newline-delimited JSON
   ▼
S3  s3://melee-raw-<account>/raw/melee/{tournaments|events|sets}/dt=YYYY-MM-DD/part-<run>.json
   │  S3 event: ObjectCreated, prefix raw/melee/, suffix .json   ← trigger #2: event
   ▼
melee-load Lambda ── Redshift Data API, one transaction:
                       CREATE TEMP TABLE stage (LIKE target)
                       COPY stage FROM 's3://...' IAM_ROLE '<melee-redshift-copy>' FORMAT JSON 'auto'
                       DELETE target rows that are in stage
                       INSERT deduplicated stage rows
```

Layout: `src/extract/` and `src/load/` (Lambda code, stdlib + boto3 only), `tests/`,
`infra/` (Terraform + `infra/sql/` DDL), `scripts/put_token.sh`.

Run the unit tests any time: `uv run pytest -q`

---

## Step 0 — one-time setup

1. **Create an AWS account** at <https://aws.amazon.com>. Turn on **MFA for the root user**
   (IAM console → *Security credentials*). After step 3 you stop using root.
2. **Set a budget alert before anything else:** Billing console → *Budgets* → *Create budget*
   → *Monthly cost budget*, $10, your email.
3. **Create your everyday admin login with IAM Identity Center** (no long-lived keys on your laptop):
   - Console, region **us-east-1** → *IAM Identity Center* → *Enable*.
   - *Users* → add yourself → accept the email invite and set a password + MFA.
   - *Permission sets* → create one from the predefined `AdministratorAccess`.
   - *AWS accounts* → select your account → *Assign users* → you + `AdministratorAccess`.
   - Copy the **AWS access portal URL** from the Identity Center dashboard.
4. **Tools** (already installed on this machine via scoop): `scoop install aws terraform`
5. **Connect the CLI:**
   ```bash
   aws configure sso          # SSO start URL = the portal URL; SSO region = the region where you
                              # enabled Identity Center (it can differ from us-east-1);
                              # default client region us-east-1; profile name: melee
                              # Run it in a real terminal window: it needs interactive prompts.
   echo 'export AWS_PROFILE=melee' >> ~/.bashrc
   # Git Bash rewrites arguments that start with "/" into Windows paths, which breaks
   # commands like `aws logs tail /aws/lambda/...`. This turns that off:
   echo 'export MSYS_NO_PATHCONV=1' >> ~/.bashrc
   source ~/.bashrc
   aws sts get-caller-identity   # shows your account and an AWSReservedSSO_AdministratorAccess role
   ```
6. **Check Redshift Serverless free-trial credit** — Redshift console; new accounts usually get it.

## Each practice session

```bash
aws sso login                                   # sessions expire; log in each time
terraform -chdir=infra init                     # first time only
terraform -chdir=infra apply                    # ~5–10 min (Redshift workgroup is the slow part)
bash scripts/put_token.sh                       # copies the start.gg token from .env into Secrets Manager
```

**Backfill a weekend** (manual trigger). `--cli-read-timeout` matters: the run can take
several minutes, and the CLI's 60-second default would time out and retry, invoking the
Lambda again.

```bash
aws lambda invoke --function-name melee-extract \
  --cli-binary-format raw-in-base64-out --cli-read-timeout 900 \
  --payload '{"start_date":"2026-11-28","end_date":"2026-11-29"}' out.json && cat out.json
```

First real run (2026-11-28..29): 60 tournaments, 70 events, 1,510 sets in ~80 s; each load ~7 s.
`out.json` shows counts per table, the S3 keys written, and `"truncated": true` if it hit the
per-run cap (`max_tournaments`, default 200) or the Lambda's time budget. The run stops
fetching with 2 minutes left so it can still write what it collected.

**Watch the event trigger fire:**

```bash
BUCKET=$(terraform -chdir=infra output -raw bucket_name)
aws s3 ls "s3://$BUCKET/raw/melee/" --recursive
aws logs tail /aws/lambda/melee-load --since 15m    # one "FINISHED s3://..." per file
```

**Query it:** Redshift console → *Query editor v2* → workgroup `melee` → *Create connection*
→ **AWS Secrets Manager**, then pick the secret named by
`terraform -chdir=infra output -raw admin_secret_arn` (database `dev`). That logs you in as
`melee_admin`, who owns the tables. Don't use *Federated user*: it logs you in as a new
database user created for your SSO role, which has no rights on `melee.*`, even though
you're an AWS admin. See the queries below.

**Show the loads are idempotent:** copying an object onto itself fires a new `ObjectCreated`
event, so the same file loads again. Row counts must not change.

```bash
KEY=$(aws s3 ls "s3://$BUCKET/raw/melee/sets/" --recursive | head -1 | awk '{print $4}')
aws s3 cp "s3://$BUCKET/$KEY" "s3://$BUCKET/$KEY" --metadata-directive REPLACE --metadata redo=1
aws logs tail /aws/lambda/melee-load --since 2m
# re-run SELECT COUNT(*) FROM melee.sets;  → same number
```

**Watch the schedule trigger fire** (optional): the default schedule is daily at 06:00 UTC,
which never happens in a short session, so shorten it:

```bash
terraform -chdir=infra apply -var 'schedule_expression=rate(10 minutes)'
aws logs tail /aws/lambda/melee-extract --follow
```

A scheduled run extracts *yesterday* (UTC). Set it back (plain `apply`) or just destroy.

**Tear down — every session:**

```bash
terraform -chdir=infra destroy
# Redshift only schedules its own admin-password secret for deletion. Remove it now,
# or the next apply can't reuse the name:
aws secretsmanager delete-secret --secret-id 'redshift!melee-melee_admin' --force-delete-without-recovery
```

This deletes everything, including the bucket, its data, and the log groups. The next
session's backfill pulls the data again.

### If the load Lambda gets "permission denied" on `melee.*`

The setup SQL pre-creates the database user `"IAMR:melee-load-lambda"`, which is the name Redshift
gives the load Lambda's IAM role. If Redshift names it differently in your account, run
`SELECT usename FROM pg_user;` in Query Editor v2 (connected with the admin secret), put the name you see into
`infra/sql/05–07`, and run `terraform apply` again (`-replace` the `ddl_05`…`ddl_07` statements).

## Example queries

```sql
-- How much landed?
SELECT 'tournaments' AS t, COUNT(*) FROM melee.tournaments
UNION ALL SELECT 'events', COUNT(*) FROM melee.events
UNION ALL SELECT 'sets', COUNT(*) FROM melee.sets;

-- Biggest tournaments in the window
SELECT name, city, country_code, num_attendees, end_at
FROM melee.tournaments ORDER BY num_attendees DESC NULLS LAST LIMIT 10;

-- Most set wins (entrant names are per-tournament tags, sponsor prefixes included)
SELECT CASE WHEN winner_entrant_id = entrant1_id THEN entrant1_name ELSE entrant2_name END AS player,
       COUNT(*) AS set_wins
FROM melee.sets
WHERE winner_entrant_id IS NOT NULL
GROUP BY 1 ORDER BY 2 DESC LIMIT 10;

-- DQs: a score of -1 means the entrant was disqualified
SELECT COUNT(*) FROM melee.sets WHERE entrant1_score = -1 OR entrant2_score = -1;
```

## IAM, explained

| Role | Trusted by | Can do | Why |
|---|---|---|---|
| `melee-redshift-copy` | `redshift.amazonaws.com`, `redshift-serverless.amazonaws.com` | `s3:GetObject` on `raw/*`, `s3:ListBucket` on the bucket | Attached to the Redshift namespace; `COPY ... IAM_ROLE '<arn>'` uses it. **Redshift reads S3 itself.** |
| `melee-extract-lambda` | `lambda.amazonaws.com` | `s3:PutObject` on `raw/*`, read the start.gg secret, write logs | Writes files; can't read them back or touch Redshift. |
| `melee-load-lambda` | `lambda.amazonaws.com` | Redshift Data API on the `melee` workgroup, `GetCredentials`, write logs | **No S3 access at all.** It only tells Redshift what to load. Inside the database it's the user `"IAMR:melee-load-lambda"`, with SELECT/INSERT/DELETE on `melee.*`. |
| `melee-scheduler` | `scheduler.amazonaws.com` (your account only) | `lambda:InvokeFunction` on `melee-extract` | Lets EventBridge Scheduler start the extract. |

S3 is allowed to invoke `melee-load` through a resource-based **Lambda permission** (principal
`s3.amazonaws.com`, restricted to this bucket and account). That's a permission on the
function, not a role.

## Interview talking points

- **"What triggered the Lambda?"**
  - **Extract:** EventBridge Scheduler (a cron expression), or a manual `invoke` for backfills.
  - **Load:** an S3 `ObjectCreated` event notification filtered to `raw/melee/*.json`.
  - Both invoke asynchronously, so on failure Lambda retries twice by itself.
- **Why does `COPY` use an IAM role instead of keys?** No secrets in SQL or code, credentials
  are temporary and rotate automatically, and the role grants only the S3 read Redshift needs.
- **Why doesn't the load Lambda read the file?** `COPY` is a parallel bulk load done by
  Redshift's compute. The Lambda only orchestrates through the Data API (no driver, no VPC,
  no open connection), so it stays small and has no S3 permissions.
- **Idempotency:**
  - S3 can deliver an event more than once, and backfills overlap.
  - Each load goes through a temp stage table, removes duplicate IDs (keeping the latest
    `loaded_at`), then deletes matching rows and inserts, all in one Data API transaction.
  - Loading the same file twice gives the same rows.
- **Concurrency:**
  - Two loads into one table at once can hit Redshift's *serializable isolation violation*.
    The load Lambda retries that error with backoff.
  - With a higher account concurrency limit you'd also set `load_reserved_concurrency = 1`.
- **Partitioning:** keys are `dt=YYYY-MM-DD/part-<run timestamp>.json`, so runs never overwrite
  each other and the layout also works with Athena or Spectrum.
- **Next step at scale (approach C):** put an SQS queue between S3 and the load Lambda. That
  gives you batching (one `COPY` with a manifest of many files), controlled concurrency, and
  a dead-letter queue for files that keep failing.

## Cost (approximate — check current pricing)

- **Redshift Serverless** is the only real cost: you pay per RPU-second while queries run
  (8 RPU minimum, 60-second minimum per query), roughly $0.36–0.38 per RPU-hour in
  us-east-1. A session with a few loads and some queries is usually **under $2**, and new
  accounts' free-trial credit covers it.
  An open Query Editor tab running queries keeps compute billing.
- **Lambda, S3, Secrets Manager ($0.40/secret-month, prorated), Scheduler, CloudWatch:**
  pennies per session.
- **Between sessions: $0**, as long as you ran `terraform destroy`.
