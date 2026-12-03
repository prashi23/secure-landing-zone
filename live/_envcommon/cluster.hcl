# Shared config for the "cluster" unit in every environment. Units include this and
# override only what differs, so the three environments cannot drift by accident.

locals {
  env = read_terragrunt_config(find_in_parent_folders("env.hcl")).locals
}

terraform {
  source = "${get_repo_root()}//modules/cluster"
}

inputs = {
  vpc_cidr           = local.env.vpc_cidr
  kubernetes_version = local.env.kubernetes_version
  single_nat_gateway = local.env.single_nat_gateway
  # Comma-separated list, e.g. "203.0.113.10/32". Never 0.0.0.0/0 (the module rejects it).
  api_allowed_cidrs = split(",", get_env("API_ALLOWED_CIDRS", "203.0.113.10/32"))
}
