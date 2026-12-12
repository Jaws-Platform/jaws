# Plans the root against a mocked AWS provider: no credentials, no AWS calls.
# Run from release-infra/: terraform init -backend=false && terraform test.
# Never planned against real state by an agent or by CI (AGENTS.md). Every run
# is a plan: the repository's prevent_destroy forbids an apply here.

test {
  parallel = true
}

mock_provider "aws" {
  override_during = plan

  mock_data "aws_caller_identity" {
    defaults = {
      account_id = "570327089884"
    }
  }

  mock_data "aws_iam_openid_connect_provider" {
    defaults = {
      arn = "arn:aws:iam::570327089884:oidc-provider/token.actions.githubusercontent.com"
    }
  }

  mock_resource "aws_ecrpublic_repository" {
    defaults = {
      arn            = "arn:aws:ecr-public::570327089884:repository/jaws"
      repository_uri = "public.ecr.aws/example-alias/jaws"
    }
  }
}

# The component repositories, each with its own address.
override_resource {
  target          = aws_ecrpublic_repository.component["jaws-beacon"]
  override_during = plan
  values          = { arn = "arn:aws:ecr-public::570327089884:repository/jaws-beacon", repository_uri = "public.ecr.aws/example-alias/jaws-beacon" }
}

override_resource {
  target          = aws_ecrpublic_repository.component["jaws-postgres"]
  override_during = plan
  values          = { arn = "arn:aws:ecr-public::570327089884:repository/jaws-postgres", repository_uri = "public.ecr.aws/example-alias/jaws-postgres" }
}

override_resource {
  target          = aws_ecrpublic_repository.component["jaws-worker"]
  override_during = plan
  values          = { arn = "arn:aws:ecr-public::570327089884:repository/jaws-worker", repository_uri = "public.ecr.aws/example-alias/jaws-worker" }
}

run "the_role_may_push_and_prune_that_repository_and_nothing_else" {
  state_key = "the_role_may_push_and_prune_that_repository_and_nothing_else"
  command   = plan

  assert {
    condition = jsonencode(jsondecode(module.publish_role.inline_policies["push"].policy).Statement) == jsonencode([
      { Sid = "LogInToEcrPublic", Effect = "Allow", Action = ["ecr-public:GetAuthorizationToken", "sts:GetServiceBearerToken"], Resource = "*" },
      { Sid = "PushTheJawsImage", Effect = "Allow", Action = ["ecr-public:BatchCheckLayerAvailability", "ecr-public:InitiateLayerUpload", "ecr-public:UploadLayerPart", "ecr-public:CompleteLayerUpload", "ecr-public:PutImage"], Resource = aws_ecrpublic_repository.jaws.arn },
      { Sid = "PruneTheJawsImage", Effect = "Allow", Action = ["ecr-public:DescribeImages", "ecr-public:BatchDeleteImage"], Resource = aws_ecrpublic_repository.jaws.arn },
    ])
    error_message = "the role logs in to ECR Public, pushes to the repository jaws and prunes it, and may do nothing else"
  }

  assert {
    condition     = length(module.publish_role.inline_policies) == 1 && length(module.publish_role.managed_policy_arns) == 0 && length(module.publish_role.managed_policies) == 0
    error_message = "one inline policy, and no managed policy"
  }
}

run "trusts_only_this_repository_s_publish_environment" {
  state_key = "trusts_only_this_repository_s_publish_environment"
  command   = plan

  assert {
    condition = jsondecode(module.publish_role.assume_role_policy).Statement[0].Condition.StringEquals["token.actions.githubusercontent.com:sub"] == [
      "repo:${split("/", local.repository.name)[0]}@${local.repository.owner_id}/${split("/", local.repository.name)[1]}@${local.repository.repository_id}:environment:publish",
    ]
    error_message = "only Jaws-Platform/jaws's publish environment may assume the role, in the immutable subject form"
  }

  assert {
    condition     = !can(jsondecode(module.publish_role.assume_role_policy).Statement[0].Condition.StringLike) && module.publish_role.name == "release-infra-publish"
    error_message = "no wildcard subject, and the role keeps its name, outside jaws-*"
  }
}

run "publishes_one_repository_named_jaws" {
  state_key = "publishes_one_repository_named_jaws"
  command   = plan

  assert {
    condition     = aws_ecrpublic_repository.jaws.repository_name == "jaws"
    error_message = "the repository is named jaws"
  }

  assert {
    condition     = toset(aws_ecrpublic_repository.jaws.catalog_data[0].architectures) == toset(["x86-64"]) && toset(aws_ecrpublic_repository.jaws.catalog_data[0].operating_systems) == toset(["Linux"])
    error_message = "the image is for x86-64 and Linux"
  }

  assert {
    condition     = output.repository_uri == "public.ecr.aws/example-alias/jaws"
    error_message = "repository_uri is the repository's public address"
  }
}

run "publishes_each_component_s_images" {
  state_key = "publishes_each_component_s_images"
  command   = plan

  assert {
    condition     = toset(keys(aws_ecrpublic_repository.component)) == toset(["jaws-beacon", "jaws-postgres", "jaws-worker"])
    error_message = "the component repositories are jaws-beacon, jaws-postgres and jaws-worker"
  }

  assert {
    condition     = alltrue([for r in aws_ecrpublic_repository.component : toset(r.catalog_data[0].architectures) == toset(["ARM 64"]) && toset(r.catalog_data[0].operating_systems) == toset(["Linux"])])
    error_message = "the component images are for ARM 64 and Linux"
  }

  assert {
    condition     = output.component_repository_uris["jaws-beacon"] == "public.ecr.aws/example-alias/jaws-beacon"
    error_message = "component_repository_uris gives each image's public address"
  }
}

run "each_component_role_may_push_its_own_images_and_nothing_else" {
  state_key = "each_component_role_may_push_its_own_images_and_nothing_else"
  command   = plan

  assert {
    condition = jsonencode(jsondecode(module.component_publish_role["beacon"].inline_policies["push"].policy).Statement) == jsonencode([
      { Sid = "LogInToEcrPublic", Effect = "Allow", Action = ["ecr-public:GetAuthorizationToken", "sts:GetServiceBearerToken"], Resource = "*" },
      { Sid = "PushTheComponentImages", Effect = "Allow", Action = ["ecr-public:BatchCheckLayerAvailability", "ecr-public:InitiateLayerUpload", "ecr-public:UploadLayerPart", "ecr-public:CompleteLayerUpload", "ecr-public:PutImage"], Resource = ["arn:aws:ecr-public::570327089884:repository/jaws-beacon", "arn:aws:ecr-public::570327089884:repository/jaws-postgres"] },
    ])
    error_message = "Beacon's role logs in and pushes to jaws-beacon and jaws-postgres, and may do nothing else"
  }

  assert {
    condition     = jsondecode(module.component_publish_role["worker"].inline_policies["push"].policy).Statement[1].Resource == ["arn:aws:ecr-public::570327089884:repository/jaws-worker"]
    error_message = "the Worker's role pushes to jaws-worker alone"
  }

  assert {
    condition     = alltrue([for k, r in module.component_publish_role : length(r.inline_policies) == 1 && length(r.managed_policy_arns) == 0 && length(r.managed_policies) == 0 && r.name == "release-infra-publish-${k}"])
    error_message = "one inline policy each, no managed policy, and names outside jaws-*"
  }
}

run "each_component_role_trusts_only_its_repository_s_publish_environment" {
  state_key = "each_component_role_trusts_only_its_repository_s_publish_environment"
  command   = plan

  assert {
    condition = alltrue([for k, c in local.components :
      jsondecode(module.component_publish_role[k].assume_role_policy).Statement[0].Condition.StringEquals["token.actions.githubusercontent.com:sub"] == [
        "repo:Jaws-Platform@${local.repository.owner_id}/${split("/", c.name)[1]}@${c.repository_id}:environment:publish",
      ] && !can(jsondecode(module.component_publish_role[k].assume_role_policy).Statement[0].Condition.StringLike)
    ])
    error_message = "only each component repository's publish environment may assume its role, in the immutable subject form"
  }
}

run "refuses_credentials_of_another_account" {
  state_key = "refuses_credentials_of_another_account"
  command   = plan

  override_data {
    target = data.aws_caller_identity.current
    values = {
      account_id = "111122223333"
    }
  }

  expect_failures = [data.aws_caller_identity.current]
}

run "is_tagged_as_jaws_s_own" {
  state_key = "is_tagged_as_jaws_s_own"
  command   = plan

  assert {
    condition = jsonencode(module.context.tags) == jsonencode({
      Organization = "Jaws-Platform"
      Project      = "jaws"
      Environment  = "prod"
      Repository   = "Jaws-Platform/jaws"
      ManagedBy    = "JAWS"
      Owner        = "Jaws-Platform"
    })
    error_message = "the repository and the role carry Jaws's own tags"
  }
}
