variable "name" {
  type = string
}

variable "github_repo" {
  description = "owner/repo"
  type        = string
}

variable "environments" {
  description = "GitHub environments whose jobs may assume the apply role"
  type        = list(string)
  default     = ["dev", "staging", "prod"]
}

variable "state_bucket" {
  description = "ARN of the Terraform state bucket"
  type        = string
}

output "plan_role_arn" {
  value = aws_iam_role.ci["plan"].arn
}

output "apply_role_arn" {
  value = aws_iam_role.ci["apply"].arn
}
