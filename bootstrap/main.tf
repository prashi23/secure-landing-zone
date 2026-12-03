# One-time bootstrap, applied locally with your own admin credentials:
#   - S3 bucket for Terraform state (versioned, encrypted, private, native S3 locking)
#   - GitHub OIDC provider + two roles: read-only "plan" for pull requests and
#     "apply" for jobs in the dev / staging / prod GitHub environments.
# This stays plain Terraform on purpose: it creates the bucket every Terragrunt unit
# stores its state in, so it cannot keep its own state there.
# After this, CI never needs stored AWS keys.

terraform {
  required_version = ">= 1.10"
  required_providers {
    aws = { source = "hashicorp/aws", version = "~> 5.80" }
  }
}

provider "aws" {
  region = var.region
  default_tags {
    tags = { project = "secure-landing-zone", managed-by = "terraform" }
  }
}

data "aws_caller_identity" "current" {}

resource "aws_s3_bucket" "state" {
  # checkov:skip=CKV_AWS_144:Single-region project; versioning covers bad applies, replication would double the cost.
  # checkov:skip=CKV_AWS_18:Access to state is already recorded by CloudTrail; a log bucket adds a second bucket to manage.
  # checkov:skip=CKV2_AWS_62:Nothing consumes state-bucket events.
  bucket = "${var.name}-tfstate-${data.aws_caller_identity.current.account_id}"
}

resource "aws_s3_bucket_versioning" "state" {
  bucket = aws_s3_bucket.state.id
  versioning_configuration { status = "Enabled" }
}

resource "aws_s3_bucket_server_side_encryption_configuration" "state" {
  bucket = aws_s3_bucket.state.id
  rule {
    apply_server_side_encryption_by_default { sse_algorithm = "aws:kms" }
    bucket_key_enabled = true
  }
}

# Keep old state versions for 90 days (enough to roll back a bad apply), then expire them.
resource "aws_s3_bucket_lifecycle_configuration" "state" {
  bucket = aws_s3_bucket.state.id
  rule {
    id     = "expire-old-state-versions"
    status = "Enabled"
    filter {}
    noncurrent_version_expiration { noncurrent_days = 90 }
    abort_incomplete_multipart_upload { days_after_initiation = 7 }
  }
}

resource "aws_s3_bucket_public_access_block" "state" {
  bucket                  = aws_s3_bucket.state.id
  block_public_acls       = true
  block_public_policy     = true
  ignore_public_acls      = true
  restrict_public_buckets = true
}

resource "aws_s3_bucket_policy" "state_tls_only" {
  bucket = aws_s3_bucket.state.id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Sid       = "DenyInsecureTransport"
      Effect    = "Deny"
      Principal = "*"
      Action    = "s3:*"
      Resource  = [aws_s3_bucket.state.arn, "${aws_s3_bucket.state.arn}/*"]
      Condition = { Bool = { "aws:SecureTransport" = "false" } }
    }]
  })
}

module "github_oidc" {
  source       = "../modules/github-oidc"
  name         = var.name
  github_repo  = var.github_repo
  state_bucket = aws_s3_bucket.state.arn
}

output "state_bucket" {
  value = aws_s3_bucket.state.bucket
}

output "plan_role_arn" {
  description = "Set as GitHub repo variable AWS_PLAN_ROLE_ARN"
  value       = module.github_oidc.plan_role_arn
}

output "apply_role_arn" {
  description = "Set as GitHub repo variable AWS_APPLY_ROLE_ARN (used by the dev, staging and prod environments)"
  value       = module.github_oidc.apply_role_arn
}
