variable "name" {
  description = "Prefix for every resource"
  type        = string
  default     = "slz"
}

variable "region" {
  type    = string
  default = "us-east-1"
}

variable "github_repo" {
  description = "owner/repo allowed to assume the CI roles, e.g. your-user/secure-landing-zone"
  type        = string

  validation {
    condition     = can(regex("^[A-Za-z0-9-]+/[A-Za-z0-9._-]+$", var.github_repo))
    error_message = "Use the form owner/repo."
  }
}
