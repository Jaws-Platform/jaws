terraform {
  required_version = ">= 1.11, < 2.0"

  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 6.0"
    }
  }

  # Remote state in S3 with native lockfile locking, in this stack's own
  # bucket (state.tf). The block is intentionally empty: `jaws identity`
  # writes the bucket, key and region and passes them with
  # `terraform init -backend-config=`.
  backend "s3" {}
}
