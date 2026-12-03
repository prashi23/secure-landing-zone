variable "name" {
  type = string
}

variable "vpc_cidr" {
  type    = string
  default = "10.40.0.0/16"
}

variable "kubernetes_version" {
  type    = string
  default = "1.31"
}

variable "single_nat_gateway" {
  description = "One NAT gateway (cheap, single-AZ egress) instead of one per AZ (resilient)"
  type        = bool
  default     = true
}

variable "api_allowed_cidrs" {
  description = "CIDRs allowed to reach the public Kubernetes API endpoint"
  type        = list(string)

  validation {
    condition     = !contains(var.api_allowed_cidrs, "0.0.0.0/0")
    error_message = "Do not open the Kubernetes API to the whole internet; list your own IP/32."
  }
}

variable "access_entries" {
  description = "Extra EKS access entries (e.g. the GitHub apply role)"
  type        = any
  default     = {}
}

output "cluster_name" {
  value = module.eks.cluster_name
}

output "cluster_endpoint" {
  value = module.eks.cluster_endpoint
}

output "cluster_certificate_authority_data" {
  value = module.eks.cluster_certificate_authority_data
}

output "karpenter_node_role_name" {
  value = module.karpenter.node_iam_role_name
}

output "vpc_id" {
  value = module.vpc.vpc_id
}

output "karpenter_queue_name" {
  value = module.karpenter.queue_name
}
