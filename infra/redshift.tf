# ---- Role Redshift assumes to read S3 during COPY ... IAM_ROLE '<this ARN>' ----
data "aws_iam_policy_document" "copy_trust" {
  statement {
    actions = ["sts:AssumeRole"]
    principals {
      type        = "Service"
      identifiers = ["redshift.amazonaws.com", "redshift-serverless.amazonaws.com"]
    }
  }
}

resource "aws_iam_role" "copy" {
  name               = "${var.project}-redshift-copy"
  assume_role_policy = data.aws_iam_policy_document.copy_trust.json
}

data "aws_iam_policy_document" "copy_s3_read" {
  statement {
    actions   = ["s3:GetObject"]
    resources = ["${aws_s3_bucket.raw.arn}/raw/*"]
  }
  statement {
    actions   = ["s3:ListBucket"]
    resources = [aws_s3_bucket.raw.arn]
  }
}

resource "aws_iam_role_policy" "copy_s3_read" {
  name   = "s3-read-raw"
  role   = aws_iam_role.copy.id
  policy = data.aws_iam_policy_document.copy_s3_read.json
}

# ---- Redshift Serverless ----
resource "aws_redshiftserverless_namespace" "main" {
  namespace_name        = var.project
  db_name               = "dev"
  admin_username        = "melee_admin"
  manage_admin_password = true # Redshift generates the password and keeps it in Secrets Manager
  iam_roles             = [aws_iam_role.copy.arn]
  default_iam_role_arn  = aws_iam_role.copy.arn
}

resource "aws_redshiftserverless_workgroup" "main" {
  workgroup_name      = var.project
  namespace_name      = aws_redshiftserverless_namespace.main.namespace_name
  base_capacity       = var.base_capacity
  publicly_accessible = false
}

# ---- DDL, run once through the Data API as the admin user ----
# ExecuteStatement takes a single statement, so each file holds one; they're chained in order.
locals {
  ddl_workgroup = aws_redshiftserverless_workgroup.main.workgroup_name
  ddl_database  = aws_redshiftserverless_namespace.main.db_name
  ddl_secret    = aws_redshiftserverless_namespace.main.admin_password_secret_arn
}

resource "aws_redshiftdata_statement" "ddl_01" {
  workgroup_name = local.ddl_workgroup
  database       = local.ddl_database
  secret_arn     = local.ddl_secret
  sql            = file("${path.module}/sql/01_schema.sql")
}

resource "aws_redshiftdata_statement" "ddl_02" {
  workgroup_name = local.ddl_workgroup
  database       = local.ddl_database
  secret_arn     = local.ddl_secret
  sql            = file("${path.module}/sql/02_tournaments.sql")
  depends_on     = [aws_redshiftdata_statement.ddl_01]
}

resource "aws_redshiftdata_statement" "ddl_03" {
  workgroup_name = local.ddl_workgroup
  database       = local.ddl_database
  secret_arn     = local.ddl_secret
  sql            = file("${path.module}/sql/03_events.sql")
  depends_on     = [aws_redshiftdata_statement.ddl_02]
}

resource "aws_redshiftdata_statement" "ddl_04" {
  workgroup_name = local.ddl_workgroup
  database       = local.ddl_database
  secret_arn     = local.ddl_secret
  sql            = file("${path.module}/sql/04_sets.sql")
  depends_on     = [aws_redshiftdata_statement.ddl_03]
}

resource "aws_redshiftdata_statement" "ddl_05" {
  workgroup_name = local.ddl_workgroup
  database       = local.ddl_database
  secret_arn     = local.ddl_secret
  sql            = file("${path.module}/sql/05_load_user.sql")
  depends_on     = [aws_redshiftdata_statement.ddl_04]
}

resource "aws_redshiftdata_statement" "ddl_06" {
  workgroup_name = local.ddl_workgroup
  database       = local.ddl_database
  secret_arn     = local.ddl_secret
  sql            = file("${path.module}/sql/06_grant_schema.sql")
  depends_on     = [aws_redshiftdata_statement.ddl_05]
}

resource "aws_redshiftdata_statement" "ddl_07" {
  workgroup_name = local.ddl_workgroup
  database       = local.ddl_database
  secret_arn     = local.ddl_secret
  sql            = file("${path.module}/sql/07_grant_tables.sql")
  depends_on     = [aws_redshiftdata_statement.ddl_06]
}
