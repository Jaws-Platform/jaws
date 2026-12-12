# The JAWS components every platform runs: Beacon (with its PostgreSQL image)
# and the Worker. Each component's release CI publishes its images here, from
# its own repository's `publish` environment, and consumers copy them by digest
# into their own private ECR (an ECR pull-through cache rule, or a mirror).
# The private copy stays necessary: Release Tooling pulls from the Tooling
# account's ECR, and Lambda runs images only from private ECR in its region.

locals {
  components = {
    beacon = {
      name          = "Jaws-Platform/beacon"
      repository_id = "1483648515"
      images = {
        jaws-beacon   = "Beacon: the JAWS release controller, run beside its PostgreSQL image by Release Tooling."
        jaws-postgres = "PostgreSQL with Beacon's storage helper (writer fence, WAL archive): Beacon's database image."
      }
    }
    worker = {
      name          = "Jaws-Platform/worker"
      repository_id = "1483967456"
      images = {
        jaws-worker = "Worker: the JAWS Lambda runtime for release admission and project deployments."
      }
    }
  }

  component_images = merge([
    for key, component in local.components : {
      for image, description in component.images : image => { component = key, description = description }
    }
  ]...)
}

# Every release consumers pin lives here: never destroyed or renamed.
resource "aws_ecrpublic_repository" "component" {
  for_each = local.component_images

  repository_name = each.key

  catalog_data {
    description       = each.value.description
    usage_text        = "Copy a release by digest into your own private ECR (an ECR pull-through cache rule for public.ecr.aws does it), and run it from there. Tags are vX.Y.Z and are never replaced."
    architectures     = ["ARM 64"]
    operating_systems = ["Linux"]
  }

  lifecycle {
    prevent_destroy = true
  }
}

# One role per component, outside jaws-* like publish_role: each may push to
# its own component's repositories, and nothing else. No prune: consumers pin
# digests, so every release stays.
module "component_publish_role" {
  for_each = local.components
  source   = "Jaws-Platform/jaws-ci/aws//modules/github-oidc-role"
  version  = "0.14.0"

  name              = "release-infra-publish-${each.key}"
  description       = "Pushes ${each.value.name}'s release images to its ECR Public repositories, for its release runs (environment publish)"
  repository        = each.value.name
  owner_id          = local.repository.owner_id
  repository_id     = each.value.repository_id
  subjects          = ["environment:${local.environment}"]
  oidc_provider_arn = data.aws_iam_openid_connect_provider.github.arn
  component         = "publishing"
  inline_policies = {
    push = {
      Version = "2012-10-17"
      Statement = [
        local.push_policy.Statement[0],
        {
          Sid    = "PushTheComponentImages"
          Effect = "Allow"
          Action = [
            "ecr-public:BatchCheckLayerAvailability",
            "ecr-public:InitiateLayerUpload",
            "ecr-public:UploadLayerPart",
            "ecr-public:CompleteLayerUpload",
            "ecr-public:PutImage",
          ]
          Resource = sort([
            for image, entry in local.component_images :
            aws_ecrpublic_repository.component[image].arn if entry.component == each.key
          ])
        },
      ]
    }
  }
}
