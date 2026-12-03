# Installs the Karpenter controller with Helm onto a cluster created by modules/cluster.
# The Helm provider is configured by the caller (Terragrunt generates it from the
# cluster unit's outputs), so this module only declares what it installs.

terraform {
  required_providers {
    helm = { source = "hashicorp/helm", version = "~> 2.16" }
  }
}

variable "cluster_name" {
  type = string
}

variable "cluster_endpoint" {
  type = string
}

variable "cluster_certificate_authority_data" {
  description = "Base64 CA bundle; used by the generated Helm provider block"
  type        = string
}

variable "interruption_queue" {
  description = "SQS queue for spot interruption and rebalance events"
  type        = string
}

variable "karpenter_version" {
  type    = string
  default = "1.1.1"
}

resource "helm_release" "karpenter" {
  namespace  = "kube-system"
  name       = "karpenter"
  repository = "oci://public.ecr.aws/karpenter"
  chart      = "karpenter"
  version    = var.karpenter_version
  wait       = true

  values = [yamlencode({
    nodeSelector = { "karpenter.sh/controller" = "true" }
    settings = {
      clusterName       = var.cluster_name
      clusterEndpoint   = var.cluster_endpoint
      interruptionQueue = var.interruption_queue
    }
  })]
}

output "karpenter_version" {
  value = helm_release.karpenter.version
}
