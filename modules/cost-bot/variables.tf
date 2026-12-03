variable "name" {
  type = string
}

variable "lambda_zip_path" {
  description = "Path to the zip built by `make cost-bot-zip`"
  type        = string
}

variable "min_delta_usd" {
  description = "Ignore anomalies smaller than this many dollars per day"
  type        = number
  default     = 5
}

output "secret_id" {
  description = "Put your Anthropic key and Slack webhook in this secret"
  value       = aws_secretsmanager_secret.bot.id
}

output "function_name" {
  value = aws_lambda_function.bot.function_name
}
