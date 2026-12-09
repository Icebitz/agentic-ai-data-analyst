variable "name" { type = string }
variable "partition" { type = string }
variable "account_id" { type = string }
variable "region" { type = string }
variable "bucket_arn" { type = string }
variable "database_name" { type = string }
variable "workgroup_arn" { type = string }
variable "emr_application_arn" {
  type    = string
  default = null
}
variable "kms_key_arn" {
  type    = string
  default = null
}
variable "trusted_principal_arns" { type = list(string) }

locals {
  glue_resources = [
    "arn:${var.partition}:glue:${var.region}:${var.account_id}:catalog",
    "arn:${var.partition}:glue:${var.region}:${var.account_id}:database/${var.database_name}",
    "arn:${var.partition}:glue:${var.region}:${var.account_id}:table/${var.database_name}/*",
  ]
  api_trust = length(var.trusted_principal_arns) > 0 ? var.trusted_principal_arns : ["arn:${var.partition}:iam::${var.account_id}:root"]
  roles     = ["admin", "analyst", "viewer"]
}

# ------------------------------------------------------------------ shared statements
data "aws_iam_policy_document" "query" {
  statement {
    sid       = "AthenaWorkgroupOnly"
    actions   = ["athena:StartQueryExecution", "athena:GetQueryExecution", "athena:GetQueryResults", "athena:StopQueryExecution", "athena:GetWorkGroup"]
    resources = [var.workgroup_arn]
  }
  statement {
    sid       = "GlueReadOnly"
    actions   = ["glue:GetDatabase", "glue:GetTable", "glue:GetTables", "glue:GetPartition", "glue:GetPartitions"]
    resources = local.glue_resources
  }
  statement {
    sid       = "ListBucket"
    actions   = ["s3:ListBucket", "s3:GetBucketLocation"]
    resources = [var.bucket_arn]
  }
  statement {
    sid       = "ReadCurated"
    actions   = ["s3:GetObject"]
    resources = ["${var.bucket_arn}/curated/*"]
  }
  statement {
    sid       = "AthenaResults"
    actions   = ["s3:GetObject", "s3:PutObject", "s3:AbortMultipartUpload"]
    resources = ["${var.bucket_arn}/athena-results/*"]
  }
  statement {
    sid       = "LakeFormationDataAccess"
    actions   = ["lakeformation:GetDataAccess"]
    resources = ["*"]
  }
  dynamic "statement" {
    for_each = var.kms_key_arn == null ? [] : [var.kms_key_arn]
    content {
      sid       = "KmsForData"
      actions   = ["kms:Decrypt", "kms:GenerateDataKey"]
      resources = [statement.value]
    }
  }
}

# ------------------------------------------------------------------ API role
data "aws_iam_policy_document" "api_trust" {
  statement {
    actions = ["sts:AssumeRole"]
    principals {
      type        = "AWS"
      identifiers = local.api_trust
    }
  }
}

resource "aws_iam_role" "api" {
  name                 = "${var.name}-api"
  assume_role_policy   = data.aws_iam_policy_document.api_trust.json
  max_session_duration = 3600
}

data "aws_iam_policy_document" "api" {
  source_policy_documents = [data.aws_iam_policy_document.query.json]

  statement {
    sid       = "ReadReportsAndExports"
    actions   = ["s3:GetObject"]
    resources = ["${var.bucket_arn}/reports/*", "${var.bucket_arn}/exports/*"]
  }
  statement {
    sid       = "WriteExports"
    actions   = ["s3:PutObject"]
    resources = ["${var.bucket_arn}/exports/*"]
  }
  statement {
    sid       = "AssumePerRoleDataRoles"
    actions   = ["sts:AssumeRole"]
    resources = [for r in local.roles : "arn:${var.partition}:iam::${var.account_id}:role/${var.name}-data-${r}"]
  }
  statement {
    sid       = "LakeFormationPreflight"
    actions   = ["lakeformation:ListPermissions"]
    resources = ["*"]
  }
  dynamic "statement" {
    for_each = var.emr_application_arn == null ? [] : [var.emr_application_arn]
    content {
      sid       = "RunPredefinedSparkJobs"
      actions   = ["emr-serverless:StartJobRun", "emr-serverless:GetJobRun", "emr-serverless:CancelJobRun", "emr-serverless:GetApplication"]
      resources = [statement.value, "${statement.value}/jobruns/*"]
    }
  }
  dynamic "statement" {
    for_each = var.emr_application_arn == null ? [] : [1]
    content {
      sid       = "PassEmrExecutionRole"
      actions   = ["iam:PassRole"]
      resources = [aws_iam_role.emr_execution.arn]
      condition {
        test     = "StringEquals"
        variable = "iam:PassedToService"
        values   = ["emr-serverless.amazonaws.com"]
      }
    }
  }
}

resource "aws_iam_role_policy" "api" {
  name   = "api"
  role   = aws_iam_role.api.id
  policy = data.aws_iam_policy_document.api.json
}

# ------------------------------------------------------------------ per-application-role data roles
# Athena queries for each app role run under these identities (AWS_ROLE_ARNS). With Lake Formation
# enabled, table/column grants apply to them; without it, the S3 deny below still blocks the viewer
# from the customers table.
data "aws_iam_policy_document" "data_trust" {
  statement {
    actions = ["sts:AssumeRole"]
    principals {
      type        = "AWS"
      identifiers = [aws_iam_role.api.arn]
    }
  }
}

resource "aws_iam_role" "data" {
  for_each             = toset(local.roles)
  name                 = "${var.name}-data-${each.key}"
  assume_role_policy   = data.aws_iam_policy_document.data_trust.json
  max_session_duration = 3600
}

resource "aws_iam_role_policy" "data" {
  for_each = aws_iam_role.data
  name     = "query"
  role     = each.value.id
  policy   = data.aws_iam_policy_document.query.json
}

data "aws_iam_policy_document" "viewer_deny" {
  statement {
    sid       = "NoCustomerData"
    effect    = "Deny"
    actions   = ["s3:GetObject"]
    resources = ["${var.bucket_arn}/curated/customers/*"]
  }
}

resource "aws_iam_role_policy" "viewer_deny" {
  name   = "deny-customers"
  role   = aws_iam_role.data["viewer"].id
  policy = data.aws_iam_policy_document.viewer_deny.json
}

# ------------------------------------------------------------------ EMR Serverless execution role
data "aws_iam_policy_document" "emr_trust" {
  statement {
    actions = ["sts:AssumeRole"]
    principals {
      type        = "Service"
      identifiers = ["emr-serverless.amazonaws.com"]
    }
    condition {
      test     = "StringEquals"
      variable = "aws:SourceAccount"
      values   = [var.account_id]
    }
  }
}

resource "aws_iam_role" "emr_execution" {
  name               = "${var.name}-emr-execution"
  assume_role_policy = data.aws_iam_policy_document.emr_trust.json
}

data "aws_iam_policy_document" "emr" {
  statement {
    sid       = "ListBucket"
    actions   = ["s3:ListBucket", "s3:GetBucketLocation"]
    resources = [var.bucket_arn]
  }
  statement {
    sid       = "ReadInputs"
    actions   = ["s3:GetObject"]
    resources = ["${var.bucket_arn}/code/*", "${var.bucket_arn}/raw/*", "${var.bucket_arn}/curated/*"]
  }
  statement {
    sid       = "WriteOutputs"
    actions   = ["s3:PutObject", "s3:DeleteObject", "s3:AbortMultipartUpload"]
    resources = ["${var.bucket_arn}/curated/*", "${var.bucket_arn}/reports/*", "${var.bucket_arn}/logs/*"]
  }
  statement {
    sid       = "GlueRead"
    actions   = ["glue:GetDatabase", "glue:GetTable", "glue:GetTables", "glue:GetPartitions"]
    resources = local.glue_resources
  }
  dynamic "statement" {
    for_each = var.kms_key_arn == null ? [] : [var.kms_key_arn]
    content {
      sid       = "KmsForData"
      actions   = ["kms:Decrypt", "kms:GenerateDataKey"]
      resources = [statement.value]
    }
  }
}

resource "aws_iam_role_policy" "emr" {
  name   = "spark-jobs"
  role   = aws_iam_role.emr_execution.id
  policy = data.aws_iam_policy_document.emr.json
}

output "api_role_arn" { value = aws_iam_role.api.arn }
output "emr_execution_role_arn" { value = aws_iam_role.emr_execution.arn }
output "data_role_arns" { value = { for k, r in aws_iam_role.data : k => r.arn } }
