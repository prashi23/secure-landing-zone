# Daily cost-anomaly bot: EventBridge schedule -> Lambda -> Cost Explorer -> Claude -> Slack.

terraform {
  required_version = ">= 1.10" # native S3 state locking
  required_providers {
    aws = { source = "hashicorp/aws", version = "~> 5.80" }
  }
}

resource "aws_secretsmanager_secret" "bot" {
  name        = "${var.name}/cost-bot"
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
  name              = "/aws/lambda/${var.name}-cost-bot"
  retention_in_days = 30
}

resource "aws_lambda_function" "bot" {
  function_name    = "${var.name}-cost-bot"
  role             = aws_iam_role.bot.arn
  runtime          = "python3.13"
  architectures    = ["arm64"]
  handler          = "cost_bot.handler.handler"
  filename         = var.lambda_zip_path
  source_code_hash = filebase64sha256(var.lambda_zip_path)
  timeout          = 120
  memory_size      = 256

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
    Version   = "2012-10-17"
    Statement = [{ Effect = "Allow", Action = "lambda:InvokeFunction", Resource = aws_lambda_function.bot.arn }]
  })
}
