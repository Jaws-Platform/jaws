from __future__ import annotations

import copy
import re
from pathlib import Path
from typing import Any

import pytest
import yaml

from jaws.errors import ConfigError
from jaws.project import DATABRICKS_RESERVED_TAGS
from jaws.settings import (
    RESERVED_TAG_KEYS,
    PlatformHub,
    PlatformRepository,
    ProjectGuardrails,
    Settings,
    databricks_defaults,
    load_document,
    load_settings,
    monitoring_secrets_prefix,
    parse_duration,
)
from jaws.site import REQUIRED_TAGS, TOOL_TAGS, load_site_config
from tests.conftest import (
    CONFIG_DIR,
    FIXTURES,
    TEST_OWNER,
    fixture_config,
    offboard,
    project_entry,
    repo_config,
    with_guardrails,
)
from tests.test_foundation_fixtures import _without_private_sites


def test_repository_config_loads() -> None:
    settings = load_settings(CONFIG_DIR, environ={})
    assert settings.ecr.repository == "jaws-cli"
    assert settings.state.bucket == "jaws-terraform-state-222222222222"
    assert settings.dns.zone == "example.com"


def test_the_cli_image_repository_is_optional(tmp_path: Path) -> None:
    raw = fixture_config()
    raw["ecr"].pop("repository")
    settings = _load_raw(tmp_path, raw)
    assert settings.ecr.repository is None
    assert settings.ecr.keep_release_images == 20


def test_one_file_reads_like_the_directory(tmp_path: Path) -> None:
    path = tmp_path / "config.yaml"
    path.write_text(yaml.safe_dump(repo_config()))
    assert load_settings(path, environ={}) == load_settings(CONFIG_DIR, environ={})


def test_a_section_in_two_files_is_refused(tmp_path: Path) -> None:
    (tmp_path / "a.yaml").write_text(yaml.safe_dump({"dns": {"zone": "a.example"}}))
    (tmp_path / "b.yaml").write_text(yaml.safe_dump({"dns": {"zone": "b.example"}}))
    with pytest.raises(ConfigError, match=r"b\.yaml: section 'dns' is already in a\.yaml"):
        load_document(tmp_path)


def test_a_yml_file_is_refused_rather_than_skipped(tmp_path: Path) -> None:
    (tmp_path / "plan.yml").write_text(yaml.safe_dump({"plan": {"comment_max_bytes": 1024}}))
    with pytest.raises(ConfigError, match=r"plan\.yml: config files end in \.yaml"):
        load_document(tmp_path)


def test_an_empty_directory_is_refused(tmp_path: Path) -> None:
    with pytest.raises(ConfigError, match=r"no \.yaml files"):
        load_document(tmp_path)


def test_the_config_is_read_as_terraform_and_yq_read_it(tmp_path: Path) -> None:
    """YAML 1.2's booleans, true and false only: PyYAML's YAML 1.1 would read the
    schedule's `on:` and `off:` keys (and yes, no) as booleans, while the
    workflows' yq reads them as strings. (Terraform's yamldecode reads a bare
    `on:` key as "true"; monitoring/ accepts either.)"""
    (tmp_path / "a.yaml").write_text(
        'a:\n  on: "08:00"\n  off: "24:00"\n  yes: no\n  flag: true\n  other: False\n'
    )
    assert load_document(tmp_path) == {
        "a": {"on": "08:00", "off": "24:00", "yes": "no", "flag": True, "other": False}
    }
    assert load_document(CONFIG_DIR)["monitoring"]["schedule"]["on"] == "08:00"


def test_state_key_template(settings: Settings) -> None:
    assert settings.state_key("guitar", "prod") == "project=guitar/env=prod/guitar-prod.tfstate"


@pytest.mark.parametrize(("value", "seconds"), [("120s", 120), ("15m", 900), ("1h", 3600)])
def test_parse_duration(value: str, seconds: int) -> None:
    assert parse_duration(value) == seconds


def test_parse_duration_rejects_garbage() -> None:
    with pytest.raises(ValueError, match="duration"):
        parse_duration("soon")


def _write(tmp_path: Path, mutate: dict[str, object]) -> Path:
    raw = fixture_config()
    for dotted, value in mutate.items():
        section, key = dotted.split(".")
        raw.setdefault(section, {})[key] = value
    path = tmp_path / "config.yaml"
    path.write_text(yaml.safe_dump(raw))
    return path


def test_unknown_key_is_rejected(tmp_path: Path) -> None:
    path = _write(tmp_path, {"state.bukcet": "typo"})
    with pytest.raises(ConfigError, match=r"state\.bukcet"):
        load_settings(path, environ={})


def test_key_template_needs_placeholders(tmp_path: Path) -> None:
    path = _write(tmp_path, {"state.key_template": "project={project}/state.tfstate"})
    with pytest.raises(ConfigError, match="environment"):
        load_settings(path, environ={})


def test_bad_duration_is_a_config_error(tmp_path: Path) -> None:
    path = _write(tmp_path, {"terraform.lock_timeout": "soon"})
    with pytest.raises(ConfigError, match="lock_timeout"):
        load_settings(path, environ={})


def test_env_overrides_only_logging(tmp_path: Path) -> None:
    settings = load_settings(
        CONFIG_DIR,
        environ={"JAWS_LOG_LEVEL": "debug", "JAWS_LOG_FORMAT": "json", "JAWS_STATE_BUCKET": "evil"},
    )
    assert settings.tool.log_level == "debug"
    assert settings.tool.log_format == "json"
    assert settings.state.bucket == "jaws-terraform-state-222222222222"


def test_missing_file_is_a_config_error(tmp_path: Path) -> None:
    with pytest.raises(ConfigError, match="not found"):
        load_settings(tmp_path / "nope.yaml", environ={})


def test_bot_section_defaults(settings: Settings) -> None:
    assert settings.bot.health_log_pattern == "awaiting challenges"
    assert settings.bot.health_seconds == 90
    assert settings.bot.records_prefix == "records/"
    assert settings.bot.availability_zones == (
        "us-east-1a", "us-east-1b", "us-east-1c", "us-east-1d", "us-east-1f",
    )  # fmt: skip


def test_aws_account_is_configured(settings: Settings) -> None:
    """The one place the account ID lives: workflows build role ARNs from it."""
    assert settings.aws.primary == "production"
    assert settings.aws.account_id == "222222222222"
    assert settings.aws.admin_role_arn is not None
    assert settings.aws.admin_role_arn.startswith("arn:aws:iam::222222222222:role/aws-reserved/")


def test_the_registry_records_every_account_by_type(settings: Settings) -> None:
    """jaws builds in the primary account and only records the others."""
    by_type = {t: {n: a.account_id for n, a in settings.aws.of_type(t).items()} for t in
               ("management", "development", "staging", "production")}  # fmt: skip
    assert by_type == {
        "management": {"management": "111111111111"},
        "development": {"development": "333333333333"},
        "staging": {},
        "production": {"production": "222222222222"},
    }
    assert all(a.description for a in settings.aws.accounts.values())


def _load_aws(tmp_path: Path, aws: dict[str, Any]) -> Settings:
    raw = repo_config()
    raw["aws"] = aws
    if "access" not in aws:  # a private site's users are people of aws.access
        _without_private_sites(raw)
    path = tmp_path / "config.yaml"
    path.write_text(yaml.safe_dump(raw))
    return load_settings(path, environ={})


def _registry() -> dict[str, Any]:
    aws: dict[str, Any] = repo_config()["aws"]
    return aws


def test_an_account_id_must_be_twelve_digits(tmp_path: Path) -> None:
    aws = _registry()
    aws["accounts"]["development"]["account_id"] = "85967401765"
    with pytest.raises(ConfigError, match=r"accounts\.development\.account_id"):
        _load_aws(tmp_path, aws)


def test_two_accounts_cannot_share_an_id(tmp_path: Path) -> None:
    aws = _registry()
    aws["accounts"]["development"]["account_id"] = "222222222222"
    with pytest.raises(
        ConfigError,
        match=r"accounts (development and production|production and development) are both "
        r"222222222222",
    ):
        _load_aws(tmp_path, aws)


def test_the_primary_account_must_be_in_the_registry(tmp_path: Path) -> None:
    aws = _registry()
    aws["primary"] = "prod"
    with pytest.raises(ConfigError, match="primary 'prod' is not in the registry"):
        _load_aws(tmp_path, aws)


def test_jaws_never_builds_in_the_management_account(tmp_path: Path) -> None:
    aws = _registry()
    aws["primary"] = "management"
    with pytest.raises(ConfigError, match="primary 'management' is the management account"):
        _load_aws(tmp_path, aws)


def test_an_organization_has_one_management_account(tmp_path: Path) -> None:
    aws = _registry()
    aws["accounts"]["development"]["type"] = "management"
    with pytest.raises(ConfigError, match="all of type management"):
        _load_aws(tmp_path, aws)


def test_an_account_type_is_one_of_the_known_types(tmp_path: Path) -> None:
    aws = _registry()
    aws["accounts"]["development"]["type"] = "sandbox"
    with pytest.raises(ConfigError, match=r"accounts\.development\.type"):
        _load_aws(tmp_path, aws)


def test_the_admin_role_must_be_in_its_account(tmp_path: Path) -> None:
    aws = _registry()
    role = aws["accounts"]["production"]["admin_role_arn"]
    aws["accounts"]["production"]["admin_role_arn"] = role.replace("222222222222", "111111111111")
    with pytest.raises(ConfigError, match="is not a role in account 222222222222"):
        _load_aws(tmp_path, aws)


def test_accounts_may_have_any_names(tmp_path: Path) -> None:
    """Someone else's registry: their own names, a staging account, no management."""
    settings = _load_aws(
        tmp_path,
        {
            "primary": "prod",
            "accounts": {
                "dev": {"type": "development", "account_id": "111111111111"},
                "stg": {"type": "staging", "account_id": "222222222222"},
                "prod": {"type": "production", "account_id": "333333333333"},
            },
        },
    )
    assert settings.aws.account_id == "333333333333"
    assert settings.aws.admin_role_arn is None
    assert list(settings.aws.of_type("staging")) == ["stg"]
    assert settings.aws.of_type("management") == {}


@pytest.mark.parametrize("legacy", ["management", "development", "production"])
def test_the_old_account_sections_point_at_the_registry(tmp_path: Path, legacy: str) -> None:
    raw = repo_config()
    raw[legacy] = {"account_id": "111111111111"}
    path = tmp_path / "config.yaml"
    path.write_text(yaml.safe_dump(raw))
    with pytest.raises(
        ConfigError, match=rf"{legacy}: the accounts are the registry in aws\.accounts"
    ):
        load_settings(path, environ={})


def test_the_old_aws_account_id_points_at_the_registry(tmp_path: Path) -> None:
    with pytest.raises(ConfigError, match=r"aws\.account_id: the accounts are the registry"):
        _load_aws(tmp_path, {"account_id": "222222222222"})


def test_bot_amis_are_validated(tmp_path: Path) -> None:
    raw = repo_config()
    raw["bot"]["amis"] = {"x86_64": "ami-04b938437b69a2c9c"}  # an ID, not a name
    path = tmp_path / "config.yaml"
    path.write_text(yaml.safe_dump(raw))
    with pytest.raises(ConfigError, match="amis"):
        load_settings(path, environ={})


def test_bot_amis_only_name_known_architectures(tmp_path: Path) -> None:
    raw = repo_config()
    raw["bot"]["amis"] = {"riscv64": "ami-0123456789abcdef0"}
    path = tmp_path / "config.yaml"
    path.write_text(yaml.safe_dump(raw))
    with pytest.raises(ConfigError, match="amis"):
        load_settings(path, environ={})


def test_bot_ami_name_must_match_its_architecture(tmp_path: Path) -> None:
    raw = repo_config()
    raw["bot"]["amis"] = {"x86_64": "al2023-ami-2023.9.20251027.0-kernel-6.1-arm64"}
    path = tmp_path / "config.yaml"
    path.write_text(yaml.safe_dump(raw))
    with pytest.raises(ConfigError, match="must end in -x86_64"):
        load_settings(path, environ={})


def test_bot_asset_wait(settings: Settings) -> None:
    """How long a build waits for a release's assets to be attached."""
    assert settings.bot.asset_wait_seconds == 1800


def test_tasks_section(settings: Settings) -> None:
    assert settings.tasks.rust_toolchain == "1.99.1"
    assert settings.tasks.poll_seconds == 5


@pytest.mark.parametrize("bad", ["", "1.99.1; rm -rf /", "Stable", "1.99.1 "])
def test_tasks_toolchain_is_a_rustup_name(tmp_path: Path, bad: str) -> None:
    with pytest.raises(ConfigError, match="rust_toolchain"):
        load_settings(_write(tmp_path, {"tasks.rust_toolchain": bad}), environ={})


@pytest.mark.parametrize("bad", [0, 61])
def test_tasks_poll_bounds(tmp_path: Path, bad: int) -> None:
    with pytest.raises(ConfigError, match="poll_seconds"):
        load_settings(_write(tmp_path, {"tasks.poll_seconds": bad}), environ={})


def test_task_limits_and_default_ceiling(settings: Settings) -> None:
    assert settings.tasks.limits.model_dump() == {
        "max_hours": 6,
        "max_vcpus": 256,
        "root_volume_gb": 200,
    }
    assert settings.tasks.max_run_cost_usd == 50


def test_braveheart_guardrails_match_the_previous_lists(settings: Settings) -> None:
    guardrails = settings.projects["braveheart"]
    assert guardrails.instance_types == (
        "c8a.xlarge",
        "c8a.8xlarge",
        "c8a.16xlarge",
        "g6.xlarge",
        "g6.2xlarge",
        "g6e.xlarge",
    )
    assert guardrails.task_profiles == ("cpu", "gpu", "sprt", "match", "datagen", "relabel")
    assert list(guardrails.datasets) == ["jaws-braveheart-nnue"]
    retention = guardrails.datasets["jaws-braveheart-nnue"]
    assert retention.write_once == ()
    assert retention.expire_prefixes == {}
    assert retention.expire_noncurrent_days is None
    assert retention.versioning is False
    assert guardrails.max_run_cost_usd is None


def test_run_cost_ceiling_defaults_and_overrides(settings: Settings) -> None:
    assert settings.run_cost_ceiling("braveheart") == 50
    assert settings.run_cost_ceiling("not-registered") == 50
    raised = with_guardrails(settings, "big", ProjectGuardrails(max_run_cost_usd=80))
    assert raised.run_cost_ceiling("big") == 80
    assert raised.run_cost_ceiling("braveheart") == 50


def _entry(guardrails: object, **onboarding: object) -> dict[str, object]:
    """A raw research project entry with `guardrails` (a mapping)."""
    entry: dict[str, object] = {
        "description": "A sample",
        "type": "research",
        "repository": "sample",
        "repository_id": "1",
    }
    entry.update(guardrails)  # type: ignore[call-overload]
    entry.update(onboarding)
    return entry


def _with_projects(tmp_path: Path, projects: dict[str, object]) -> Path:
    """The repository's config with only `projects` (key -> raw entry, or the guardrails
    of a research project) onboarded, under the suite's owner."""
    raw = repo_config()
    raw["projects"] = {
        TEST_OWNER: {
            "owner_id": "100000",
            "projects": {
                k: v if isinstance(v, dict) and "type" in v else _entry(v)
                for k, v in projects.items()
            },
        }
    }
    del raw["databricks"]  # its projects are replaced here, and it needs one
    path = tmp_path / "config.yaml"
    path.write_text(yaml.safe_dump(raw))
    return path


def test_the_registry_onboards_every_project_once(settings: Settings) -> None:
    real = load_settings(CONFIG_DIR, environ={})
    by_type = {t: sorted(k for k, p in real.projects.items() if p.type == t)
               for t in ("site", "bot", "research", "databricks", "mirror",
                         "private-site")}  # fmt: skip
    assert by_type == {
        "site": ["cs-survival-guide", "guitar-knowledge-base", "main-site"],
        "bot": ["braveheart-bot"],
        "research": [
            "braveheart",
            "braveheart-selfplay",
            "braveheart-trainer",
            "pi-benchmarks",
            "pi-prover",
            "prog-strength-archive",
        ],
        "databricks": ["braveheart-databricks"],
        "mirror": ["field-notes", "handbook"],
        "private-site": ["internal"],
    }
    assert all(p.description for p in real.projects.values())
    assert real.repository("pi-prover") == "Pi-Mathematical-Reasoning/pi"
    assert real.repository("main-site") == "example-owner/site"
    assert real.owners["Braveheart-Chess"].owner_id == "10000003"


@pytest.mark.parametrize(
    ("entry", "message"),
    [
        (_entry({}, type="site"), "a site needs its domain"),
        (
            _entry({"task_profiles": ["cpu"]}, type="site", domain="x.example.com"),
            "drop task_profiles",
        ),
        (_entry({}, domain="x.example.com"), "only a site or a private site has a domain"),
        (
            _entry({}, production_publisher="core"),
            "only a site, private site or mirror may set production_publisher",
        ),
        (
            _entry({}, type="site", domain="x.example.com", production_publisher="other"),
            "production_publisher",
        ),
        (_entry({}, type="databricks"), "needs its databricks entry"),
        (_entry({}, type="pipeline"), r"\.type"),
        (_entry({}, repository_id="R_123"), "repository_id"),
        (_entry({}, description=""), "description"),
    ],
    ids=[
        "site-domain",
        "site-tasks",
        "domain-not-site",
        "publisher-not-site",
        "unknown-publisher",
        "databricks-entry",
        "type",
        "id",
        "description",
    ],
)
def test_an_entry_fits_its_type(tmp_path: Path, entry: dict[str, object], message: str) -> None:
    with pytest.raises(ConfigError, match=message):
        load_settings(_with_projects(tmp_path, {"p": entry}), environ={})


def test_a_mirror_entry_loads(tmp_path: Path) -> None:
    projects: dict[str, object] = {
        "handbook": _entry({}, type="mirror"),
        "field-notes": _entry(
            {"mirror": {"expire_noncurrent_days": 365}}, type="mirror", repository="notes"
        ),
    }
    loaded = load_settings(_with_projects(tmp_path, projects), environ={})
    handbook, notes = loaded.projects["handbook"], loaded.projects["field-notes"]
    assert handbook.type == "mirror"
    assert handbook.mirror is None
    assert notes.mirror is not None
    assert notes.mirror.expire_noncurrent_days == 365
    assert loaded.repository("field-notes") == f"{TEST_OWNER}/notes"


def test_no_site_may_take_a_mirror_s_bucket(tmp_path: Path) -> None:
    """A site's bucket is <name_root>-<key>, and a mirror's <name_root>-<key>-mirror."""
    projects: dict[str, object] = {
        "handbook": _entry({}, type="mirror"),
        "handbook-mirror": _entry({}, type="site", domain="handbook.example.com", repository="x"),
    }
    with pytest.raises(ConfigError, match=r"jaws-handbook-mirror.*handbook.*handbook-mirror"):
        load_settings(_with_projects(tmp_path, projects), environ={})


def test_no_dataset_may_take_a_mirror_s_bucket(tmp_path: Path) -> None:
    projects: dict[str, object] = {
        "handbook": _entry({}, type="mirror"),
        "other": _entry(
            {"datasets": {"jaws-handbook-mirror": {"prefix": "data/"}}}, repository="other"
        ),
    }
    with pytest.raises(ConfigError, match=r"jaws-handbook-mirror.*handbook.*other"):
        load_settings(_with_projects(tmp_path, projects), environ={})


@pytest.mark.parametrize(
    ("entry", "message"),
    [
        (
            _entry({"mirror": {"expire_noncurrent_days": 0}}, type="mirror"),
            "expire_noncurrent_days",
        ),
        (
            _entry({}, type="mirror", domain="x.example.com"),
            "only a site or a private site has a domain",
        ),
        (
            _entry({"datasets": {"jaws-p-data": {"prefix": "data/"}}}, type="mirror"),
            "a mirror runs no tasks and has no datasets: drop datasets",
        ),
        (_entry({"instance_types": ["c8a.xlarge"]}, type="mirror"), "drop instance_types"),
        (_entry({"task_profiles": ["cpu"]}, type="mirror"), "drop task_profiles"),
        (_entry({"max_run_cost_usd": 5}, type="mirror"), "drop max_run_cost_usd"),
        (_entry({"mirror": {}}), "only a mirror has a mirror entry"),
        (
            _entry({"mirror": {}}, type="site", domain="x.example.com"),
            "only a mirror has a mirror entry",
        ),
    ],
    ids=[
        "expiry-below-one",
        "domain",
        "datasets",
        "instance-types",
        "task-profiles",
        "run-cost",
        "research-with-mirror",
        "site-with-mirror",
    ],
)
def test_a_mirror_entry_fits_its_type(
    tmp_path: Path, entry: dict[str, object], message: str
) -> None:
    with pytest.raises(ConfigError, match=message):
        load_settings(_with_projects(tmp_path, {"p": entry}), environ={})


# -- private sites and mirror readers ------------------------------------------------


def _readers(raw: dict[str, Any], mirror: str) -> dict[str, Any]:
    """A raw mirror entry's readers, made empty if it has none."""
    readers: dict[str, Any] = (
        project_entry(raw, mirror).setdefault("mirror", {}).setdefault("readers", {})
    )
    return readers


def _rekey(raw: dict[str, Any], old: str, new: str) -> None:
    """Rename project `old` to `new` in a raw config, and in every mirror's readers."""
    for group in raw["projects"].values():
        projects = group["projects"]
        if old in projects:
            group["projects"] = {new if k == old else k: v for k, v in projects.items()}
        for entry in group["projects"].values():
            readers = (entry.get("mirror") or {}).get("readers") or {}
            if old in readers:
                readers[new] = readers.pop(old)


def test_a_private_site_entry_loads() -> None:
    settings = load_settings(CONFIG_DIR, environ={})
    internal = settings.projects["internal"]
    assert internal.type == "private-site"
    assert internal.domain == "internal.example.com"
    assert internal.sign_in is not None
    assert internal.sign_in.users == ("owner-one",)
    assert settings.repository("internal") == "example-owner/internal"
    assert settings.sign_in_domain == "sign-in.example.com"


def test_a_private_site_can_select_the_core_publisher(tmp_path: Path) -> None:
    raw = repo_config()
    entry = project_entry(raw, "internal")
    entry["production_publisher"] = "core"
    assert _load_raw(tmp_path, raw).projects["internal"].production_publisher == "core"

    entry["production_publisher"] = "apply"
    with pytest.raises(ConfigError, match="must be core or omitted"):
        _load_raw(tmp_path, raw)


def test_a_mirror_can_select_the_core_publisher(tmp_path: Path) -> None:
    raw = repo_config()
    entry = project_entry(raw, "handbook")
    entry["production_publisher"] = "core"
    assert _load_raw(tmp_path, raw).projects["handbook"].production_publisher == "core"

    entry["production_publisher"] = "apply"
    with pytest.raises(ConfigError, match="must be core or omitted"):
        _load_raw(tmp_path, raw)


@pytest.mark.parametrize("field", ["domain", "sign_in"])
def test_a_private_site_needs_its_domain_and_sign_in(tmp_path: Path, field: str) -> None:
    raw = repo_config()
    del project_entry(raw, "internal")[field]
    with pytest.raises(ConfigError, match=rf"a private site needs its {field}"):
        _load_raw(tmp_path, raw)


@pytest.mark.parametrize(("key", "kind"), [("main-site", "site"), ("handbook", "mirror")])
def test_only_a_private_site_has_sign_in(tmp_path: Path, key: str, kind: str) -> None:
    raw = repo_config()
    project_entry(raw, key)["sign_in"] = {"users": ["owner-one"]}
    with pytest.raises(
        ConfigError, match=rf"only a private site has sign_in, and this is a {kind} project"
    ):
        _load_raw(tmp_path, raw)


@pytest.mark.parametrize("field", ["instance_types", "datasets", "databricks", "mirror"])
def test_a_private_site_runs_no_tasks(tmp_path: Path, field: str) -> None:
    raw = repo_config()
    value = {
        "instance_types": ["c8a.xlarge"],
        "datasets": {"jaws-internal-data": {"prefix": "data/"}},
        "databricks": copy.deepcopy(project_entry(raw, "braveheart-databricks")["databricks"]),
        "mirror": {},
    }[field]
    project_entry(raw, "internal")[field] = value
    with pytest.raises(ConfigError, match=rf"a private site runs no tasks.*: drop {field}$"):
        _load_raw(tmp_path, raw)


@pytest.mark.parametrize(
    ("edit", "message"),
    [
        (
            lambda raw: project_entry(raw, "internal").update(sign_in={"users": ["someone"]}),
            r"private site internal: sign_in\.users names someone, which is not a key of "
            r"aws\.access\.users",
        ),
        (
            lambda raw: raw["aws"].pop("access"),
            r"private site internal: .*aws\.access",
        ),
        (
            lambda raw: project_entry(raw, "internal").update(sign_in={"users": []}),
            r"internal\.sign_in\.users",
        ),
        (
            lambda raw: project_entry(raw, "internal").update(
                sign_in={"users": ["owner-one", "owner-one"]}
            ),
            r"internal\.sign_in\.users: .*owner-one twice",
        ),
    ],
    ids=["unknown-user", "no-access", "no-users", "repeated-user"],
)
def test_sign_in_users_are_access_users(tmp_path: Path, edit: Any, message: str) -> None:
    raw = repo_config()
    edit(raw)
    with pytest.raises(ConfigError, match=message):
        _load_raw(tmp_path, raw)


@pytest.mark.parametrize(
    ("domain", "reason"),
    [
        ("internal.example.org", r"is not the dns zone example\.com or a name in it"),
        ("guitar.example.com", r"is project guitar-knowledge-base's domain too"),
        ("sign-in.example.com", r"is the platform's sign-in domain"),
        ("grafana.example.com", r"is monitoring\.domain"),
        (
            "preview.guitar.example.com",
            r"is the site guitar-knowledge-base's preview name, .*preview certificate and CI "
            r"roles own",
        ),
        (
            "docs.preview.guitar.example.com",
            r"is under preview\.guitar\.example\.com, .*guitar-knowledge-base",
        ),
        (
            "internal.guitar.example.com",
            r"is under guitar\.example\.com, the site guitar-knowledge-base's domain, whose CI "
            r"roles may write _\*\.guitar\.example\.com .*validation record.*jaws#418",
        ),
    ],
    ids=[
        "outside-the-zone",
        "another-project-s",
        "sign-in",
        "monitoring",
        "a-site-s-preview-name",
        "under-a-site-s-preview-name",
        "under-a-site-s-domain",
    ],
)
def test_a_private_site_s_domain_is_its_own(tmp_path: Path, domain: str, reason: str) -> None:
    raw = repo_config()
    assert raw["monitoring"]["domain"] == "grafana.example.com"
    project_entry(raw, "internal")["domain"] = domain
    with pytest.raises(
        ConfigError, match=rf"private site internal: domain {re.escape(domain)} {reason}"
    ):
        _load_raw(tmp_path, raw)


def test_a_private_site_may_sit_under_a_site_at_the_apex(tmp_path: Path) -> None:
    """The apex site's CI roles may write _*.<zone>, every validation record in the zone,
    so refusing would refuse every private site: an open decision, Jaws-Platform/jaws#418."""
    raw = repo_config()
    assert project_entry(raw, "main-site")["domain"] == raw["dns"]["zone"] == "example.com"
    assert project_entry(raw, "internal")["domain"] == "internal.example.com"
    assert _load_raw(tmp_path, raw).projects["internal"].domain == "internal.example.com"


@pytest.mark.parametrize(
    ("edit", "message"),
    [
        (
            lambda raw: project_entry(raw, "main-site").update(domain="sign-in.example.com"),
            r"project main-site: domain sign-in\.example\.com is the platform's sign-in domain",
        ),
        (
            lambda raw: raw["monitoring"].update(domain="sign-in.example.com"),
            r"monitoring\.domain sign-in\.example\.com is the platform's sign-in domain",
        ),
    ],
    ids=["a-site", "monitoring"],
)
def test_no_project_takes_the_sign_in_domain_beside_a_private_site(
    tmp_path: Path, edit: Any, message: str
) -> None:
    raw = repo_config()
    edit(raw)
    with pytest.raises(ConfigError, match=message):
        _load_raw(tmp_path, raw)
    offboard(raw, "internal")
    del project_entry(raw, "handbook")["mirror"]
    assert "internal" not in _load_raw(tmp_path, raw).projects


def test_mirror_readers_load() -> None:
    projects = load_settings(CONFIG_DIR, environ={}).projects
    handbook, notes = projects["handbook"].mirror, projects["field-notes"].mirror
    assert handbook is not None
    assert handbook.readers == {"internal": ("documents/policies/", "documents/onboarding/")}
    assert handbook.expire_noncurrent_days is None
    assert notes is not None
    assert notes.readers == {}


@pytest.mark.parametrize(
    "folders",
    [
        [""],
        ["/"],
        ["documents"],
        ["/documents/"],
        ["documents//x/"],
        ["./documents/"],
        ["documents/../x/"],
        ["docs/*/"],
        ["docs?/"],
        ["doc s/"],
        ["dokumente/ü/"],
        ["documents/\n"],
        ["documents/", "documents/tax/"],
        ["documents/tax/", "documents/"],
        ["documents/", "documents/"],
    ],
    ids=[
        "empty",
        "root",
        "no-slash",
        "absolute",
        "empty-segment",
        "dot",
        "dot-dot",
        "star",
        "question-mark",
        "space",
        "non-ascii",
        "newline",
        "overlap",
        "overlap-the-other-way",
        "repeated",
    ],
)
def test_a_reader_folder_is_a_plain_key_prefix(tmp_path: Path, folders: list[str]) -> None:
    raw = repo_config()
    _readers(raw, "handbook")["internal"] = folders
    with pytest.raises(
        ConfigError,
        match=rf"handbook: .*mirror\.readers\.internal: .*{re.escape(repr(folders[-1]))}",
    ):
        _load_raw(tmp_path, raw)


def test_a_reader_has_a_folder(tmp_path: Path) -> None:
    raw = repo_config()
    _readers(raw, "handbook")["internal"] = []
    with pytest.raises(ConfigError, match=r"readers\.internal grants no folder"):
        _load_raw(tmp_path, raw)


def test_a_reader_folder_s_path_pattern_fits(tmp_path: Path) -> None:
    """CloudFront caps a path pattern, here /files/<mirror>/<folder>*, at 255 characters."""

    def granted(length: int) -> tuple[dict[str, Any], str]:
        raw = repo_config()
        folder = "a" * (length - len("/files/handbook/*") - 1) + "/"
        _readers(raw, "handbook")["internal"] = [folder]
        return raw, folder

    raw, folder = granted(255)
    assert len(f"/files/handbook/{folder}*") == 255
    _load_raw(tmp_path, raw)
    raw, folder = granted(256)
    with pytest.raises(
        ConfigError,
        match=rf"mirror handbook: mirror\.readers\.internal: folder {re.escape(repr(folder))} "
        r"makes the path pattern /files/handbook/a+/\* 256 characters; CloudFront allows at "
        "most 255",
    ):
        _load_raw(tmp_path, raw)


@pytest.mark.parametrize("reader", ["main-site", "nobody"])
def test_a_reader_is_a_private_site(tmp_path: Path, reader: str) -> None:
    raw = repo_config()
    _readers(raw, "handbook")[reader] = ["documents/"]
    with pytest.raises(
        ConfigError,
        match=rf"mirror handbook: mirror\.readers names {reader}, which is not a private-site "
        "project",
    ):
        _load_raw(tmp_path, raw)


def test_a_private_site_reads_at_most_24_folders(tmp_path: Path) -> None:
    raw = repo_config()
    _readers(raw, "handbook")["internal"] = [f"handbook-{n}/" for n in range(12)]
    _readers(raw, "field-notes")["internal"] = [f"notes-{n}/" for n in range(12)]
    _load_raw(tmp_path, raw)
    _readers(raw, "field-notes")["internal"].append("notes-12/")
    with pytest.raises(
        ConfigError, match=r"private site internal reads 25 mirror folders .*at most 24"
    ):
        _load_raw(tmp_path, raw)


def test_a_private_site_s_names_fit(tmp_path: Path) -> None:
    """Its sign-in function and role, and each of its mirrors' origin access controls."""
    root = repo_config()["context"]["name_root"]

    def renamed(length: int) -> dict[str, Any]:
        raw = repo_config()
        del project_entry(raw, "handbook")["mirror"]  # its origin access control is longer
        _rekey(raw, "internal", "p" * (length - len(f"{root}--sign-in")))
        return raw

    _load_raw(tmp_path, renamed(64))
    with pytest.raises(ConfigError, match=r"sign-in function .* is 65 characters.*at most 64"):
        _load_raw(tmp_path, renamed(65))

    def read_by(length: int) -> dict[str, Any]:
        raw = repo_config()
        mirror = "m" * (length - len(f"{root}-internal/files/"))
        project_entry(raw, "handbook")["mirror"]["readers"] = {}
        _rekey(raw, "handbook", mirror)
        _readers(raw, mirror)["internal"] = ["documents/"]
        return raw

    _load_raw(tmp_path, read_by(64))
    with pytest.raises(
        ConfigError,
        match=r"private site internal: its origin access control for mirror m+, .* is 65 "
        r"characters.*at most 64",
    ):
        _load_raw(tmp_path, read_by(65))


def test_a_private_site_may_not_take_a_mirror_s_bucket(tmp_path: Path) -> None:
    """A private site's bucket is <name_root>-<key>, as a site's is."""
    raw = repo_config()
    _rekey(raw, "internal", "handbook-mirror")
    with pytest.raises(
        ConfigError,
        match=r"the bucket jaws-handbook-mirror is the mirror handbook's and the private site "
        "handbook-mirror's",
    ):
        _load_raw(tmp_path, raw)


def test_a_project_key_is_unique_across_owners(tmp_path: Path) -> None:
    raw = repo_config()
    raw["projects"]["Another-Org"] = {
        "owner_id": "200000",
        "projects": {"pi-prover": project_entry(raw, "pi-prover")},
    }
    path = tmp_path / "config.yaml"
    path.write_text(yaml.safe_dump(raw))
    with pytest.raises(
        ConfigError,
        match=r"'pi-prover' is onboarded under both (Another-Org|Pi-Mathematical-Reasoning) and",
    ):
        load_settings(path, environ={})


@pytest.mark.parametrize(
    ("owner", "group", "message"),
    [
        (
            "Bad Owner",
            {"owner_id": "1", "projects": {"p": _entry({})}},
            "not a GitHub organization",
        ),
        ("Good-Owner", {"owner_id": "one", "projects": {"p": _entry({})}}, "owner_id"),
        ("Good-Owner", {"owner_id": "1", "projects": {}}, "projects"),
        ("Good-Owner", {"owner_id": "1", "projects": {"Bad_Key": _entry({})}}, "kebab-case"),
    ],
    ids=["owner-name", "owner-id", "no-projects", "project-key"],
)
def test_an_owner_is_a_github_account_with_projects(
    tmp_path: Path, owner: str, group: dict[str, object], message: str
) -> None:
    raw = repo_config()
    raw["projects"][owner] = group
    path = tmp_path / "config.yaml"
    path.write_text(yaml.safe_dump(raw))
    with pytest.raises(ConfigError, match=message):
        load_settings(path, environ={})


@pytest.mark.parametrize(
    "projects",
    [
        {"p": {"instance_typez": ["c8a.xlarge"]}},
        {"p": {"datasets": {"b": {"write_onse": ["runs/"]}}}},
    ],
)
def test_unknown_guardrail_key_is_refused(tmp_path: Path, projects: dict[str, object]) -> None:
    with pytest.raises(ConfigError, match="Extra inputs are not permitted"):
        load_settings(_with_projects(tmp_path, projects), environ={})


def test_unknown_limit_key_is_refused(tmp_path: Path) -> None:
    raw = repo_config()
    raw["tasks"]["limits"]["max_gpus"] = 1
    path = tmp_path / "config.yaml"
    path.write_text(yaml.safe_dump(raw))
    with pytest.raises(ConfigError, match=r"tasks\.limits\.max_gpus"):
        load_settings(path, environ={})


def test_dataset_retention_is_typed(tmp_path: Path) -> None:
    path = _with_projects(
        tmp_path,
        {
            "math-prover": {
                "datasets": {
                    "b": {
                        "prefix": "data/",
                        "write_once": ["runs/", "models/"],
                        "expire_prefixes": {"tmp/": 30},
                        "expire_noncurrent_days": 90,
                        "versioning": True,
                    }
                },
                "max_run_cost_usd": 80,
            }
        },
    )
    retention = load_settings(path, environ={}).projects["math-prover"].datasets["b"]
    assert retention.write_once == ("runs/", "models/")
    assert retention.expire_prefixes == {"tmp/": 30}
    assert retention.expire_noncurrent_days == 90
    assert retention.versioning is True
    assert retention.prefix == "data/"


@pytest.mark.parametrize(
    "retention",
    [
        {"write_once": ["runs/"]},
        {"expire_prefixes": {"tmp/": 1}},
        {"expire_noncurrent_days": 30, "versioning": True},
    ],
)
def test_central_retention_must_name_the_dataset_prefix(
    tmp_path: Path, retention: dict[str, object]
) -> None:
    path = _with_projects(tmp_path, {"p": {"datasets": {"b": retention}}})
    with pytest.raises(ConfigError, match=r"prefix"):
        load_settings(path, environ={})
    path = _with_projects(tmp_path, {"p": {"datasets": {"b": {**retention, "prefix": "data/"}}}})
    assert load_settings(path, environ={}).projects["p"].datasets["b"].prefix == "data/"


def test_an_empty_central_entry_needs_no_prefix(settings: Settings) -> None:
    entry = settings.projects["braveheart"].datasets["jaws-braveheart-nnue"]
    assert entry.prefix is None


@pytest.mark.parametrize(
    "retention",
    [
        {"prefix": "/data/"},
        {"prefix": "data"},
        {"prefix": "data/", "write_once": ["/runs/"]},
        {"prefix": "data/", "write_once": ["runs"]},
        {"prefix": "data/", "expire_prefixes": {"/tmp/": 1}},
        {"prefix": "data/", "expire_prefixes": {"tmp": 1}},
    ],
)
def test_central_prefixes_have_the_component_format(
    tmp_path: Path, retention: dict[str, object]
) -> None:
    path = _with_projects(tmp_path, {"p": {"datasets": {"b": retention}}})
    with pytest.raises(ConfigError, match=r"prefix|sub-prefix"):
        load_settings(path, environ={})


def _databricks_raw() -> dict[str, Any]:
    """The suite's baseline: Databricks in the management account, with the
    databricks-poc sample (tests/conftest.py)."""
    return fixture_config()


def _load_raw(tmp_path: Path, raw: dict[str, Any]) -> Settings:
    path = tmp_path / "config.yaml"
    path.write_text(yaml.safe_dump(raw))
    return load_settings(path, environ={})


def _second_project(raw: dict[str, Any], name: str, cidr: str) -> None:
    entry = yaml.safe_load(yaml.safe_dump(project_entry(raw, "databricks-poc")))
    entry["databricks"]["vpc_cidr"] = cidr
    raw["projects"][TEST_OWNER]["projects"][name] = entry


def test_databricks_section_parses(settings: Settings) -> None:
    section = settings.databricks
    assert section is not None
    assert section.enabled is True
    assert section.has_placeholder_ids is False  # the real IDs are filled in
    assert section.secret_parameter == "/jaws/databricks/client-secret"
    assert section.metastore_name == "jaws-us-east-1"
    assert section.audit_bucket == "jaws-databricks-audit-logs"
    assert section.events_prefix == "events/"
    assert section.readiness_timeout_seconds == 1200
    assert set(section.compute_policies) == {"small-interactive", "jobs"}
    small = section.compute_policies["small-interactive"].definition
    assert small["num_workers"] == {"type": "range", "maxValue": 2}
    assert small["autotermination_minutes"] == {"type": "fixed", "value": 30, "hidden": False}
    assert small["node_type_id"] == {"type": "allowlist", "values": ["m7g.large", "m7g.xlarge"]}
    assert small["aws_attributes.availability"]["value"] == "SPOT_WITH_FALLBACK"
    assert section.compute_policies["jobs"].definition["cluster_type"] == {
        "type": "fixed",
        "value": "job",
    }
    poc = settings.projects["databricks-poc"].databricks
    assert poc is not None
    assert poc.compute_policies == ("small-interactive", "jobs")
    assert poc.cost_center == "cc-0000"
    assert poc.vpc_cidr == "10.40.0.0/16"
    assert poc.admins == ("owner@example.com",)


def test_users_in_config_yaml_are_refused_with_the_migration_message(tmp_path: Path) -> None:
    raw = _databricks_raw()
    project_entry(raw, "databricks-poc")["databricks"]["users"] = ["a@corp.test"]
    with pytest.raises(ConfigError, match=r"own jaws\.yaml.*databricks-workspace"):
        _load_raw(tmp_path, raw)


def test_real_ids_are_not_placeholders(tmp_path: Path) -> None:
    raw = _databricks_raw()
    raw["databricks"]["account_id"] = "11111111-2222-3333-4444-555555555555"
    raw["databricks"]["client_id"] = "66666666-7777-8888-9999-aaaaaaaaaaaa"
    section = _load_raw(tmp_path, raw).databricks
    assert section is not None
    assert section.has_placeholder_ids is False


def test_state_key_with_stack(settings: Settings) -> None:
    assert (
        settings.state_key("databricks-poc", "prod", "account")
        == "project=databricks-poc/env=prod/databricks-poc-prod-account.tfstate"
    )


def test_state_key_without_stack_unchanged(settings: Settings) -> None:
    assert (
        settings.state_key("databricks-poc", "prod")
        == "project=databricks-poc/env=prod/databricks-poc-prod.tfstate"
    )


def test_policy_name_must_be_kebab(tmp_path: Path) -> None:
    raw = _databricks_raw()
    policies = raw["databricks"]["compute_policies"]
    policies["Small_Interactive"] = policies.pop("small-interactive")
    project_entry(raw, "databricks-poc")["databricks"]["compute_policies"] = [
        "Small_Interactive",
        "jobs",
    ]
    with pytest.raises(ConfigError, match="Small_Interactive"):
        _load_raw(tmp_path, raw)


def test_policy_must_set_autotermination(tmp_path: Path) -> None:
    raw = _databricks_raw()
    del raw["databricks"]["compute_policies"]["jobs"]["definition"]["autotermination_minutes"]
    with pytest.raises(ConfigError, match=r"jobs.*autotermination_minutes"):
        _load_raw(tmp_path, raw)


def test_project_policy_must_exist_centrally(tmp_path: Path) -> None:
    raw = _databricks_raw()
    project_entry(raw, "databricks-poc")["databricks"]["compute_policies"] = ["ghost-policy"]
    with pytest.raises(ConfigError, match="ghost-policy"):
        _load_raw(tmp_path, raw)


def test_governance_project_is_no_longer_a_setting(tmp_path: Path) -> None:
    # Databricks manages the system schemas itself, so no workspace enables them.
    raw = _databricks_raw()
    raw["databricks"]["governance_project"] = "databricks-poc"
    with pytest.raises(ConfigError, match="governance_project"):
        _load_raw(tmp_path, raw)


def test_overlapping_vpc_cidrs_rejected(tmp_path: Path) -> None:
    raw = _databricks_raw()
    _second_project(raw, "team-a", "10.40.128.0/17")
    with pytest.raises(ConfigError, match=r"databricks-poc.*team-a|team-a.*databricks-poc"):
        _load_raw(tmp_path, raw)


def test_disjoint_vpc_cidrs_accepted(tmp_path: Path) -> None:
    raw = _databricks_raw()
    _second_project(raw, "team-a", "10.41.0.0/16")
    assert _load_raw(tmp_path, raw).projects["team-a"].databricks is not None


def test_vpc_cidr_overlapping_bot_vpc_rejected(tmp_path: Path) -> None:
    raw = _databricks_raw()
    project_entry(raw, "databricks-poc")["databricks"]["vpc_cidr"] = "10.0.0.0/20"
    with pytest.raises(ConfigError, match=r"10\.0\.0\.0/16"):
        _load_raw(tmp_path, raw)


@pytest.mark.parametrize("cidr", ["10.40.0.0/15", "10.40.0.0/21", "10.40.0.1/16", "nonsense"])
def test_vpc_cidr_must_be_a_16_to_20_network(tmp_path: Path, cidr: str) -> None:
    raw = _databricks_raw()
    project_entry(raw, "databricks-poc")["databricks"]["vpc_cidr"] = cidr
    with pytest.raises(ConfigError, match="vpc_cidr"):
        _load_raw(tmp_path, raw)


def test_databricks_project_name_limited_to_21_characters(tmp_path: Path) -> None:
    raw = _databricks_raw()
    long_name = "a" * 22
    _second_project(raw, long_name, "10.41.0.0/16")
    with pytest.raises(ConfigError, match=rf"{long_name}.*21"):
        _load_raw(tmp_path, raw)


def test_project_databricks_requires_section(tmp_path: Path) -> None:
    raw = _databricks_raw()
    del raw["databricks"]
    with pytest.raises(ConfigError, match=r"databricks-poc.*databricks"):
        _load_raw(tmp_path, raw)


def test_member_emails_must_look_like_emails(tmp_path: Path) -> None:
    raw = _databricks_raw()
    project_entry(raw, "databricks-poc")["databricks"]["admins"] = ["not-an-email"]
    with pytest.raises(ConfigError, match="not-an-email"):
        _load_raw(tmp_path, raw)


# -- placeholders once Databricks is enabled -------------------------------------------

REAL_ACCOUNT = "11111111-1111-1111-1111-111111111111"
REAL_CLIENT = "22222222-2222-2222-2222-222222222222"
REAL_ADMIN = "owner@platform.test"


def _enabled(**overrides: Any) -> dict[str, Any]:
    raw = _databricks_raw()
    raw["databricks"].update(
        enabled=True, account_id=REAL_ACCOUNT, client_id=REAL_CLIENT, metastore_admins=[REAL_ADMIN]
    )
    raw["databricks"].update(overrides)
    return raw


def test_an_enabled_section_with_real_values_loads(tmp_path: Path) -> None:
    section = _load_raw(tmp_path, _enabled()).databricks
    assert section is not None and section.enabled and not section.has_placeholder_ids


def test_the_placeholders_are_valid_while_disabled(tmp_path: Path) -> None:
    nil = "00000000-0000-0000-0000-000000000000"
    raw = _enabled(
        enabled=False, account_id=nil, client_id=nil, metastore_admins=["owner@example.com"]
    )
    section = _load_raw(tmp_path, raw).databricks
    assert section is not None and not section.enabled
    assert section.has_placeholder_ids
    assert any(e.endswith("@example.com") for e in section.metastore_admins)


@pytest.mark.parametrize(
    ("overrides", "field"),
    [
        ({"account_id": "00000000-0000-0000-0000-000000000000"}, "databricks.account_id"),
        ({"client_id": "00000000-0000-0000-0000-000000000000"}, "databricks.client_id"),
        ({"metastore_admins": [REAL_ADMIN, "Owner@Example.com"]}, "databricks.metastore_admins"),
    ],
    ids=["account_id", "client_id", "metastore_admins"],
)
def test_an_enabled_section_refuses_placeholders(
    tmp_path: Path, overrides: dict[str, Any], field: str
) -> None:
    with pytest.raises(ConfigError, match=field) as raised:
        _load_raw(tmp_path, _enabled(**overrides))
    assert "databricks.enabled" in str(raised.value)


# -- monitoring ---------------------------------------------------------------------


def test_the_monitoring_section_loads() -> None:
    monitoring = load_settings(CONFIG_DIR, environ={}).monitoring
    assert monitoring is not None
    assert monitoring.instance_type == "t9g.medium"
    assert monitoring.ami == "al2023-ami-2023.12.20261026.1-kernel-6.18-arm64"
    assert monitoring.domain == "grafana.example.com"
    assert monitoring.snapshots is True
    schedule = monitoring.schedule
    assert schedule is not None
    assert schedule.timezone == "America/Denver"
    assert schedule.days == ("mon", "tue", "wed", "thu", "fri", "sat", "sun")
    assert (schedule.on, schedule.off) == ("08:00", "24:00")
    cost = monitoring.cost
    assert cost is not None
    assert cost.bucket == "jaws-billing-222222222222"
    assert (cost.protect_raw, cost.aws, cost.databricks) == (False, True, True)
    assert cost.budgets.total == 100
    assert (cost.budgets.projects, cost.budgets.accounts) == ({}, {})
    assert cost.anomaly_floor_usd == 2
    guardrails = cost.guardrails
    assert guardrails is not None
    assert guardrails.emails == ("billing@example.com",)
    assert guardrails.daily_usd == 60
    # Everything else keeps its default: on, but sustained_vcpus, which is off.
    assert (guardrails.budgets, guardrails.anomaly_detection) == (True, True)
    assert (guardrails.task_sweep, guardrails.unaccounted_instances) == (True, True)
    assert guardrails.sustained_vcpus is None
    # The AWS Budget's amount: the AWS provider budget, over the total.
    assert cost.aws_budget_usd == 80
    slack = monitoring.slack
    assert slack is not None
    assert slack.channels == {
        "platform": "/jaws/monitoring/slack/platform",
        "costs": "/jaws/monitoring/slack/costs",
    }
    assert slack.routes == {"host": "platform", "pipeline": "platform", "cost": "costs"}
    assert monitoring.thresholds == {}
    assert cost.budgets.providers == {"aws": 80, "databricks": 20}
    assert monitoring.alerts == {"budget_forecast": False}


def _load_monitoring(tmp_path: Path, edit: Any) -> Settings:
    """The repository's config with `edit` applied to its raw monitoring section."""
    raw = repo_config()
    edit(raw["monitoring"])
    return _load_raw(tmp_path, raw)


def _set(path: str, value: Any) -> Any:
    """An edit that sets the dotted `path` under monitoring to `value`."""

    def edit(section: dict[str, Any]) -> None:
        *parents, key = path.split(".")
        for part in parents:
            section = section[part]
        section[key] = value

    return edit


def _drop(path: str) -> Any:
    def edit(section: dict[str, Any]) -> None:
        *parents, key = path.split(".")
        for part in parents:
            section = section[part]
        del section[key]

    return edit


def _both(*edits: Any) -> Any:
    def edit(section: dict[str, Any]) -> None:
        for one in edits:
            one(section)

    return edit


@pytest.mark.parametrize(
    ("edit", "key"),
    [
        # The schedule (spec 6.10): whole hours, on before off on one day, at
        # least 4 hours on, unique weekdays, an IANA time zone.
        (_set("schedule.on", "08:30"), r"monitoring\.schedule\.on"),
        (_set("schedule.off", "23:30"), r"monitoring\.schedule\.off"),
        (_set("schedule.on", "8:00"), r"monitoring\.schedule\.on"),
        (_set("schedule.on", "24:00"), r"monitoring\.schedule\.on"),
        (_set("schedule.off", "25:00"), r"monitoring\.schedule\.off"),
        (_both(_set("schedule.on", "20:00"), _set("schedule.off", "06:00")),
         r"monitoring\.schedule\.off 06:00 is not after monitoring\.schedule\.on 20:00"),
        (_both(_set("schedule.on", "08:00"), _set("schedule.off", "11:00")),
         r"monitoring\.schedule\.off.*at least 4 hours"),
        (_both(_set("schedule.on", "00:00"), _set("schedule.off", "24:00")),
         r"monitoring\.schedule\.on 00:00 and monitoring\.schedule\.off 24:00"),
        (_set("schedule.timezone", "Mars/Olympus_Mons"), r"monitoring\.schedule\.timezone"),
        (_set("schedule.timezone", "../../etc/passwd"), r"monitoring\.schedule\.timezone"),
        (_set("schedule.days", []), r"monitoring\.schedule\.days"),
        (_set("schedule.days", ["mon", "mon"]), r"monitoring\.schedule\.days.*mon"),
        (_set("schedule.days", ["monday"]), r"monitoring\.schedule\.days"),
        (_set("schedule.cron", "0 8 * * *"), r"monitoring\.schedule\.cron"),
        # Slack: every route names a channel, host is routed, channels live in SSM
        # under /jaws/monitoring/.
        (_set("slack.routes.cost", "billing"), r"monitoring\.slack\.routes\.cost"),
        (_drop("slack.routes.host"), r"monitoring\.slack\.routes\.host"),
        (_set("slack.routes.deploys", "platform"), r"monitoring\.slack\.routes\.deploys"),
        (_set("slack.channels.platform", "/jaws/databricks/client-secret"),
         r"monitoring\.slack\.channels\.platform"),
        (_set("slack.channels.platform", "jaws/monitoring/slack/platform"),
         r"monitoring\.slack\.channels\.platform"),
        (_set("slack.channels", {"Platform": "/jaws/monitoring/slack/platform"}),
         r"monitoring\.slack\.channels\.Platform"),
        (_set("slack.channels", {}), r"monitoring\.slack\.channels"),
        # Cost: positive budgets, a floor of at least 0, a bucket name, a provider.
        (_set("cost.budgets.total", 0), r"monitoring\.cost\.budgets\.total"),
        (_set("cost.budgets.total", -5), r"monitoring\.cost\.budgets\.total"),
        (_set("cost.budgets.projects", {"braveheart-trainer": 0}),
         r"monitoring\.cost\.budgets\.projects\.braveheart-trainer"),
        (_set("cost.budgets.accounts", {"production": -1}),
         r"monitoring\.cost\.budgets\.accounts\.production"),
        (_set("cost.budgets.providers", {"aws": 0}),
         r"monitoring\.cost\.budgets\.providers\.aws"),
        (_set("cost.budgets.providers", {"gcp": 10}),
         r"monitoring\.cost\.budgets\.providers\.gcp"),
        (_both(_set("cost.databricks", False), _set("cost.budgets.providers", {"databricks": 50})),
         r"monitoring\.cost\.budgets\.providers\.databricks.*monitoring\.cost\.databricks"),
        (_set("cost.anomaly_floor_usd", -1), r"monitoring\.cost\.anomaly_floor_usd"),
        # The guardrails: someone to email, an AWS budget to set the AWS Budget to.
        (_drop("cost.guardrails.emails"), r"monitoring\.cost\.guardrails\.emails"),
        (_set("cost.guardrails.emails", []), r"monitoring\.cost\.guardrails\.emails"),
        (_set("cost.guardrails.emails", ["not-an-address"]),
         r"monitoring\.cost\.guardrails\.emails"),
        (_set("cost.guardrails.daily_usd", 0), r"monitoring\.cost\.guardrails\.daily_usd"),
        (_set("cost.guardrails.budgets", "yes"), r"monitoring\.cost\.guardrails\.budgets"),
        (_set("cost.guardrails.sustained_vcpus", {"vcpus": 0}),
         r"monitoring\.cost\.guardrails\.sustained_vcpus\.vcpus"),
        (_set("cost.guardrails.sustained_vcpus", {"hours": 8}),
         r"monitoring\.cost\.guardrails\.sustained_vcpus\.vcpus"),
        (_set("cost.guardrails.budget_actions", True),
         r"monitoring\.cost\.guardrails\.budget_actions"),
        (_set("cost.budgets", {"providers": {"databricks": 20}}),
         r"guardrails\.budgets needs an AWS budget"),
        (_set("cost.bucket", "Jaws_Billing"), r"monitoring\.cost\.bucket"),
        (_set("cost.bucket", "jb"), r"monitoring\.cost\.bucket"),
        (_both(_set("cost.aws", False), _set("cost.databricks", False)),
         r"monitoring\.cost\.aws.*monitoring\.cost\.databricks"),
        # The node: a pinned arm64 AL2023 image name, a Graviton type, a name in
        # the zone.
        (_set("ami", "ami-0123456789abcdef0"), r"monitoring\.ami"),
        (_set("ami", "al2023-ami-2023.12.20261026.1-kernel-6.18-x86_64"), r"monitoring\.ami"),
        (_set("ami", "amzn2-ami-hvm-2.0.20261026-arm64"), r"monitoring\.ami"),
        (_set("instance_type", "t3.medium"), r"monitoring\.instance_type"),
        (_set("domain", "grafana.example.org"), r"monitoring\.domain"),
        # Overrides of the module's thresholds, by name and shape.
        (_set("thresholds", {"cpu_percnt": {"warning": 50, "critical": 80}}),
         r"monitoring\.thresholds\.cpu_percnt"),
        (_set("thresholds", {"cpu_percent": {"warning": 50}}),
         r"monitoring\.thresholds\.cpu_percent"),
        (_set("thresholds", {"prometheus_size_percent": {"warning": 80, "critical": 95}}),
         r"monitoring\.thresholds\.prometheus_size_percent"),
        (_set("thresholds", {"budget_spent_percent": {"warning": 100, "critical": 100}}),
         r"monitoring\.thresholds\.budget_spent_percent.*below"),
        (_set("thresholds", {"budget_spent_percent": {"warning": 120, "critical": 100}}),
         r"monitoring\.thresholds\.budget_spent_percent.*below"),
        (_set("thresholds", {"budget_spent_percent": {"warning": 0, "critical": 100}}),
         r"monitoring\.thresholds\.budget_spent_percent.*above 0"),
        (_set("thresholds", {"budget_forecast_percent": {"warning": -10}}),
         r"monitoring\.thresholds\.budget_forecast_percent.*above 0"),
        (_set("thresholds", {"budget_forecast_percent": {"warning": 90, "critical": 100}}),
         r"monitoring\.thresholds\.budget_forecast_percent"),
        # Alerts turned off by name: each is one of the module's rules.
        (_set("alerts", {"budget_forcast": False}), r"monitoring\.alerts\.budget_forcast"),
        (_set("alerts", {"budget_forecast": "no"}), r"monitoring\.alerts\.budget_forecast"),
        # Anything else is a typo.
        (_set("instance_typo", "t9g.small"), r"monitoring\.instance_typo"),
        (_set("cost.protect", True), r"monitoring\.cost\.protect"),
    ],
    ids=[
        "half-hour-on", "half-hour-off", "unpadded-on", "on-at-24", "off-past-24", "overnight",
        "under-4-hours", "whole-day", "unknown-zone", "zone-path", "no-days", "duplicate-day",
        "unknown-day", "raw-cron", "route-to-missing-channel", "no-host-route",
        "unknown-area", "channel-outside-prefix", "channel-relative", "channel-name",
        "no-channels", "zero-budget", "negative-budget", "zero-project-budget",
        "negative-account-budget", "zero-provider-budget", "unknown-provider-budget",
        "budget-for-provider-off", "negative-floor", "guardrails-no-emails",
        "guardrails-empty-emails", "guardrails-bad-email", "guardrails-zero-daily",
        "guardrails-budgets-not-bool", "guardrails-zero-vcpus", "guardrails-vcpus-missing",
        "guardrails-unknown-key", "guardrails-no-aws-budget", "bucket-name", "bucket-too-short",
        "no-provider", "ami-id", "ami-x86", "ami-not-al2023", "not-graviton",
        "domain-outside-zone", "unknown-threshold", "threshold-missing-critical",
        "threshold-warning-only", "budget-spent-warning-at-critical",
        "budget-spent-warning-above-critical", "budget-spent-at-zero",
        "budget-forecast-below-zero", "budget-forecast-with-critical", "unknown-alert",
        "alert-not-a-boolean", "unknown-key", "unknown-cost-key",
    ],
)  # fmt: skip
def test_bad_monitoring_config_names_its_key(tmp_path: Path, edit: Any, key: str) -> None:
    with pytest.raises(ConfigError, match=key):
        _load_monitoring(tmp_path, edit)


@pytest.mark.parametrize(
    "edit",
    [
        _drop("schedule"),
        _drop("slack"),
        _drop("cost"),
        _drop("domain"),
        _drop("slack.routes.cost"),
        _set("schedule.days", ["mon", "tue", "wed", "thu", "fri"]),
        _both(_set("schedule.on", "00:00"), _set("schedule.off", "04:00")),
        _set("schedule.timezone", "UTC"),
        _set("cost.budgets.projects", {"braveheart-trainer": 40}),
        _set("cost.budgets.accounts", {"222222222222": 90}),
        _set("cost.anomaly_floor_usd", 0),
        _set("thresholds", {"cpu_percent": {"warning": 50, "critical": 80},
                            "untagged_daily_usd": {"warning": 1}}),
        _set("instance_type", "m8gd.large"),
        _set("cost.budgets.providers", {"aws": 250, "databricks": 50}),
        _both(_drop("cost.budgets.total"), _set("cost.budgets.providers", {"aws": 250})),
        _both(_set("cost.databricks", False), _set("cost.budgets.providers", {"aws": 250})),
        _set("thresholds", {"budget_spent_percent": {"warning": 90, "critical": 120},
                            "budget_forecast_percent": {"warning": 110}}),
        _set("alerts", {"budget_forecast": False, "untagged_new": True, "cpu": False}),
        _set("alerts", {}),
        _set("alerts", {"cpu_credits": True}),
        _drop("cost.guardrails"),
        _set("cost.guardrails.sustained_vcpus", {"vcpus": 64}),
        _set("cost.guardrails.sustained_vcpus", {"vcpus": 64, "hours": 12}),
        _both(_set("cost.budgets", {"providers": {"databricks": 20}}),
              _set("cost.guardrails.budgets", False)),
        _both(_set("cost.budgets", {"total": 300}), _drop("cost.guardrails.daily_usd")),
        _set("cost.guardrails", {"emails": ["a@example.com"], "budgets": False,
                                 "anomaly_detection": False, "task_sweep": False,
                                 "unaccounted_instances": False}),
    ],
    ids=[
        "always-on", "no-slack", "host-only", "private", "cost-on-host", "weekdays",
        "midnight-start", "utc", "project-budget", "account-budget", "zero-floor",
        "thresholds", "other-graviton", "provider-budgets", "providers-without-total",
        "provider-budget-of-a-provider-on", "budget-levels", "alerts-off", "no-alerts",
        "credit-alert-on", "no-guardrails", "sustained-vcpus", "sustained-vcpus-hours",
        "no-aws-budget-without-budgets", "total-as-aws-budget", "guardrails-all-off",
    ],
)  # fmt: skip
def test_good_monitoring_config_loads(tmp_path: Path, edit: Any) -> None:
    assert _load_monitoring(tmp_path, edit).monitoring is not None


def test_monitoring_is_optional(tmp_path: Path) -> None:
    raw = repo_config()
    del raw["monitoring"]
    assert _load_raw(tmp_path, raw).monitoring is None


@pytest.mark.parametrize(
    "fixture",
    [
        FIXTURES / "sites" / "guitar-knowledge-base.yaml",
        FIXTURES / "bots" / "braveheart.yaml",
        FIXTURES / "bots" / "math-prover.yaml",
        FIXTURES / "bots" / "databricks-poc.yaml",
    ],
    ids=["site", "bot", "research", "databricks"],
)
def test_project_files_cannot_set_monitoring(tmp_path: Path, fixture: Path) -> None:
    """The platform's settings are config/'s alone: neither a project's own file
    nor its entry in config/projects.yaml can name a monitoring key."""
    raw = yaml.safe_load(fixture.read_text())
    raw["monitoring"] = {"schedule": None, "cost": {"budgets": {"total": 1000}}}
    path = tmp_path / "jaws.yaml"
    path.write_text(yaml.safe_dump(raw))
    with pytest.raises(ConfigError, match=r"monitoring: Extra inputs are not permitted"):
        load_site_config(path)
    config = repo_config()
    project_entry(config, "braveheart-trainer")["monitoring"] = {"budgets": {"total": 1000}}
    with pytest.raises(ConfigError, match=r"braveheart-trainer\.monitoring"):
        _load_raw(tmp_path, config)


def _write_raw(tmp_path: Path, raw: dict[str, Any], single_file: bool) -> Path:
    """`raw` as a config directory, one file per section, or as one file."""
    if single_file:
        path = tmp_path / "config.yaml"
        path.write_text(yaml.safe_dump(raw))
        return path
    directory = tmp_path / "config"
    directory.mkdir()
    for section, value in raw.items():
        (directory / f"{section}.yaml").write_text(yaml.safe_dump({section: value}))
    return directory


@pytest.mark.parametrize("single_file", [False, True])
@pytest.mark.parametrize(
    ("extra", "key"),
    [
        ({"library": {"families": {"a/b/aws": "0.1.0"}}}, "library"),
        ({"terraform": {"version": "1.14.7"}}, "terraform.version"),
        ({"plan": {"comment_max_bytes": 60000}}, "plan"),
    ],
)
def test_release_owned_keys_are_refused(
    tmp_path: Path, extra: dict[str, Any], key: str, single_file: bool
) -> None:
    raw = {**fixture_config(), **extra}
    home = r"src/jaws/product\.py" if key == "plan" else r"src/jaws/product\.yaml"
    with pytest.raises(ConfigError, match=rf"{re.escape(key)}.*{home}") as caught:
        load_settings(_write_raw(tmp_path, raw, single_file), environ={})
    if not single_file:
        section = key.split(".")[0]
        assert f"{section}.yaml" in str(caught.value)


@pytest.mark.parametrize("single_file", [False, True])
def test_every_release_owned_key_is_named_in_one_error(tmp_path: Path, single_file: bool) -> None:
    raw = {
        **fixture_config(),
        "library": {"families": {"a/b/aws": "0.1.0"}},
        "terraform": {"version": "1.14.7"},
        "plan": {"comment_max_bytes": 60000},
    }
    with pytest.raises(ConfigError) as caught:
        load_settings(_write_raw(tmp_path, raw, single_file), environ={})
    message = str(caught.value)
    for named in ("library", "terraform.version", "plan", "product.yaml", "product.py"):
        assert named in message
    if not single_file:
        assert "library.yaml" in message
        assert "terraform.yaml" in message
        assert "plan.yaml" in message


def test_product_defaults_fill_what_the_platform_leaves_out(tmp_path: Path) -> None:
    raw = fixture_config()
    for section in ("tool", "terraform", "sync"):
        raw.pop(section, None)
    raw["bot"].pop("health_log_pattern", None)
    raw["bot"].pop("health_seconds", None)
    settings = load_settings(_write_raw(tmp_path, raw, single_file=True), environ={})
    assert (settings.tool.log_level, settings.tool.log_format) == ("info", "console")
    assert settings.terraform.lock_timeout == "120s"
    assert settings.terraform.plan_timeout_seconds == 900
    assert settings.sync.cache_control == "public, max-age=3600"
    assert settings.sync.preview_cache_control == "public, max-age=300"
    assert settings.sync.html_cache_control == "public, max-age=0, must-revalidate"
    assert settings.sync.immutable_cache_control == "public, max-age=31536000, immutable"
    assert (settings.bot.health_log_pattern, settings.bot.health_seconds) == (
        "awaiting challenges",
        90,
    )


def test_a_partial_section_keeps_the_other_defaults(tmp_path: Path) -> None:
    raw = {
        **fixture_config(),
        "terraform": {"lock_timeout": "300s"},
        "sync": {"cache_control": "public, max-age=60"},
    }
    settings = load_settings(_write_raw(tmp_path, raw, single_file=True), environ={})
    assert (settings.terraform.lock_timeout, settings.terraform.plan_timeout) == ("300s", "15m")
    assert settings.sync.cache_control == "public, max-age=60"
    assert settings.sync.html_cache_control == "public, max-age=0, must-revalidate"


def test_an_override_out_of_range_is_still_refused(tmp_path: Path) -> None:
    raw = fixture_config()
    raw["bot"]["health_seconds"] = 5
    with pytest.raises(ConfigError, match=r"bot\.health_seconds"):
        load_settings(_write_raw(tmp_path, raw, single_file=True), environ={})


def test_the_log_level_variable_works_without_a_tool_section(tmp_path: Path) -> None:
    raw = fixture_config()
    raw.pop("tool", None)
    settings = load_settings(
        _write_raw(tmp_path, raw, single_file=True), environ={"JAWS_LOG_LEVEL": "debug"}
    )
    assert settings.tool.log_level == "debug"


#: A second platform repository: neutral values no other file holds.
SECOND = {"repository": "Example-Hub/platform", "owner_id": "10000099", "repository_id": "20000099"}


def test_the_platform_lists_its_own_repository_and_no_hub(settings: Settings) -> None:
    assert [r.repository for r in settings.platform.repositories] == ["Jaws-Platform/jaws"]
    assert settings.platform.hub is None
    assert settings.dns.txt_records  # moved from foundation/dns.tf


def test_a_second_repository_and_a_hub_are_read(tmp_path: Path) -> None:
    raw = fixture_config()
    raw["platform"]["repositories"].append(SECOND)
    raw["platform"]["hub"] = {"repository": "Example-Hub/platform", "image": "jaws-platform"}
    platform = _load_raw(tmp_path, raw).platform
    assert platform.repositories[1] == PlatformRepository.model_validate(SECOND)
    assert platform.hub == PlatformHub(repository="Example-Hub/platform", image="jaws-platform")


@pytest.mark.parametrize(
    ("platform", "message"),
    [
        ({"repositories": []}, r"platform\.repositories"),
        ({"repositories": [SECOND, SECOND]}, r"Example-Hub/platform is listed twice"),
        ({"repositories": [{**SECOND, "owner_id": 10000099}]}, r"owner_id"),
        ({"repositories": [{**SECOND, "repository": "platform"}]}, r"repository"),
        (
            {
                "repositories": [SECOND],
                "hub": {"repository": "Other-Org/platform", "image": "jaws-platform"},
            },
            r"platform\.hub\.repository Other-Org/platform is not one of platform\.repositories",
        ),
    ],
)
def test_a_malformed_platform_section_is_refused(
    tmp_path: Path, platform: dict[str, Any], message: str
) -> None:
    raw = {**fixture_config(), "platform": platform}
    with pytest.raises(ConfigError, match=message):
        _load_raw(tmp_path, raw)


def test_the_hub_image_has_its_own_repository_under_the_name_root(tmp_path: Path) -> None:
    raw = fixture_config()
    ecr_repository = raw["ecr"]["repository"]
    raw["platform"] = {
        "repositories": [SECOND],
        "hub": {"repository": SECOND["repository"], "image": "platform"},
    }
    with pytest.raises(ConfigError, match=r"platform\.hub\.image"):
        _load_raw(tmp_path, raw)
    raw["platform"]["hub"]["image"] = ecr_repository
    with pytest.raises(ConfigError, match=r"platform\.hub\.image"):
        _load_raw(tmp_path, raw)


def test_the_hub_image_is_not_a_project_s_repository(tmp_path: Path) -> None:
    raw = fixture_config()
    root = raw["context"]["name_root"]
    key = next(iter(next(iter(raw["projects"].values()))["projects"]))
    raw["platform"] = {
        "repositories": [SECOND],
        "hub": {"repository": SECOND["repository"], "image": f"{root}-{key}"},
    }
    with pytest.raises(ConfigError, match=r"platform\.hub\.image .* project"):
        _load_raw(tmp_path, raw)


@pytest.mark.parametrize("kind", ["under the zone", "uppercase", "empty", "quote"])
def test_the_zone_s_own_txt_records_are_checked(tmp_path: Path, kind: str) -> None:
    raw = fixture_config()
    zone = raw["dns"]["zone"]
    records = {
        "under the zone": {f"a.{zone}": ["x"]},
        "uppercase": {"Name": ["x"]},
        "empty": {"name": []},
        "quote": {"name": ['a"b']},
    }[kind]
    raw["dns"]["txt_records"] = records
    with pytest.raises(ConfigError, match=r"dns\.txt_records"):
        _load_raw(tmp_path, raw)


def test_the_zone_apex_takes_a_txt_record(tmp_path: Path) -> None:
    raw = fixture_config()
    raw.pop("email")  # without email, an SPF value at the apex is the zone owner's
    raw["dns"]["txt_records"] = {"@": ["v=spf1 -all"]}
    assert _load_raw(tmp_path, raw).dns.txt_records == {"@": ("v=spf1 -all",)}


def test_the_brand_is_jaws_s_unless_the_platform_sets_one(tmp_path: Path) -> None:
    raw = fixture_config()
    raw.pop("brand", None)
    brand = _load_raw(tmp_path, raw).brand
    assert (brand.name, brand.mark, brand.check_prefix) == ("Jaws", "🦈", "jaws")


def test_a_brand_that_names_itself_does_not_inherit_the_shark(tmp_path: Path) -> None:
    brand = _load_raw(tmp_path, {**fixture_config(), "brand": {"name": "Acme Platform"}}).brand
    assert (brand.name, brand.mark, brand.check_prefix) == ("Acme Platform", None, "jaws")


@pytest.mark.parametrize(
    ("brand", "key"),
    [
        ({"name": ""}, "brand.name"),
        ({"name": " Acme"}, "brand.name"),
        ({"name": "A" * 41}, "brand.name"),
        ({"mark": "http://example.com/mark.png"}, "brand.mark"),
        ({"mark": "two words"}, "brand.mark"),
        ({"mark": "123456789"}, "brand.mark"),
        ({"check_prefix": "acme/ci"}, "brand.check_prefix"),
        ({"check_prefix": "-acme"}, "brand.check_prefix"),
        ({"check_prefix": "a" * 31}, "brand.check_prefix"),
        ({"colour": "teal"}, "brand.colour"),
    ],
)
def test_a_bad_brand_names_its_key(tmp_path: Path, brand: dict[str, str], key: str) -> None:
    with pytest.raises(ConfigError, match=re.escape(key)):
        _load_raw(tmp_path, {**fixture_config(), "brand": brand})


def test_a_platform_stamps_no_tags_of_its_own_by_default(settings: Settings) -> None:
    assert settings.context.tags == {}


def test_a_platform_s_own_tags_load(tmp_path: Path) -> None:
    raw = fixture_config()
    raw["context"]["tags"] = {"Department": "platform", "cost-pool": "shared/2026"}
    assert _load_raw(tmp_path, raw).context.tags == raw["context"]["tags"]


@pytest.mark.parametrize(
    "key", [*RESERVED_TAG_KEYS, "aws:createdBy", "AWS:Team", "", "a" * 129, "Team!"]
)
def test_a_platform_tag_cannot_shadow_a_tag_jaws_sets(tmp_path: Path, key: str) -> None:
    raw = fixture_config()
    raw["context"]["tags"] = {key: "x"}
    with pytest.raises(ConfigError, match=r"context\.tags"):
        _load_raw(tmp_path, raw)


@pytest.mark.parametrize("key", ["environment", "PROJECT", "Team"])
def test_a_platform_tag_key_is_compared_without_case(tmp_path: Path, key: str) -> None:
    """IAM treats tag keys without case: a resource may not carry both spellings."""
    raw = fixture_config()
    raw["context"]["tags"] = {"Team": "a", "team": "b"} if key == "Team" else {key: "x"}
    with pytest.raises(ConfigError, match=re.escape(key)):
        _load_raw(tmp_path, raw)


@pytest.mark.parametrize("value", ["", "   ", "a" * 257, "café", "a;b"])
def test_a_platform_tag_value_is_one_every_service_accepts(tmp_path: Path, value: str) -> None:
    raw = fixture_config()
    raw["context"]["tags"] = {"Department": value}
    with pytest.raises(ConfigError, match=r"context\.tags"):
        _load_raw(tmp_path, raw)


def test_the_reserved_tags_cover_what_files_jaws_and_databricks_set() -> None:
    known = {*REQUIRED_TAGS, *TOOL_TAGS, *DATABRICKS_RESERVED_TAGS, "CostCenter", "Workspace"}
    assert known <= set(RESERVED_TAG_KEYS)


ACME_MONITORING = {
    "ami": "al2023-ami-2023.12.20261026.1-kernel-6.18-arm64",
    "slack": {
        "channels": {"platform": "/acme/monitoring/slack/platform"},
        "routes": {"host": "platform"},
    },
}


def test_the_monitoring_secrets_live_under_the_name_root() -> None:
    assert monitoring_secrets_prefix("jaws") == "/jaws/monitoring/"
    assert monitoring_secrets_prefix("acme") == "/acme/monitoring/"


def test_slack_channels_live_under_the_name_root_s_secrets(tmp_path: Path) -> None:
    raw = fixture_config()
    raw["context"]["name_root"] = "acme"
    raw["monitoring"] = copy.deepcopy(ACME_MONITORING)
    raw["monitoring"]["slack"]["channels"]["platform"] = "/jaws/monitoring/slack/platform"
    with pytest.raises(
        ConfigError,
        match=r"monitoring\.slack\.channels\.platform '/jaws/monitoring/slack/platform' must "
        r"be an SSM parameter under /acme/monitoring/, such as /acme/monitoring/slack/platform",
    ):
        _load_raw(tmp_path, raw)
    raw["monitoring"] = copy.deepcopy(ACME_MONITORING)
    assert _load_raw(tmp_path, raw).monitoring is not None


def test_the_databricks_defaults_are_today_s_names_for_the_jaws_root() -> None:
    assert databricks_defaults("jaws") == {
        "secret_parameter": "/jaws/databricks/client-secret",
        "metastore_name": "jaws-us-east-1",
        "audit_bucket": "jaws-databricks-audit-logs",
    }


@pytest.mark.parametrize("name_root", ["jaws", "acme"])
def test_the_databricks_names_a_platform_leaves_out_follow_its_name_root(
    tmp_path: Path, name_root: str
) -> None:
    raw = fixture_config()
    raw["context"]["name_root"] = name_root
    raw.pop("monitoring", None)  # its Slack channels live under /jaws/monitoring/
    for key in ("secret_parameter", "metastore_name", "audit_bucket"):
        raw["databricks"].pop(key, None)
    section = _load_raw(tmp_path, raw).databricks
    assert section is not None
    assert (section.secret_parameter, section.metastore_name, section.audit_bucket) == (
        f"/{name_root}/databricks/client-secret",
        f"{name_root}-us-east-1",
        f"{name_root}-databricks-audit-logs",
    )


def test_a_databricks_name_the_platform_sets_wins(tmp_path: Path) -> None:
    raw = fixture_config()
    raw["context"]["name_root"] = "acme"
    raw.pop("monitoring", None)
    raw["databricks"].pop("secret_parameter", None)
    raw["databricks"]["audit_bucket"] = "acme-audit"
    section = _load_raw(tmp_path, raw).databricks
    assert section is not None
    assert section.audit_bucket == "acme-audit"
    assert section.secret_parameter == "/acme/databricks/client-secret"


def _write_with_repeat(tmp_path: Path, text: str) -> Path:
    path = tmp_path / "config.yaml"
    path.write_text(text)
    return path


def test_a_repeated_key_is_refused(tmp_path: Path) -> None:
    path = _write_with_repeat(tmp_path, "tool:\n  log_level: info\nbot:\n  agent: a\n  agent: b\n")
    with pytest.raises(ConfigError, match=r"(?s)repeated key 'agent'.*line 5") as e:
        load_settings(path, environ={})
    assert "config.yaml" in str(e.value)


def test_a_repeated_key_in_another_section_is_refused(tmp_path: Path) -> None:
    path = _write_with_repeat(tmp_path, "dns:\n  zone: a.example.com\n  zone: b.example.com\n")
    with pytest.raises(ConfigError, match=r"repeated key 'zone'") as e:
        load_settings(path, environ={})
    assert "line 3" in str(e.value)
    assert "config.yaml" in str(e.value)
