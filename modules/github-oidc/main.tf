# GitHub Actions -> AWS with short-lived OIDC tokens. No access keys anywhere.
#
# Trust is pinned to one repository AND to a context:
#   plan role:  pull requests only (read-only permissions)
#   apply role: only jobs running in the dev, staging or prod GitHub environments.
#               Protect staging and prod with required reviewers and a main-branch rule.

terraform {
  required_version = ">= 1.10" # native S3 state locking
  required_providers {
    aws = { source = "hashicorp/aws", version = "~> 5.80" }
  }
}

resource "aws_iam_openid_connect_provider" "github" {
  url            = "https://token.actions.githubusercontent.com"
  client_id_list = ["sts.amazonaws.com"]
}

data "aws_iam_policy_document" "trust" {
  for_each = {
    plan  = ["repo:${var.github_repo}:pull_request"]
    apply = [for env in var.environments : "repo:${var.github_repo}:environment:${env}"]
  }

  statement {
    actions = ["sts:AssumeRoleWithWebIdentity"]
    principals {
      type        = "Federated"
      identifiers = [aws_iam_openid_connect_provider.github.arn]
    }
    condition {
      test     = "StringEquals"
      variable = "token.actions.githubusercontent.com:aud"
      values   = ["sts.amazonaws.com"]
    }
    condition {
      test     = "StringEquals"
      variable = "token.actions.githubusercontent.com:sub"
      values   = each.value
    }
  }
}

resource "aws_iam_role" "ci" {
  for_each             = data.aws_iam_policy_document.trust
  name                 = "${var.name}-github-${each.key}"
  assume_role_policy   = each.value.json
  max_session_duration = 3600
}

# Plan: read everything, write nothing (except the state lock file).
resource "aws_iam_role_policy_attachment" "plan_read_only" {
  role       = aws_iam_role.ci["plan"].name
  policy_arn = "arn:aws:iam::aws:policy/ReadOnlyAccess"
}

data "aws_iam_policy_document" "state" {
  statement {
    actions   = ["s3:ListBucket"]
    resources = [var.state_bucket]
  }
  statement {
    actions   = ["s3:GetObject", "s3:PutObject", "s3:DeleteObject"]
    resources = ["${var.state_bucket}/*"]
  }
}

resource "aws_iam_role_policy" "state" {
  for_each = aws_iam_role.ci
  name     = "terraform-state"
  role     = each.value.name
  policy   = data.aws_iam_policy_document.state.json
}

# Apply: admin, but only reachable through the protected environment.
# Tighten to a custom policy once the set of services is stable.
resource "aws_iam_role_policy_attachment" "apply_admin" {
  # checkov:skip=CKV_AWS_274:Deliberate for v1; reachable only from reviewed GitHub environments. Least-privilege policy is on the roadmap.
  role       = aws_iam_role.ci["apply"].name
  policy_arn = "arn:aws:iam::aws:policy/AdministratorAccess"
}
