# Adoption: what Identity Center already has that the configuration describes
# is imported, never recreated. `jaws identity` finds it and lists it in
# var.adopt; anything not listed there is created, so adoption never fails a
# plan for something that does not exist yet. An import block whose target is
# already in state is ignored, so these stay in place for good.
#
# Import IDs, as the AWS provider's docs for v6.73.0 give them:
#   https://raw.githubusercontent.com/hashicorp/terraform-provider-aws/v6.73.0/website/docs/r/identitystore_user.html.markdown
#   https://raw.githubusercontent.com/hashicorp/terraform-provider-aws/v6.73.0/website/docs/r/ssoadmin_permission_set.html.markdown
#   https://raw.githubusercontent.com/hashicorp/terraform-provider-aws/v6.73.0/website/docs/r/ssoadmin_managed_policy_attachment.html.markdown
#   https://raw.githubusercontent.com/hashicorp/terraform-provider-aws/v6.73.0/website/docs/r/ssoadmin_permission_set_inline_policy.html.markdown
#   https://raw.githubusercontent.com/hashicorp/terraform-provider-aws/v6.73.0/website/docs/r/ssoadmin_account_assignment.html.markdown
#   https://raw.githubusercontent.com/hashicorp/terraform-provider-aws/v6.73.0/website/docs/r/s3_bucket.html.markdown
#   https://raw.githubusercontent.com/hashicorp/terraform-provider-aws/v6.73.0/website/docs/r/s3_bucket_versioning.html.markdown
#   https://raw.githubusercontent.com/hashicorp/terraform-provider-aws/v6.73.0/website/docs/r/s3_bucket_server_side_encryption_configuration.html.markdown
#   https://raw.githubusercontent.com/hashicorp/terraform-provider-aws/v6.73.0/website/docs/r/s3_bucket_public_access_block.html.markdown
#   https://raw.githubusercontent.com/hashicorp/terraform-provider-aws/v6.73.0/website/docs/r/s3_bucket_ownership_controls.html.markdown
#   https://raw.githubusercontent.com/hashicorp/terraform-provider-aws/v6.73.0/website/docs/r/s3_bucket_policy.html.markdown
# (the same pages as https://registry.terraform.io/providers/hashicorp/aws/6.73.0/docs/resources/<name>#import).

locals {
  # Each adopted object's import ID, keyed by its instance key in module.access.
  import_ids = {
    # identity_store_id/user_id
    users = {
      for name, id in var.adopt.users : name => "${local.identity_store_id}/${id}"
    }
    # arn,instance_arn
    permission_sets = {
      for key, arn in var.adopt.permission_sets : key => "${arn},${local.instance_arn}"
    }
    # managed_policy_arn,permission_set_arn,instance_arn
    managed_policies = {
      for p in var.adopt.managed_policies : "${p.permission_set}|${p.policy_arn}" => join(",", [
        p.policy_arn, var.adopt.permission_sets[p.permission_set], local.instance_arn,
      ])
    }
    # permission_set_arn,instance_arn
    inline_policies = {
      for key in var.adopt.inline_policies : key => "${var.adopt.permission_sets[key]},${local.instance_arn}"
    }
    # principal_id,principal_type,target_id,target_type,permission_set_arn,instance_arn
    assignments = {
      for a in var.adopt.assignments : "${a.user}|${a.permission_set}|${a.account_id}" => join(",", [
        var.adopt.users[a.user], "USER", a.account_id, "AWS_ACCOUNT", var.adopt.permission_sets[a.permission_set], local.instance_arn,
      ])
    }
  }
}

import {
  for_each = local.import_ids.users
  to       = module.access.aws_identitystore_user.this[each.key]
  id       = each.value
}

import {
  for_each = local.import_ids.permission_sets
  to       = module.access.aws_ssoadmin_permission_set.this[each.key]
  id       = each.value
}

import {
  for_each = local.import_ids.managed_policies
  to       = module.access.aws_ssoadmin_managed_policy_attachment.this[each.key]
  id       = each.value
}

import {
  for_each = local.import_ids.inline_policies
  to       = module.access.aws_ssoadmin_permission_set_inline_policy.this[each.key]
  id       = each.value
}

import {
  for_each = local.import_ids.assignments
  to       = module.access.aws_ssoadmin_account_assignment.this[each.key]
  id       = each.value
}

# The state bucket and its configuration always exist, because the backend
# needs them, so they are always adopted. Each is imported by the bucket name.

import {
  to = module.state_bucket.aws_s3_bucket.this
  id = var.state_bucket
}

import {
  to = module.state_bucket.aws_s3_bucket_versioning.this
  id = var.state_bucket
}

import {
  to = module.state_bucket.aws_s3_bucket_server_side_encryption_configuration.this
  id = var.state_bucket
}

import {
  to = module.state_bucket.aws_s3_bucket_public_access_block.this
  id = var.state_bucket
}

import {
  to = module.state_bucket.aws_s3_bucket_ownership_controls.this
  id = var.state_bucket
}

import {
  to = module.state_bucket.aws_s3_bucket_policy.this
  id = var.state_bucket
}
