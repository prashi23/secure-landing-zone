# One NAT gateway per AZ, so losing an AZ does not cut egress. Applied by hand, behind required reviewers.
locals {
  env = "prod"

  # Optional: set SLZ_PROD_ACCOUNT_ID to make Terraform refuse to run against any other account.
  # Leave empty to run all environments in one account (fine for a personal project).
  account_id = get_env("SLZ_PROD_ACCOUNT_ID", "")

  vpc_cidr           = "10.42.0.0/16"
  kubernetes_version = "1.31"
  single_nat_gateway = false
  monthly_budget_usd = 400
}
