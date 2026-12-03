locals {
  env = read_terragrunt_config(find_in_parent_folders("env.hcl")).locals
}

terraform {
  source = "${get_repo_root()}//modules/budget"
}

inputs = {
  monthly_limit_usd = local.env.monthly_budget_usd
  alert_emails      = split(",", get_env("ALERT_EMAILS", "you@example.com"))
}
