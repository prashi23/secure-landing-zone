# Mirrors prod's Kubernetes version so upgrades are rehearsed here first. Applied by hand (workflow_dispatch).
locals {
  env = "staging"

  # Optional: set SLZ_STAGING_ACCOUNT_ID to make Terraform refuse to run against any other account.
  # Leave empty to run all environments in one account (fine for a personal project).
  account_id = get_env("SLZ_STAGING_ACCOUNT_ID", "")

  vpc_cidr           = "10.41.0.0/16"
  kubernetes_version = "1.31"
  single_nat_gateway = true
  monthly_budget_usd = 200
}
