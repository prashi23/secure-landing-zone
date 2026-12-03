# Daily cost-anomaly bot: EventBridge schedule -> Lambda -> Cost Explorer -> Claude -> Slack.

terraform {
  required_version = ">= 1.10" # native S3 state locking
  required_providers {
    aws = { source = "hashicorp/aws", version = "~> 5.80" }
  }
}

data "aws_caller_identity" "current" {}
data "aws_region" "current" {}

locals {
  log_group = "/aws/lambda/${var.name}-cost-bot"
  account   = data.aws_caller_identity.current.account_id
  region    = data.aws_region.current.name
}

# One customer-managed key for everything the bot stores: its secret, logs, env vars,
# dead-letter queue and schedule. About $1/month.
resource "aws_kms_key" "bot" {
  description             = "${var.name} cost bot data"
  enable_key_rotation     = true
  deletion_window_in_days = 7
  policy                  = data.aws_iam_policy_document.kms.json
}

resource "aws_kms_alias" "bot" {
  name          = "alias/${var.name}-cost-bot"
  target_key_id = aws_kms_key.bot.key_id
}

data "aws_iam_policy_document" "kms" {
  # checkov:skip=CKV_AWS_109:Standard key policy root statement; it delegates access to IAM policies.
  # checkov:skip=CKV_AWS_111:Same root statement; IAM policies (below) scope who can actually use the key.
  # checkov:skip=CKV_AWS_356:A key policy's Resource is always "*" (it means this key).
  statement {
    sid       = "AccountAdmin"
    actions   = ["kms:*"]
    resources = ["*"]
    principals {
      type        = "AWS"
      identifiers = ["arn:aws:iam::${local.account}:root"]
    }
  }
  statement {
    sid       = "CloudWatchLogsForThisLogGroup"
    actions   = ["kms:Encrypt*", "kms:Decrypt*", "kms:ReEncrypt*", "kms:GenerateDataKey*", "kms:Describe*"]
    resources = ["*"]
    principals {
      type        = "Service"
      identifiers = ["logs.${local.region}.amazonaws.com"]
    }
    condition {
      test     = "ArnEquals"
      variable = "kms:EncryptionContext:aws:logs:arn"
      values   = ["arn:aws:logs:${local.region}:${local.account}:log-group:${local.log_group}"]
    }
  }
}

resource "aws_secretsmanager_secret" "bot" {
  # checkov:skip=CKV2_AWS_57:Holds third-party API keys (Anthropic, Slack) that cannot be rotated automatically.
  name        = "${var.name}/cost-bot"
  kms_key_id  = aws_kms_key.bot.arn
  description = "JSON: {\"anthropic_api_key\": \"...\", \"slack_webhook_url\": \"...\"}. Set the value by hand, never in Terraform."
}

data "aws_iam_policy_document" "assume" {
  statement {
    actions = ["sts:AssumeRole"]
    principals {
      type        = "Service"
      identifiers = ["lambda.amazonaws.com"]
    }
  }
}

resource "aws_iam_role" "bot" {
  name               = "${var.name}-cost-bot"
  assume_role_policy = data.aws_iam_policy_document.assume.json
}

data "aws_iam_policy_document" "bot" {
  statement {
    sid       = "ReadCosts"
    actions   = ["ce:GetCostAndUsage"]
    resources = ["*"] # Cost Explorer has no resource-level permissions
  }
  statement {
    sid       = "ReadOwnSecret"
    actions   = ["secretsmanager:GetSecretValue"]
    resources = [aws_secretsmanager_secret.bot.arn]
  }
  statement {
    sid       = "UseOwnKey"
    actions   = ["kms:Decrypt", "kms:GenerateDataKey"]
    resources = [aws_kms_key.bot.arn]
  }
  statement {
    sid       = "DeadLetter"
    actions   = ["sqs:SendMessage"]
    resources = [aws_sqs_queue.dlq.arn]
  }
  statement {
    sid       = "Tracing"
    actions   = ["xray:PutTraceSegments", "xray:PutTelemetryRecords"]
    resources = ["*"] # X-Ray has no resource-level permissions
  }
  statement {
    sid       = "Logs"
    actions   = ["logs:CreateLogStream", "logs:PutLogEvents"]
    resources = ["${aws_cloudwatch_log_group.bot.arn}:*"]
  }
}

resource "aws_iam_role_policy" "bot" {
  role   = aws_iam_role.bot.id
  policy = data.aws_iam_policy_document.bot.json
}

resource "aws_cloudwatch_log_group" "bot" {
  name              = local.log_group
  retention_in_days = 365
  kms_key_id        = aws_kms_key.bot.arn
}

# Failed async invocations (after Lambda's two retries) land here instead of vanishing.
resource "aws_sqs_queue" "dlq" {
  name                      = "${var.name}-cost-bot-dlq"
  message_retention_seconds = 1209600 # 14 days, the maximum
  kms_master_key_id         = aws_kms_key.bot.arn
}

resource "aws_lambda_function" "bot" {
  # checkov:skip=CKV_AWS_117:Only calls public APIs (Cost Explorer, Anthropic, Slack); a VPC would add NAT cost and no isolation.
  # checkov:skip=CKV_AWS_272:The zip is built from this repo in CI; Lambda code signing is on the roadmap.
  # checkov:skip=CKV_AWS_115:Reserved concurrency fails on new accounts (limit 10); the bot runs once a day.
  function_name    = "${var.name}-cost-bot"
  role             = aws_iam_role.bot.arn
  runtime          = "python3.13"
  architectures    = ["arm64"]
  handler          = "cost_bot.handler.handler"
  filename         = var.lambda_zip_path
  source_code_hash = filebase64sha256(var.lambda_zip_path)
  timeout          = 120
  memory_size      = 256
  kms_key_arn      = aws_kms_key.bot.arn

  tracing_config {
    mode = "Active"
  }

  dead_letter_config {
    target_arn = aws_sqs_queue.dlq.arn
  }

  environment {
    variables = {
      SECRET_ID     = aws_secretsmanager_secret.bot.id
      MIN_DELTA_USD = tostring(var.min_delta_usd)
      LOOKBACK_DAYS = "14"
    }
  }

  depends_on = [aws_cloudwatch_log_group.bot]
}

resource "aws_scheduler_schedule" "daily" {
  name                = "${var.name}-cost-bot-daily"
  schedule_expression = "cron(0 14 * * ? *)" # 14:00 UTC, after Cost Explorer has yesterday's data
  flexible_time_window { mode = "OFF" }
  kms_key_arn = aws_kms_key.bot.arn

  target {
    arn      = aws_lambda_function.bot.arn
    role_arn = aws_iam_role.scheduler.arn
  }
}

data "aws_iam_policy_document" "scheduler_assume" {
  statement {
    actions = ["sts:AssumeRole"]
    principals {
      type        = "Service"
      identifiers = ["scheduler.amazonaws.com"]
    }
  }
}

resource "aws_iam_role" "scheduler" {
  name               = "${var.name}-cost-bot-scheduler"
  assume_role_policy = data.aws_iam_policy_document.scheduler_assume.json
}

resource "aws_iam_role_policy" "scheduler" {
  role = aws_iam_role.scheduler.id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      { Effect = "Allow", Action = "lambda:InvokeFunction", Resource = aws_lambda_function.bot.arn },
      { Effect = "Allow", Action = "kms:Decrypt", Resource = aws_kms_key.bot.arn },
    ]
  })
}
