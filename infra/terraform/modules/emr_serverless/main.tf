variable "name" { type = string }
variable "release_label" { type = string }
variable "max_cpu" { type = string }
variable "max_memory" { type = string }
variable "idle_timeout_min" { type = number }

# No pre-initialized capacity: nothing is billed while idle. Jobs start on demand and the
# application stops automatically after `idle_timeout_min`. maximum_capacity caps total spend
# rate across concurrent job runs.
resource "aws_emrserverless_application" "this" {
  name          = var.name
  release_label = var.release_label
  type          = "spark"

  maximum_capacity {
    cpu    = var.max_cpu
    memory = var.max_memory
  }

  auto_start_configuration {
    enabled = true
  }

  auto_stop_configuration {
    enabled              = true
    idle_timeout_minutes = var.idle_timeout_min
  }
}

output "application_id" { value = aws_emrserverless_application.this.id }
output "application_arn" { value = aws_emrserverless_application.this.arn }
