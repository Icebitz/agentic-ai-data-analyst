variable "bucket_arn" { type = string }
variable "database_name" { type = string }
variable "table_names" { type = list(string) }
variable "role_arns" { type = map(string) }
variable "viewer_denied_columns" { type = map(list(string)) }
variable "viewer_denied_tables" { type = list(string) }

# Lake Formation mirrors the application policy as an AWS-side second layer. Grants only take
# effect for tables that are not also open to IAM_ALLOWED_PRINCIPALS; see README "Lake Formation".
# Masking (analyst) is enforced by the application's role-scoped projections, not by LF.

resource "aws_lakeformation_resource" "curated" {
  arn                     = "${var.bucket_arn}/curated"
  use_service_linked_role = true
}

resource "aws_lakeformation_permissions" "database" {
  for_each    = var.role_arns
  principal   = each.value
  permissions = ["DESCRIBE"]
  database {
    name = var.database_name
  }
}

# Admin and analyst: SELECT on all tables.
resource "aws_lakeformation_permissions" "full" {
  for_each    = { for k, v in var.role_arns : k => v if k != "viewer" }
  principal   = each.value
  permissions = ["SELECT", "DESCRIBE"]
  table {
    database_name = var.database_name
    wildcard      = true
  }
}

locals {
  viewer_tables = [for t in var.table_names : t if !contains(var.viewer_denied_tables, t)]
}

# Viewer: no customers table; sensitive payment columns excluded.
resource "aws_lakeformation_permissions" "viewer" {
  for_each    = toset(local.viewer_tables)
  principal   = var.role_arns["viewer"]
  permissions = ["SELECT"]
  table_with_columns {
    database_name         = var.database_name
    name                  = each.key
    wildcard              = true
    excluded_column_names = lookup(var.viewer_denied_columns, each.key, [])
  }
}
