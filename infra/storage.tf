resource "aws_s3_bucket" "raw" {
  bucket        = "${var.project}-raw-${data.aws_caller_identity.current.account_id}"
  force_destroy = true # practice project: destroy removes the data too
}

resource "aws_s3_bucket_public_access_block" "raw" {
  bucket                  = aws_s3_bucket.raw.id
  block_public_acls       = true
  block_public_policy     = true
  ignore_public_acls      = true
  restrict_public_buckets = true
}

resource "aws_s3_bucket_server_side_encryption_configuration" "raw" {
  bucket = aws_s3_bucket.raw.id
  rule {
    apply_server_side_encryption_by_default {
      sse_algorithm = "AES256"
    }
  }
}

# Only the secret's shell lives in Terraform. scripts/put_token.sh writes the value,
# so the token never appears in Terraform state.
resource "aws_secretsmanager_secret" "startgg" {
  name                    = "${var.project}/startgg-token"
  recovery_window_in_days = 0
}
