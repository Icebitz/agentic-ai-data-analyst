terraform {
  required_version = ">= 1.7"

  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = ">= 5.80, < 7.0"
    }
  }

  # Local state by default. For shared use, configure a remote backend, e.g.:
  # backend "s3" { bucket = "<state-bucket>" key = "agentic-analyst/terraform.tfstate" region = "us-east-1" use_lockfile = true }
}

provider "aws" {
  region = var.region

  default_tags {
    tags = {
      app         = var.project
      environment = var.environment
      managed_by  = "terraform"
    }
  }
}
