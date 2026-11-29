# Remote state in S3 with native lockfile locking (no DynamoDB).
#
# The block is intentionally empty: `jaws platform` writes the bucket, key and
# region from the configuration's `state` and passes them with
# `terraform init -backend-config=` (jaws.platform.platform_backend).
#
# Key convention for every jaws stack:
#   project=<project>/env=<env>/<project>-<env>.tfstate
#
terraform {
  backend "s3" {}
}
