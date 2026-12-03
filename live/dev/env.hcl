# Cheapest settings: one NAT gateway, small budget. Applied automatically on merge to main.
locals {
  env = "dev"

  # Optional: set SLZ_DEV_ACCOUNT_ID to make Terraform refuse to run against any other account.
  # Leave empty to run all environments in one account (fine for a personal project).
  account_id = get_env("SLZ_DEV_ACCOUNT_ID", "")

  vpc_cidr           = "10.40.0.0/16"
  kubernetes_version = "1.31"
  single_nat_gateway = true
  monthly_budget_usd = 150
}
