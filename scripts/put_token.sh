#!/usr/bin/env bash
# Copies STARTGG_API_TOKEN from .env into the Secrets Manager secret Terraform created.
# Keeps the token out of Terraform state; never prints it.
set -euo pipefail

cd "$(dirname "$0")/.."

if [[ ! -f .env ]]; then
  echo "error: .env not found in $(pwd)" >&2
  exit 1
fi

TOKEN="$(grep '^STARTGG_API_TOKEN=' .env | head -n1 | cut -d= -f2- | tr -d '\r"' || true)"
if [[ -z "$TOKEN" ]]; then
  echo "error: STARTGG_API_TOKEN is missing or empty in .env" >&2
  exit 1
fi

SECRET_ARN="$(terraform -chdir=infra output -raw startgg_secret_arn)"
aws secretsmanager put-secret-value --secret-id "$SECRET_ARN" --secret-string "$TOKEN" >/dev/null
echo "token stored"
