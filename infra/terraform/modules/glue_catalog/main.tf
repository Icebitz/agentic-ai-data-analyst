variable "database_name" { type = string }
variable "bucket_name" { type = string }
variable "partition_year_range" { type = string }
variable "datasets" {
  type = map(object({
    columns     = list(object({ name = string, type = string }))
    partitioned = bool
  }))
}

resource "aws_glue_catalog_database" "this" {
  name        = var.database_name
  description = "Curated datasets for the Agentic AI Data Analyst"
}

# Explicit table definitions instead of a crawler: schemas are reviewed in code, and Athena
# partition projection removes the need for crawlers or MSCK REPAIR (no extra cost or drift).
resource "aws_glue_catalog_table" "this" {
  for_each      = var.datasets
  name          = each.key
  database_name = aws_glue_catalog_database.this.name
  table_type    = "EXTERNAL_TABLE"

  parameters = merge(
    {
      EXTERNAL              = "TRUE"
      classification        = "parquet"
      "parquet.compression" = "SNAPPY"
    },
    each.value.partitioned ? {
      "projection.enabled"        = "true"
      "projection.year.type"      = "integer"
      "projection.year.range"     = var.partition_year_range
      "projection.month.type"     = "integer"
      "projection.month.range"    = "1,12"
      "storage.location.template" = "s3://${var.bucket_name}/curated/${each.key}/year=$${year}/month=$${month}"
    } : {}
  )

  storage_descriptor {
    location      = "s3://${var.bucket_name}/curated/${each.key}/"
    input_format  = "org.apache.hadoop.hive.ql.io.parquet.MapredParquetInputFormat"
    output_format = "org.apache.hadoop.hive.ql.io.parquet.MapredParquetOutputFormat"

    ser_de_info {
      serialization_library = "org.apache.hadoop.hive.ql.io.parquet.serde.ParquetHiveSerDe"
    }

    dynamic "columns" {
      for_each = each.value.columns
      content {
        name = columns.value.name
        type = columns.value.type
      }
    }
  }

  dynamic "partition_keys" {
    for_each = each.value.partitioned ? ["year", "month"] : []
    content {
      name = partition_keys.value
      type = "int"
    }
  }
}

output "database_name" { value = aws_glue_catalog_database.this.name }
output "table_names" { value = keys(aws_glue_catalog_table.this) }
