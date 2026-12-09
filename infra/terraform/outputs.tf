output "bucket" {
  value = module.s3.bucket_name
}

output "api_role_arn" {
  description = "Role the API assumes (or runs as) in AWS mode"
  value       = module.iam.api_role_arn
}

output "env" {
  description = "Values for .env when EXECUTION_MODE=aws"
  value = {
    EXECUTION_MODE             = "aws"
    AWS_REGION                 = var.region
    AWS_S3_BUCKET              = module.s3.bucket_name
    AWS_GLUE_DATABASE          = module.glue_catalog.database_name
    AWS_ATHENA_WORKGROUP       = module.athena.workgroup_name
    AWS_EMR_APPLICATION_ID     = var.enable_emr ? module.emr_serverless[0].application_id : ""
    AWS_EMR_EXECUTION_ROLE_ARN = module.iam.emr_execution_role_arn
    AWS_KMS_KEY_ID             = var.kms_key_arn == null ? "" : var.kms_key_arn
    AWS_ROLE_ARNS              = jsonencode(module.iam.data_role_arns)
  }
}
