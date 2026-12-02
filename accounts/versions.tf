terraform {
  required_version = ">= 1.11, < 2.0"

  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 6.0"
    }
  }

  # Remote state in S3 with native lockfile locking, in the owner-only bucket
  # the identity stack manages in the management account (identity/state.tf),
  # under this stack's own key. The block is intentionally empty: `jaws
  # accounts` writes the bucket, key and region and passes them with
  # `terraform init -backend-config=`.
  backend "s3" {}
}
