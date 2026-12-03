variable "name" {
  type    = string
  default = "slz-dev"
}

variable "region" {
  type    = string
  default = "us-east-1"
}

variable "api_allowed_cidrs" {
  description = "Your public IP as x.x.x.x/32 (curl -s https://checkip.amazonaws.com)"
  type        = list(string)
}

variable "access_entries" {
  type    = any
  default = {}
}

variable "monthly_budget_usd" {
  type    = number
  default = 150
}

variable "alert_emails" {
  type = list(string)
}

variable "enable_cost_bot" {
  type    = bool
  default = true
}

output "cluster_name" {
  value = module.cluster.cluster_name
}

output "kubeconfig_command" {
  value = "aws eks update-kubeconfig --name ${module.cluster.cluster_name} --region ${var.region}"
}

output "karpenter_node_role" {
  value = module.cluster.karpenter_node_role_name
}

output "cost_bot_secret_id" {
  value = try(module.cost_bot[0].secret_id, null)
}
