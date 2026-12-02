terraform {
  required_version = ">= 1.11, < 2.0"

  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 6.0"
    }
  }

  # Remote state in S3 with native lockfile locking, under its own key in the
  # identity stack's owners-only bucket in the management account. The block is
  # intentionally empty: `jaws accounts` writes the bucket, key and region and
  # passes them with `terraform init -backend-config=`.
  backend "s3" {}
}
