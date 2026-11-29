# Remote state in S3 with native lockfile locking, as every jaws
# stack. The block is intentionally empty: `jaws platform` writes the bucket, key
# and region from the configuration's `state` and passes them with
# `terraform init -backend-config=` (jaws.platform.platform_backend).
terraform {
  backend "s3" {}
}
