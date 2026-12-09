variable "name" { type = string }
variable "bucket_name" { type = string }
variable "bytes_scanned_limit" { type = number }
variable "force_destroy" { type = bool }
variable "kms_key_arn" {
  type    = string
  default = null
}

resource "aws_athena_workgroup" "this" {
  name          = var.name
  description   = "Agentic AI Data Analyst queries (per-query scan cutoff enforced)"
  force_destroy = var.force_destroy

  configuration {
    # Clients cannot override the output location, encryption or the scan limit.
    enforce_workgroup_configuration    = true
    publish_cloudwatch_metrics_enabled = true
    bytes_scanned_cutoff_per_query     = var.bytes_scanned_limit

    engine_version {
      selected_engine_version = "Athena engine version 3"
    }

    result_configuration {
      output_location = "s3://${var.bucket_name}/athena-results/"
      encryption_configuration {
        encryption_option = var.kms_key_arn == null ? "SSE_S3" : "SSE_KMS"
        kms_key_arn       = var.kms_key_arn
      }
    }
  }
}

output "workgroup_name" { value = aws_athena_workgroup.this.name }
output "workgroup_arn" { value = aws_athena_workgroup.this.arn }
