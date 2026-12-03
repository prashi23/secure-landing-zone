# Root Terragrunt config. Every unit under live/<env>/<region>/<unit>/ includes this file.
#
# Settings layer from general to specific (later wins):
#   root.hcl  ->  <env>/env.hcl  ->  <env>/<region>/region.hcl  ->  the unit's own inputs
#
# It generates backend.tf and provider.tf into each unit, so units never hand-write them.

locals {
  env_vars    = read_terragrunt_config(find_in_parent_folders("env.hcl"))
  region_vars = read_terragrunt_config(find_in_parent_folders("region.hcl"))

  env        = local.env_vars.locals.env
  region     = local.region_vars.locals.region
  account_id = local.env_vars.locals.account_id
  name       = "slz-${local.env}"

  # Created once by bootstrap/. Read from the environment so the repo holds no account details.
  state_bucket = get_env("TF_STATE_BUCKET", "set-TF_STATE_BUCKET")

  # `make validate` and the CI static job set this: units get a throwaway local backend,
  # so validating never needs (or touches) any AWS credentials.
  offline = get_env("TG_OFFLINE_VALIDATE", "") == "true"

  local_backend = <<-EOF
    terraform {
      backend "local" {}
    }
  EOF

  s3_backend = <<-EOF
    terraform {
      backend "s3" {
        bucket       = "${local.state_bucket}"
        key          = "${path_relative_to_include()}/terraform.tfstate"
        region       = "us-east-1"
        encrypt      = true
        use_lockfile = true
      }
    }
  EOF
}

# Native S3 locking (Terraform 1.10+): a lock file next to the state, no DynamoDB table.
generate "backend" {
  path      = "backend.tf"
  if_exists = "overwrite_terragrunt"
  contents  = local.offline ? local.local_backend : local.s3_backend
}

generate "provider" {
  path      = "provider.tf"
  if_exists = "overwrite_terragrunt"
  contents  = <<-EOF
    provider "aws" {
      region = "${local.region}"
      %{if local.account_id != ""}allowed_account_ids = ["${local.account_id}"]%{endif}
      default_tags {
        tags = {
          project    = "secure-landing-zone"
          env        = "${local.env}"
          managed-by = "terragrunt"
          unit       = "${path_relative_to_include()}"
        }
      }
    }
  EOF
}

terraform {
  extra_arguments "ci_no_input" {
    commands  = get_terraform_commands_that_need_input()
    arguments = get_env("CI", "") != "" ? ["-input=false"] : []
  }
}

inputs = {
  name = local.name
}
