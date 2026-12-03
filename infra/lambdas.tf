locals {
  extract_name = "${var.project}-extract"
  load_name    = "${var.project}-load"
  # Must match the database user created in sql/05_load_user.sql ("IAMR:<role name>").
  load_role_name = "${var.project}-load-lambda"
}

# ---- Packages: each Lambda is the flat contents of its src/<name>/ directory ----
data "archive_file" "extract" {
  type        = "zip"
  source_dir  = "${path.module}/../src/extract"
  output_path = "${path.module}/../build/extract.zip"
  excludes    = ["__pycache__"]
}

data "archive_file" "load" {
  type        = "zip"
  source_dir  = "${path.module}/../src/load"
  output_path = "${path.module}/../build/load.zip"
  excludes    = ["__pycache__"]
}

data "aws_iam_policy_document" "lambda_trust" {
  statement {
    actions = ["sts:AssumeRole"]
    principals {
      type        = "Service"
      identifiers = ["lambda.amazonaws.com"]
    }
  }
}

# Created here (not by Lambda on first run) so terraform destroy removes them too.
resource "aws_cloudwatch_log_group" "extract" {
  name              = "/aws/lambda/${local.extract_name}"
  retention_in_days = 7
}

resource "aws_cloudwatch_log_group" "load" {
  name              = "/aws/lambda/${local.load_name}"
  retention_in_days = 7
}

# ---- Extract Lambda: start.gg -> S3 ----
resource "aws_iam_role" "extract" {
  name               = "${var.project}-extract-lambda"
  assume_role_policy = data.aws_iam_policy_document.lambda_trust.json
}

resource "aws_iam_role_policy_attachment" "extract_logs" {
  role       = aws_iam_role.extract.name
  policy_arn = "arn:aws:iam::aws:policy/service-role/AWSLambdaBasicExecutionRole"
}

data "aws_iam_policy_document" "extract" {
  statement {
    actions   = ["s3:PutObject"]
    resources = ["${aws_s3_bucket.raw.arn}/raw/*"]
  }
  statement {
    actions   = ["secretsmanager:GetSecretValue"]
    resources = [aws_secretsmanager_secret.startgg.arn]
  }
}

resource "aws_iam_role_policy" "extract" {
  name   = "extract"
  role   = aws_iam_role.extract.id
  policy = data.aws_iam_policy_document.extract.json
}

resource "aws_lambda_function" "extract" {
  function_name    = local.extract_name
  role             = aws_iam_role.extract.arn
  runtime          = "python3.12"
  handler          = "extract_handler.lambda_handler"
  filename         = data.archive_file.extract.output_path
  source_code_hash = data.archive_file.extract.output_base64sha256
  timeout          = 900
  memory_size      = 256

  environment {
    variables = {
      BUCKET          = aws_s3_bucket.raw.id
      SECRET_ARN      = aws_secretsmanager_secret.startgg.arn
      MAX_TOURNAMENTS = tostring(var.max_tournaments)
    }
  }

  depends_on = [aws_cloudwatch_log_group.extract]
}

# ---- Load Lambda: S3 event -> Redshift COPY (no S3 permissions at all) ----
resource "aws_iam_role" "load" {
  name               = local.load_role_name
  assume_role_policy = data.aws_iam_policy_document.lambda_trust.json
}

resource "aws_iam_role_policy_attachment" "load_logs" {
  role       = aws_iam_role.load.name
  policy_arn = "arn:aws:iam::aws:policy/service-role/AWSLambdaBasicExecutionRole"
}

data "aws_iam_policy_document" "load" {
  statement {
    actions = [
      "redshift-data:BatchExecuteStatement",
      "redshift-data:ExecuteStatement",
      "redshift-serverless:GetCredentials",
    ]
    resources = [aws_redshiftserverless_workgroup.main.arn]
  }
  statement {
    # Data API only lets a caller describe its own statements.
    actions   = ["redshift-data:DescribeStatement"]
    resources = ["*"]
  }
}

resource "aws_iam_role_policy" "load" {
  name   = "load"
  role   = aws_iam_role.load.id
  policy = data.aws_iam_policy_document.load.json
}

resource "aws_lambda_function" "load" {
  function_name                  = local.load_name
  role                           = aws_iam_role.load.arn
  runtime                        = "python3.12"
  handler                        = "load_handler.lambda_handler"
  filename                       = data.archive_file.load.output_path
  source_code_hash               = data.archive_file.load.output_base64sha256
  timeout                        = 360
  memory_size                    = 128
  reserved_concurrent_executions = var.load_reserved_concurrency == null ? -1 : var.load_reserved_concurrency

  environment {
    variables = {
      WORKGROUP     = aws_redshiftserverless_workgroup.main.workgroup_name
      DATABASE      = aws_redshiftserverless_namespace.main.db_name
      COPY_ROLE_ARN = aws_iam_role.copy.arn
    }
  }

  # Tables and grants must exist before the first file can load.
  depends_on = [aws_cloudwatch_log_group.load, aws_redshiftdata_statement.ddl_07]
}

# ---- Trigger 1: S3 ObjectCreated on raw/melee/*.json -> load Lambda ----
resource "aws_lambda_permission" "s3_invoke_load" {
  statement_id   = "AllowS3Invoke"
  action         = "lambda:InvokeFunction"
  function_name  = aws_lambda_function.load.function_name
  principal      = "s3.amazonaws.com"
  source_arn     = aws_s3_bucket.raw.arn
  source_account = data.aws_caller_identity.current.account_id
}

resource "aws_s3_bucket_notification" "raw" {
  bucket = aws_s3_bucket.raw.id

  lambda_function {
    lambda_function_arn = aws_lambda_function.load.arn
    events              = ["s3:ObjectCreated:*"]
    filter_prefix       = "raw/melee/"
    filter_suffix       = ".json"
  }

  depends_on = [aws_lambda_permission.s3_invoke_load]
}

# ---- Trigger 2: EventBridge Scheduler -> extract Lambda ----
data "aws_iam_policy_document" "scheduler_trust" {
  statement {
    actions = ["sts:AssumeRole"]
    principals {
      type        = "Service"
      identifiers = ["scheduler.amazonaws.com"]
    }
    condition {
      test     = "StringEquals"
      variable = "aws:SourceAccount"
      values   = [data.aws_caller_identity.current.account_id]
    }
  }
}

resource "aws_iam_role" "scheduler" {
  name               = "${var.project}-scheduler"
  assume_role_policy = data.aws_iam_policy_document.scheduler_trust.json
}

data "aws_iam_policy_document" "scheduler" {
  statement {
    actions   = ["lambda:InvokeFunction"]
    resources = [aws_lambda_function.extract.arn]
  }
}

resource "aws_iam_role_policy" "scheduler" {
  name   = "invoke-extract"
  role   = aws_iam_role.scheduler.id
  policy = data.aws_iam_policy_document.scheduler.json
}

resource "aws_scheduler_schedule" "daily_extract" {
  name                = "${var.project}-extract"
  schedule_expression = var.schedule_expression

  flexible_time_window {
    mode = "OFF"
  }

  target {
    arn      = aws_lambda_function.extract.arn
    role_arn = aws_iam_role.scheduler.arn
    input    = jsonencode({})
  }
}
