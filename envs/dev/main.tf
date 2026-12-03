terraform {
  required_version = ">= 1.10"
  required_providers {
    aws  = { source = "hashicorp/aws", version = "~> 5.80" }
    helm = { source = "hashicorp/helm", version = "~> 2.16" }
  }

  # Native S3 locking (Terraform 1.10+): no DynamoDB table needed.
  # Pass bucket at init: terraform init -backend-config="bucket=<state_bucket output>"
  backend "s3" {
    key          = "envs/dev/terraform.tfstate"
    region       = "us-east-1"
    encrypt      = true
    use_lockfile = true
  }
}

provider "aws" {
  region = var.region
  default_tags {
    tags = { project = "secure-landing-zone", env = "dev", managed-by = "terraform" }
  }
}

provider "helm" {
  kubernetes {
    host                   = module.cluster.cluster_endpoint
    cluster_ca_certificate = base64decode(module.cluster.cluster_certificate_authority_data)
    exec {
      api_version = "client.authentication.k8s.io/v1beta1"
      command     = "aws"
      args        = ["eks", "get-token", "--cluster-name", module.cluster.cluster_name]
    }
  }
}

module "cluster" {
  source            = "../../modules/cluster"
  name              = var.name
  api_allowed_cidrs = var.api_allowed_cidrs
  access_entries    = var.access_entries
}

module "budget" {
  source            = "../../modules/budget"
  name              = var.name
  monthly_limit_usd = var.monthly_budget_usd
  alert_emails      = var.alert_emails
}

module "cost_bot" {
  count           = var.enable_cost_bot ? 1 : 0
  source          = "../../modules/cost-bot"
  name            = var.name
  lambda_zip_path = "${path.root}/../../cost-bot/dist/cost-bot.zip"
}
