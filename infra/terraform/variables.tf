variable "project" {
  description = "Name prefix for all resources"
  type        = string
  default     = "agentic-analyst"
}

variable "environment" {
  description = "Environment name (dev, staging, prod)"
  type        = string
  default     = "dev"
}

variable "region" {
  description = "AWS region"
  type        = string
  default     = "us-east-1"
}

variable "bucket_name" {
  description = "Globally unique S3 bucket name for raw/curated data, results and exports. Defaults to <project>-<environment>-<account_id>."
  type        = string
  default     = null
}

variable "force_destroy" {
  description = "Allow `terraform destroy` to delete non-empty buckets/workgroups (convenient for demos; disable in production)"
  type        = bool
  default     = true
}

variable "kms_key_arn" {
  description = "Optional customer-managed KMS key for S3 encryption. If null, SSE-S3 (AES256) is used."
  type        = string
  default     = null
}

# ------------------------------------------------------------------ cost guardrails
variable "athena_bytes_scanned_cutoff" {
  description = "Hard per-query scan limit enforced by the Athena workgroup (bytes). Minimum 10 MB."
  type        = number
  default     = 1073741824 # 1 GiB, i.e. at most ~$0.005 per query at $5/TB

  validation {
    condition     = var.athena_bytes_scanned_cutoff >= 10485760
    error_message = "Athena requires a cutoff of at least 10 MB."
  }
}

variable "enable_emr" {
  description = "Create the EMR Serverless application (no cost while idle; pay per job run)"
  type        = bool
  default     = true
}

variable "emr_release_label" {
  description = "EMR Serverless release label"
  type        = string
  default     = "emr-7.5.0"
}

variable "emr_max_cpu" {
  description = "Upper bound on total vCPU for the EMR Serverless application"
  type        = string
  default     = "8 vCPU"
}

variable "emr_max_memory" {
  description = "Upper bound on total memory for the EMR Serverless application"
  type        = string
  default     = "32 GB"
}

variable "emr_idle_timeout_minutes" {
  description = "Auto-stop the application after this many idle minutes"
  type        = number
  default     = 5
}

variable "monthly_budget_usd" {
  description = "Monthly cost budget; alerts at 80% forecast and 100% actual"
  type        = number
  default     = 25
}

variable "alert_email" {
  description = "Email for budget alerts. Empty disables the budget."
  type        = string
  default     = ""
}

# ------------------------------------------------------------------ access control
variable "api_trusted_principal_arns" {
  description = "IAM principals allowed to assume the API role (e.g. an ECS task role or your SSO role). Empty = this account's root, i.e. any principal granted sts:AssumeRole on it."
  type        = list(string)
  default     = []
}

variable "enable_lake_formation" {
  description = "Register the curated location with Lake Formation and grant per-role table/column permissions. Requires the Terraform caller to be a Lake Formation administrator."
  type        = bool
  default     = false
}

variable "partition_year_range" {
  description = "Athena partition projection range for the year partition"
  type        = string
  default     = "2024,2030"
}
