"""The components schema: container-image and lichess-bot projects."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
import yaml

from jaws.errors import ConfigError
from jaws.project import Project
from jaws.settings import ProjectGuardrails, Settings
from jaws.site import load_site_config
from tests.conftest import FIXTURES, onboard

BOT_FILE = FIXTURES / "bots" / "braveheart.yaml"


def _raw() -> dict[str, Any]:
    raw: dict[str, Any] = yaml.safe_load(BOT_FILE.read_text())
    return raw


def _bot(raw: dict[str, Any]) -> dict[str, Any]:
    component: dict[str, Any] = next(c for c in raw["components"] if c["kind"] == "lichess-bot")
    return component


def _image(raw: dict[str, Any]) -> dict[str, Any]:
    component: dict[str, Any] = next(c for c in raw["components"] if c["kind"] == "container-image")
    return component


def _load(tmp_path: Path, raw: dict[str, Any], settings: Settings) -> Project:
    path = tmp_path / "jaws.yaml"
    path.write_text(yaml.safe_dump(raw))
    return Project.from_config(load_site_config(path), settings)


def test_bot_fixture_loads(bot: Project) -> None:
    assert bot.kind == "bot"
    assert bot.project == "braveheart"
    assert bot.image_repository == "jaws-braveheart"
    assert bot.bot_name == "jaws-braveheart-bot"
    assert bot.records_bucket == "jaws-braveheart-records"
    assert bot.vpc_name == "jaws-braveheart"
    assert bot.log_group == "/jaws/braveheart/bot"
    assert bot.parameter_prefix == "/jaws/braveheart/bot"
    assert bot.parameter("desired-version") == "/jaws/braveheart/bot/desired-version"
    assert bot.state_key == "project=braveheart/env=prod/braveheart-prod.tfstate"
    assert bot.role_name("release") == "jaws-braveheart-ci-release"
    assert bot.role_name("apply") == "jaws-braveheart-ci-apply"
    assert bot.profile_url == "https://lichess.org/@/rusty-chess-bot"
    assert bot.bot.engine.hash_mb == 128
    assert bot.bot.engine.move_overhead_ms == 500
    assert bot.bot.secrets == {"LICHESS_TOKEN": "/jaws/braveheart/lichess-token"}
    assert bot.image.artifact.binary == "braveheart"
    assert bot.image.architecture == "x86_64"
    assert bot.zone_id is None


def test_site_accessors_refuse_on_a_bot(bot: Project) -> None:
    with pytest.raises(ConfigError, match="not a site"):
        _ = bot.site_bucket


def test_bot_accessors_refuse_on_a_site(settings: Settings) -> None:
    site = Project.from_config(
        load_site_config(FIXTURES / "sites" / "guitar-knowledge-base.yaml"), settings
    )
    assert site.kind == "site"
    with pytest.raises(ConfigError, match="not a bot"):
        _ = site.bot


def test_unknown_field_fails(tmp_path: Path, settings: Settings) -> None:
    raw = _raw()
    _bot(raw)["extra"] = 1
    with pytest.raises(ConfigError, match="extra"):
        _load(tmp_path, raw, settings)


def test_secret_outside_project_path_fails(tmp_path: Path, settings: Settings) -> None:
    raw = _raw()
    _bot(raw)["secrets"] = {"LICHESS_TOKEN": "/other/token"}
    with pytest.raises(ConfigError, match="must start with /jaws/braveheart/"):
        _load(tmp_path, raw, settings)


def test_secret_under_bot_prefix_fails(tmp_path: Path, settings: Settings) -> None:
    raw = _raw()
    _bot(raw)["secrets"] = {"LICHESS_TOKEN": "/jaws/braveheart/bot/token"}
    with pytest.raises(ConfigError, match="bot/"):
        _load(tmp_path, raw, settings)


def test_missing_lichess_token_fails(tmp_path: Path, settings: Settings) -> None:
    raw = _raw()
    _bot(raw)["secrets"] = {"OTHER": "/jaws/braveheart/other"}
    with pytest.raises(ConfigError, match="LICHESS_TOKEN"):
        _load(tmp_path, raw, settings)


def test_two_bots_fail(tmp_path: Path, settings: Settings) -> None:
    raw = _raw()
    raw["components"].append(dict(_bot(raw)))
    with pytest.raises(ConfigError, match="exactly one lichess-bot"):
        _load(tmp_path, raw, settings)


def test_bot_without_image_fails(tmp_path: Path, settings: Settings) -> None:
    raw = _raw()
    raw["components"] = [_bot(raw)]
    with pytest.raises(ConfigError, match="exactly one container-image"):
        _load(tmp_path, raw, settings)


def test_components_with_domain_fail(tmp_path: Path, settings: Settings) -> None:
    raw = _raw()
    raw["domain"] = "chess.example.com"
    with pytest.raises(ConfigError, match="either"):
        _load(tmp_path, raw, settings)


def test_site_without_site_section_fails(tmp_path: Path, settings: Settings) -> None:
    raw: dict[str, Any] = yaml.safe_load(
        (FIXTURES / "sites" / "guitar-knowledge-base.yaml").read_text()
    )
    del raw["site"]
    with pytest.raises(ConfigError, match="either"):
        _load(tmp_path, raw, settings)


def test_asset_needs_version_placeholder(tmp_path: Path, settings: Settings) -> None:
    raw = _raw()
    _image(raw)["artifact"]["asset"] = "braveheart-linux.tar.gz"
    with pytest.raises(ConfigError, match=r"\{version\}"):
        _load(tmp_path, raw, settings)


def test_binary_is_one_path_component(tmp_path: Path, settings: Settings) -> None:
    raw = _raw()
    _image(raw)["artifact"]["binary"] = "../braveheart"
    with pytest.raises(ConfigError, match="binary"):
        _load(tmp_path, raw, settings)


def test_config_must_be_a_relative_yaml_path(tmp_path: Path, settings: Settings) -> None:
    raw = _raw()
    _bot(raw)["config"] = "/etc/lichess.yml"
    with pytest.raises(ConfigError, match="config"):
        _load(tmp_path, raw, settings)


def test_bad_retention_fails(tmp_path: Path, settings: Settings) -> None:
    raw = _raw()
    _bot(raw)["logs"] = {"retention_days": 31}
    with pytest.raises(ConfigError, match="retention_days"):
        _load(tmp_path, raw, settings)


def test_bot_tags_are_cross_checked(tmp_path: Path, settings: Settings) -> None:
    raw = _raw()
    raw["tags"]["Project"] = "other"
    with pytest.raises(ConfigError, match="Project must be 'braveheart'"):
        _load(tmp_path, raw, settings)


def test_a_bot_is_tagged_with_its_github_owner(tmp_path: Path, settings: Settings) -> None:
    """Organization is the owner in config/projects.yaml; the file may not state it."""
    bot = _load(tmp_path, _raw(), settings)
    assert bot.tags["Organization"] == "Braveheart-Chess" and bot.tags["ManagedBy"] == "JAWS"
    assert bot.records_bucket == "jaws-braveheart-records"
    raw = _raw()
    raw["tags"]["Organization"] = "Braveheart-Chess"
    with pytest.raises(ConfigError, match=r"tags\.Organization is set by jaws"):
        _load(tmp_path, raw, settings)


def _without_task_runner(raw: dict[str, Any]) -> dict[str, Any]:
    raw["components"] = [c for c in raw["components"] if c["kind"] != "task-runner"]
    return raw


def _task_runner(raw: dict[str, Any]) -> dict[str, Any]:
    component: dict[str, Any] = next(c for c in raw["components"] if c["kind"] == "task-runner")
    return component


def test_task_runner_loads_and_names_derive(bot: Project) -> None:
    runner = bot.task_runner
    assert runner is not None
    assert runner.instance_types == ("c8a.xlarge", "c8a.8xlarge", "c8a.16xlarge")
    assert runner.default_instance_type == "c8a.16xlarge"
    assert (runner.market, runner.max_price_fraction, runner.on_demand_fallback) == (
        "spot",
        0.58,
        True,
    )
    assert (runner.spot_wait_minutes, runner.max_vcpus, runner.slot_wait_minutes) == (5, 192, 30)
    assert (runner.max_hours, runner.results_days, runner.log_retention_days) == (6, 7, 14)
    assert bot.task_name == "jaws-braveheart-task"
    assert bot.task_template == "jaws-braveheart-task"
    assert bot.task_log_group == "/jaws/braveheart/tasks"
    assert bot.task_bucket == "jaws-braveheart-tasks"
    assert bot.task_prefix == "tasks/"
    assert bot.role_name("task") == "jaws-braveheart-ci-task"


def test_task_runner_defaults(tmp_path: Path, settings: Settings) -> None:
    raw = _raw()
    raw["components"] = [c for c in raw["components"] if c["kind"] != "task-runner"]
    raw["components"].append({"kind": "task-runner"})
    runner = _load(tmp_path, raw, settings).task_runner
    assert runner is not None
    assert runner.instance_types == ("c8a.xlarge", "c8a.8xlarge", "c8a.16xlarge")
    assert runner.default_instance_type == "c8a.16xlarge"
    assert (runner.market, runner.max_price_fraction, runner.on_demand_fallback) == (
        "spot",
        0.58,
        True,
    )
    assert (runner.spot_wait_minutes, runner.max_vcpus, runner.slot_wait_minutes) == (5, 192, 30)
    assert runner.max_hours == 6


def test_project_without_task_runner_loads(tmp_path: Path, settings: Settings) -> None:
    raw = _without_task_runner(_raw())
    raw["components"] = [c for c in raw["components"] if c["kind"] != "dataset"]
    assert _load(tmp_path, raw, settings).task_runner is None


@pytest.mark.parametrize("bad", ["t3.large", "t4g.xlarge", "c8a xlarge", "C8A.xlarge"])
def test_task_runner_rejects_burstable_or_malformed_types(
    tmp_path: Path, settings: Settings, bad: str
) -> None:
    raw = _raw()
    _task_runner(raw)["instance_types"] = ["c8a.xlarge", bad]
    with pytest.raises(ConfigError, match="instance_types"):
        _load(tmp_path, raw, settings)


def test_task_runner_rejects_empty_types(tmp_path: Path, settings: Settings) -> None:
    raw = _raw()
    _task_runner(raw)["instance_types"] = []
    with pytest.raises(ConfigError, match="instance_types"):
        _load(tmp_path, raw, settings)


def test_task_runner_default_must_be_allowed(tmp_path: Path, settings: Settings) -> None:
    raw = _raw()
    _task_runner(raw)["default_instance_type"] = "c8a.4xlarge"
    with pytest.raises(ConfigError, match="default_instance_type"):
        _load(tmp_path, raw, settings)


@pytest.mark.parametrize(
    ("field", "value"),
    [("max_hours", 0), ("max_hours", 25), ("max_vcpus", 0), ("max_vcpus", 1025),
     ("results_days", 0), ("results_days", 31), ("log_retention_days", 10),
     ("max_price_fraction", 0), ("max_price_fraction", 1.01), ("spot_wait_minutes", 0),
     ("spot_wait_minutes", 31), ("slot_wait_minutes", -1), ("slot_wait_minutes", 121),
     ("market", "reserved")],
)  # fmt: skip
def test_task_runner_bounds(tmp_path: Path, settings: Settings, field: str, value: object) -> None:
    raw = _raw()
    _task_runner(raw)[field] = value
    with pytest.raises(ConfigError, match=field):
        _load(tmp_path, raw, settings)


def test_two_task_runners_fail(tmp_path: Path, settings: Settings) -> None:
    raw = _raw()
    raw["components"].append(dict(_task_runner(raw)))
    with pytest.raises(ConfigError, match="at most one task-runner"):
        _load(tmp_path, raw, settings)


def test_task_runner_alone_is_a_research_project(tmp_path: Path, settings: Settings) -> None:
    raw = _raw()
    raw["components"] = [{**_task_runner(raw), "profiles": {}}]
    project = _load(tmp_path, raw, settings)
    assert project.config.kind == "research"
    assert project.task_runner is not None


def _dataset(raw: dict[str, Any]) -> dict[str, Any]:
    component: dict[str, Any] = next(c for c in raw["components"] if c["kind"] == "dataset")
    return component


def test_dataset_loads(bot: Project) -> None:
    (dataset,) = bot.datasets
    assert dataset.name == "nnue"
    assert dataset.bucket == "jaws-braveheart-nnue"
    assert dataset.prefix == "data/"
    assert dataset.writers == ("task-runner",)
    assert dataset.readers == ()
    assert dataset.transition_days == 0
    assert bot.dataset_bucket("nnue") == "jaws-braveheart-nnue"


def test_project_without_dataset_loads(tmp_path: Path, settings: Settings) -> None:
    raw = _raw()
    raw["components"] = [c for c in raw["components"] if c["kind"] != "dataset"]
    for component in raw["components"]:
        for profile in component.get("profiles", {}).values():
            profile.pop("datasets", None)
    assert _load(tmp_path, raw, settings).datasets == ()


def test_dataset_bucket_must_be_the_derived_name(tmp_path: Path, settings: Settings) -> None:
    raw = _raw()
    _dataset(raw)["bucket"] = "my-own-bucket"
    with pytest.raises(ConfigError, match="jaws-braveheart-nnue"):
        _load(tmp_path, raw, settings)


def test_dataset_bucket_is_required(tmp_path: Path, settings: Settings) -> None:
    raw = _raw()
    del _dataset(raw)["bucket"]
    with pytest.raises(ConfigError, match="bucket"):
        _load(tmp_path, raw, settings)


@pytest.mark.parametrize("bad", ["data", "/data/", "", "Data/", "data//", "../data/"])
def test_dataset_prefix_shape(tmp_path: Path, settings: Settings, bad: str) -> None:
    raw = _raw()
    _dataset(raw)["prefix"] = bad
    with pytest.raises(ConfigError, match="prefix"):
        _load(tmp_path, raw, settings)


def test_dataset_nested_prefix_loads(tmp_path: Path, settings: Settings) -> None:
    raw = _raw()
    _dataset(raw)["prefix"] = "data/selfplay=v1/"
    assert _load(tmp_path, raw, settings).datasets[0].prefix == "data/selfplay=v1/"


@pytest.mark.parametrize("bad", ["records", "tasks", "NNUE", "nn_ue", "-nnue"])
def test_dataset_name_shape_and_reserved_names(
    tmp_path: Path, settings: Settings, bad: str
) -> None:
    raw = _raw()
    _dataset(raw)["name"] = bad
    _dataset(raw)["bucket"] = f"jaws-braveheart-{bad}"
    with pytest.raises(ConfigError, match="name"):
        _load(tmp_path, raw, settings)


def test_dataset_task_runner_writer_needs_a_task_runner(tmp_path: Path, settings: Settings) -> None:
    raw = _without_task_runner(_raw())
    with pytest.raises(ConfigError, match="task-runner"):
        _load(tmp_path, raw, settings)


def test_dataset_without_writers_needs_no_task_runner(tmp_path: Path, settings: Settings) -> None:
    raw = _without_task_runner(_raw())
    _dataset(raw)["writers"] = []
    assert _load(tmp_path, raw, settings).datasets[0].writers == ()


def test_dataset_unknown_writer_fails(tmp_path: Path, settings: Settings) -> None:
    raw = _raw()
    _dataset(raw)["writers"] = ["lichess-bot"]
    with pytest.raises(ConfigError, match="writers"):
        _load(tmp_path, raw, settings)


def test_dataset_readers_are_role_arns(tmp_path: Path, settings: Settings) -> None:
    raw = _raw()
    _dataset(raw)["readers"] = ["*"]
    with pytest.raises(ConfigError, match="readers"):
        _load(tmp_path, raw, settings)
    _dataset(raw)["readers"] = ["arn:aws:iam::123456789012:role/trainer"]
    assert _load(tmp_path, raw, settings).datasets[0].readers == (
        "arn:aws:iam::123456789012:role/trainer",
    )


@pytest.mark.parametrize("reader", ["main-site/ci-apply", "handbook/ci-sync", "internal/ci-sync"])
def test_a_dataset_reader_is_never_a_site_a_mirror_or_a_private_site(
    tmp_path: Path, settings: Settings, reader: str
) -> None:
    raw = _raw()
    _dataset(raw)["readers"] = [reader]
    project = reader.split("/")[0]
    with pytest.raises(
        ConfigError,
        match=rf"names project '{project}', which is not a bot, research or databricks project",
    ):
        _load(tmp_path, raw, settings)


def test_dataset_transition_days_bounds(tmp_path: Path, settings: Settings) -> None:
    raw = _raw()
    _dataset(raw)["transition_days"] = -1
    with pytest.raises(ConfigError, match="transition_days"):
        _load(tmp_path, raw, settings)


def test_two_datasets_with_one_name_fail(tmp_path: Path, settings: Settings) -> None:
    raw = _raw()
    raw["components"].append(dict(_dataset(raw)))
    with pytest.raises(ConfigError, match="dataset names must be unique"):
        _load(tmp_path, raw, settings)


# -- task profiles ----------------------------------------------------------------


def _gpu(raw: dict[str, Any]) -> dict[str, Any]:
    profile: dict[str, Any] = _task_runner(raw)["profiles"]["gpu"]
    return profile


def test_the_gpu_profile_loads(bot: Project) -> None:
    runner = bot.task_runner
    assert runner is not None
    assert runner.profile_names == ("cpu", "gpu", "sprt", "match", "datagen", "relabel")
    gpu = runner.profile("gpu")
    assert (gpu.default_instance_type, gpu.market, gpu.max_vcpus) == ("g6.xlarge", "on-demand", 4)
    assert (gpu.image, gpu.root_volume_gb, gpu.whole_cores, gpu.gpu) == (
        "deep-learning-gpu", 200, False, True,
    )  # fmt: skip
    assert gpu.datasets["nnue"].read == ("selfplay/",)
    assert gpu.datasets["nnue"].write == ("nets/",)
    assert bot.profile_task_name("gpu") == "jaws-braveheart-task-gpu"
    assert bot.profile_task_name("cpu") == "jaws-braveheart-task"


def test_the_cpu_profile_is_the_task_runners_own_fields(bot: Project) -> None:
    runner = bot.task_runner
    assert runner is not None
    cpu = runner.profile("cpu")
    assert cpu.instance_types == runner.instance_types
    assert (cpu.market, cpu.max_vcpus, cpu.whole_cores, cpu.gpu, cpu.image) == (
        "spot", 192, True, False, None,
    )  # fmt: skip


@pytest.mark.parametrize("name", ["sprt", "match", "datagen", "relabel"])
def test_a_cpu_workflow_profile_has_the_cpu_profiles_instance_setup(
    bot: Project, name: str
) -> None:
    """No image and no gpu: the pinned Amazon Linux image, whole cores, the same disk."""
    runner = bot.task_runner
    assert runner is not None
    cpu, profile = runner.profile("cpu"), runner.profile(name)
    assert (profile.image, profile.gpu, profile.whole_cores) == (None, False, True)
    assert (profile.root_volume_gb, profile.scratch) == (cpu.root_volume_gb, cpu.scratch)
    assert profile.max_hours == cpu.max_hours


@pytest.mark.parametrize(
    ("name", "market", "max_vcpus"),
    [
        ("sprt", "on-demand", 128),
        ("match", "on-demand", 64),
        ("datagen", "spot", 192),
        ("relabel", "spot", 192),
    ],
)
def test_each_workflow_profile_has_its_market_and_budget(
    bot: Project, name: str, market: str, max_vcpus: int
) -> None:
    runner = bot.task_runner
    assert runner is not None
    profile = runner.profile(name)
    assert (profile.market, profile.max_vcpus) == (market, max_vcpus)
    assert profile.default_instance_type == "c8a.16xlarge"
    assert (profile.max_price_fraction, profile.on_demand_fallback) == (0.58, True)


def test_the_workflow_profiles_dataset_grants(bot: Project) -> None:
    """A gating or match task touches no data; relabel writes only its own part."""
    runner = bot.task_runner
    assert runner is not None
    assert runner.profile("sprt").datasets == {} and runner.profile("match").datasets == {}
    datagen = runner.profile("datagen").datasets["nnue"]
    assert (datagen.read, datagen.write) == ((), ("selfplay/",))
    relabel = runner.profile("relabel").datasets["nnue"]
    assert (relabel.read, relabel.write) == (("selfplay/",), ("selfplay/relabel/",))


def test_scratch_defaults_to_the_instance_store_for_gpu_profiles_only(bot: Project) -> None:
    """The braveheart file sets no `scratch`: gpu reads from the NVMe, cpu stays put."""
    runner = bot.task_runner
    assert runner is not None
    assert runner.profile("gpu").scratch == "instance-store"
    assert runner.profile("cpu").scratch == "root-volume"


@pytest.mark.parametrize(("gpu", "scratch"), [(True, "root-volume"), (False, "instance-store")])
def test_a_profile_may_choose_its_scratch(
    tmp_path: Path, settings: Settings, gpu: bool, scratch: str
) -> None:
    raw = _raw()
    _gpu(raw).update(gpu=gpu, scratch=scratch)
    runner = _load(tmp_path, raw, settings).task_runner
    assert runner is not None and runner.profile("gpu").scratch == scratch


def test_scratch_takes_only_the_two_places(tmp_path: Path, settings: Settings) -> None:
    raw = _raw()
    _gpu(raw)["scratch"] = "tmpfs"
    with pytest.raises(ConfigError, match="scratch"):
        _load(tmp_path, raw, settings)


def test_the_allow_list_covers_every_profile(bot: Project) -> None:
    runner = bot.task_runner
    assert runner is not None
    assert runner.all_instance_types == (
        "c8a.xlarge", "c8a.8xlarge", "c8a.16xlarge", "g6.xlarge", "g6.2xlarge", "g6e.xlarge",
    )  # fmt: skip


def test_a_file_without_profiles_is_unchanged(tmp_path: Path, settings: Settings) -> None:
    raw = _raw()
    del _task_runner(raw)["profiles"]
    runner = _load(tmp_path, raw, settings).task_runner
    assert runner is not None and runner.profile_names == ("cpu",)


def test_cpu_is_not_a_listed_profile(tmp_path: Path, settings: Settings) -> None:
    raw = _raw()
    _task_runner(raw)["profiles"]["cpu"] = _gpu(raw)
    with pytest.raises(ConfigError, match="cpu is the task-runner's own fields"):
        _load(tmp_path, raw, settings)


def test_a_profile_needs_a_pinned_image(tmp_path: Path, settings: Settings) -> None:
    raw = _raw()
    _gpu(raw)["image"] = "unpinned"
    with pytest.raises(ConfigError, match="image 'unpinned' is not pinned"):
        _load(tmp_path, raw, settings)


def test_a_profile_may_only_reach_the_files_datasets(tmp_path: Path, settings: Settings) -> None:
    raw = _raw()
    _gpu(raw)["datasets"] = {"other": {"read": ["x/"]}}
    with pytest.raises(ConfigError, match="datasets other are not dataset components"):
        _load(tmp_path, raw, settings)


@pytest.mark.parametrize("prefix", ["/selfplay/", "selfplay", "../nets/"])
def test_dataset_access_takes_sub_prefixes(tmp_path: Path, settings: Settings, prefix: str) -> None:
    raw = _raw()
    _gpu(raw)["datasets"] = {"nnue": {"read": [prefix]}}
    with pytest.raises(ConfigError, match="sub-prefix"):
        _load(tmp_path, raw, settings)


def test_dataset_access_grants_something(tmp_path: Path, settings: Settings) -> None:
    raw = _raw()
    _gpu(raw)["datasets"] = {"nnue": {}}
    with pytest.raises(ConfigError, match="at least one read or write"):
        _load(tmp_path, raw, settings)


def test_a_profile_refuses_burstable_types(tmp_path: Path, settings: Settings) -> None:
    raw = _raw()
    _gpu(raw)["instance_types"] = ["t3.large"]
    _gpu(raw)["default_instance_type"] = "t3.large"
    with pytest.raises(ConfigError, match="burstable"):
        _load(tmp_path, raw, settings)


def test_a_profile_default_type_must_be_allowed(tmp_path: Path, settings: Settings) -> None:
    raw = _raw()
    _gpu(raw)["default_instance_type"] = "g6.12xlarge"
    with pytest.raises(ConfigError, match="must be one of instance_types"):
        _load(tmp_path, raw, settings)


# -- research projects: a dataset and a task-runner, no bot -------------------


def test_the_research_fixture_is_a_research_project(research: Project, bot: Project) -> None:
    assert research.kind == "research"
    assert research.config.kind == "research"
    assert research.stack_kind == "bot"
    assert research.has_components
    assert bot.kind == "bot"
    assert bot.stack_kind == "bot"
    assert bot.has_components


def test_a_site_has_no_components_and_the_site_stack(settings: Settings) -> None:
    site = Project.from_config(
        load_site_config(FIXTURES / "sites" / "guitar-knowledge-base.yaml"), settings
    )
    assert not site.has_components
    assert site.stack_kind == "site"


def test_a_file_with_only_a_dataset_is_research(tmp_path: Path, settings: Settings) -> None:
    raw = _raw()
    raw["components"] = [_dataset(raw)]
    _dataset(raw)["writers"] = []
    project = _load(tmp_path, raw, settings)
    assert project.kind == "research"
    assert project.task_runner is None
    assert [d.name for d in project.datasets] == ["nnue"]


def test_an_image_without_a_bot_still_fails(tmp_path: Path, settings: Settings) -> None:
    raw = _raw()
    raw["components"] = [_image(raw), _task_runner(raw)]
    with pytest.raises(ConfigError, match="exactly one lichess-bot"):
        _load(tmp_path, raw, settings)


def test_the_research_project_uses_the_task_names(research: Project) -> None:
    assert research.task_bucket == "jaws-math-prover-tasks"
    assert research.task_log_group == "/jaws/math-prover/tasks"
    assert research.profile_task_name("cpu") == "jaws-math-prover-task"
    assert research.profile_task_name("train") == "jaws-math-prover-task-train"
    assert research.task_runner is not None
    assert research.task_runner.profile_names == ("cpu", "train")
    (dataset,) = research.datasets
    assert dataset.bucket == "jaws-math-prover-artifacts"
    assert research.dataset_bucket("artifacts") == dataset.bucket


def test_bot_accessors_refuse_on_research(research: Project) -> None:
    with pytest.raises(ConfigError, match="not a bot"):
        _ = research.bot
    with pytest.raises(ConfigError, match="not a bot"):
        _ = research.image
    with pytest.raises(ConfigError, match="not a site"):
        _ = research.site_bucket


def test_research_secrets_are_not_read(research: Project) -> None:
    # A research file has no lichess-bot to hold secrets; loading never asks for one.
    assert not any(c.kind == "lichess-bot" for c in research.config.components)


def test_rust_defaults_to_true_and_the_cpu_profile_follows_it(
    bot: Project, research: Project
) -> None:
    runner = bot.task_runner
    assert runner is not None
    assert runner.rust is True
    assert runner.profile("cpu").rust is True
    assert runner.profile("gpu").rust is True
    research_runner = research.task_runner
    assert research_runner is not None
    assert research_runner.rust is False
    assert research_runner.profile("cpu").rust is False
    assert research_runner.profile("train").rust is False


# -- databricks projects: only a databricks-workspace --------------------------

DATABRICKS_FILE = FIXTURES / "bots" / "databricks-poc.yaml"


@pytest.fixture
def databricks(settings: Settings) -> Project:
    return Project.from_config(load_site_config(DATABRICKS_FILE), settings)


def test_databricks_only_project_is_kind_databricks(databricks: Project) -> None:
    assert databricks.kind == "databricks"
    assert databricks.config.kind == "databricks"
    assert databricks.stack_kind == "databricks"
    assert databricks.has_components
    assert databricks.databricks.compute_policies == ("small-interactive", "jobs")
    assert databricks.databricks.deployment_name is None
    assert databricks.state_key == "project=databricks-poc/env=prod/databricks-poc-prod.tfstate"


def test_deployer_defaults_to_false(databricks: Project) -> None:
    assert databricks.databricks.deployer is False


def test_deployer_is_a_boolean(tmp_path: Path, settings: Settings) -> None:
    raw: dict[str, Any] = yaml.safe_load(DATABRICKS_FILE.read_text())
    raw["components"][0]["deployer"] = True
    assert _load(tmp_path, raw, settings).databricks.deployer is True
    raw["components"][0]["deployer"] = "yes please"
    with pytest.raises(ConfigError, match="deployer"):
        _load(tmp_path, raw, settings)


def test_databricks_with_bot_rejected(tmp_path: Path, settings: Settings) -> None:
    raw = _raw()
    raw["components"].append({"kind": "databricks-workspace", "compute_policies": ["jobs"]})
    with pytest.raises(ConfigError, match="only component"):
        _load(tmp_path, raw, settings)


def test_databricks_with_dataset_rejected(tmp_path: Path, settings: Settings) -> None:
    raw: dict[str, Any] = yaml.safe_load(DATABRICKS_FILE.read_text())
    raw["components"].append(
        {
            "kind": "dataset",
            "name": "nnue",
            "bucket": "jaws-databricks-poc-nnue",
            "prefix": "data/",
        }
    )
    with pytest.raises(ConfigError, match="only component"):
        _load(tmp_path, raw, settings)


def test_two_databricks_workspaces_fail(tmp_path: Path, settings: Settings) -> None:
    raw: dict[str, Any] = yaml.safe_load(DATABRICKS_FILE.read_text())
    raw["components"].append(dict(raw["components"][0]))
    with pytest.raises(ConfigError, match="at most one databricks-workspace"):
        _load(tmp_path, raw, settings)


def test_policy_outside_guardrails_rejected(tmp_path: Path, settings: Settings) -> None:
    raw: dict[str, Any] = yaml.safe_load(DATABRICKS_FILE.read_text())
    raw["components"][0]["compute_policies"] = ["small-interactive", "gpu-everything"]
    with pytest.raises(ConfigError, match=r"gpu-everything.*config/projects\.yaml"):
        _load(tmp_path, raw, settings)


def test_databricks_project_without_guardrail_entry_rejected(
    tmp_path: Path, settings: Settings
) -> None:
    # A databricks-type entry needs its databricks entry, so the case left is a
    # project onboarded as another type whose own file declares a workspace.
    raw_settings = settings.model_dump(mode="json", by_alias=True, exclude_defaults=True)
    onboard(raw_settings, "databricks-poc", ProjectGuardrails(), type="research")
    bare = Settings.model_validate(raw_settings)
    raw: dict[str, Any] = yaml.safe_load(DATABRICKS_FILE.read_text())
    with pytest.raises(
        ConfigError, match=r"projects\.databricks-poc\.databricks.*config/projects\.yaml"
    ):
        _load(tmp_path, raw, bare)


def test_databricks_tags_include_cost_center_and_workspace(databricks: Project) -> None:
    tags = databricks.databricks_tags
    assert tags["CostCenter"] == "cc-0000"
    assert tags["Workspace"] == "databricks-poc-prod"
    required = {"Project", "Environment", "CostCenter", "Owner", "ManagedBy", "Workspace"}
    assert required <= tags.keys()
    assert not {"Vendor", "Creator", "ClusterName", "ClusterId", "Name"} & tags.keys()
    assert tags["Project"] == "databricks-poc"


def test_databricks_reserved_tag_keys_rejected(tmp_path: Path, settings: Settings) -> None:
    raw: dict[str, Any] = yaml.safe_load(DATABRICKS_FILE.read_text())
    raw["tags"]["Creator"] = "someone"
    with pytest.raises(ConfigError, match="Creator"):
        _load(tmp_path, raw, settings)


def test_databricks_accessors_refuse_on_other_kinds(bot: Project) -> None:
    with pytest.raises(ConfigError, match="not a databricks project"):
        _ = bot.databricks
    with pytest.raises(ConfigError, match="not a databricks project"):
        _ = bot.databricks_tags


def test_a_databricks_project_is_tagged_with_its_github_owner(
    tmp_path: Path, settings: Settings
) -> None:
    raw: dict[str, Any] = yaml.safe_load(DATABRICKS_FILE.read_text())
    tags = _load(tmp_path, raw, settings).databricks_tags
    assert tags["Organization"] == "Test-Fixtures" and tags["ManagedBy"] == "JAWS"
    raw["tags"]["ManagedBy"] = "JAWS"
    with pytest.raises(ConfigError, match=r"tags\.ManagedBy is set by jaws"):
        _load(tmp_path, raw, settings)


DATABRICKS_FILE = FIXTURES / "bots" / "databricks-poc.yaml"


def _workspace_raw(**changes: Any) -> dict[str, Any]:
    raw: dict[str, Any] = yaml.safe_load(DATABRICKS_FILE.read_text())
    raw["components"][0].update(changes)
    return raw


def test_workspace_users_load(tmp_path: Path, settings: Settings) -> None:
    project = _load(tmp_path, _workspace_raw(), settings)
    assert project.databricks.users == ("user@example.com",)


def test_workspace_users_default_to_none(tmp_path: Path, settings: Settings) -> None:
    raw = _workspace_raw()
    del raw["components"][0]["users"]
    assert _load(tmp_path, raw, settings).databricks.users == ()


def test_workspace_users_are_lowercased(tmp_path: Path, settings: Settings) -> None:
    project = _load(tmp_path, _workspace_raw(users=["Ann@Corp.test"]), settings)
    assert project.databricks.users == ("ann@corp.test",)


@pytest.mark.parametrize("bad", ["not-an-email", "a@b", "a b@corp.test", ""])
def test_workspace_users_must_be_emails(tmp_path: Path, settings: Settings, bad: str) -> None:
    with pytest.raises(ConfigError, match="not an email address"):
        _load(tmp_path, _workspace_raw(users=[bad]), settings)


def test_workspace_users_must_not_repeat(tmp_path: Path, settings: Settings) -> None:
    with pytest.raises(ConfigError, match="must not repeat"):
        _load(tmp_path, _workspace_raw(users=["a@corp.test", "A@corp.test"]), settings)


def test_a_workspace_user_who_is_also_an_admin_is_refused(
    tmp_path: Path, settings: Settings
) -> None:
    guard = settings.projects["databricks-poc"].databricks
    assert guard is not None
    admin = guard.admins[0].upper()  # the overlap check ignores case
    with pytest.raises(ConfigError, match=r"admins are set centrally.*config/projects\.yaml"):
        _load(tmp_path, _workspace_raw(users=[admin]), settings)


def _pinned(raw: dict[str, Any], version: str = "v0.13.0") -> dict[str, Any]:
    """The fixture as a bot repository running another repository's engine, pinned."""
    raw["repository"] = raw["tags"]["Repository"] = "Braveheart-Chess/braveheart-lichess-bot"
    _image(raw)["artifact"]["repository"] = "Braveheart-Chess/braveheart"
    _image(raw)["artifact"]["version"] = version
    _bot(raw)["track"] = "pinned"
    return raw


def test_a_pinned_bot_takes_its_engine_from_another_repository(
    tmp_path: Path, settings: Settings
) -> None:
    project = _load(tmp_path, _pinned(_raw()), settings)
    assert project.pinned_version == "v0.13.0"
    assert project.release_repository == "Braveheart-Chess/braveheart"
    assert project.config.repository == "Braveheart-Chess/braveheart-lichess-bot"


def test_the_release_repository_defaults_to_the_project_repository(bot: Project) -> None:
    assert bot.release_repository == "Braveheart-Chess/braveheart"
    assert bot.pinned_version is None


def test_pinned_needs_a_version(tmp_path: Path, settings: Settings) -> None:
    raw = _pinned(_raw())
    del _image(raw)["artifact"]["version"]
    with pytest.raises(
        ConfigError, match=r"track: pinned needs container-image\.artifact\.version"
    ):
        _load(tmp_path, raw, settings)


def test_a_version_needs_track_pinned(tmp_path: Path, settings: Settings) -> None:
    raw = _pinned(_raw())
    _bot(raw)["track"] = "latest-release"
    with pytest.raises(ConfigError, match=r"set lichess-bot\.track: pinned"):
        _load(tmp_path, raw, settings)


@pytest.mark.parametrize("version", ["0.13.0", "v0.13", "v0.13.0-rc.1", "latest"])
def test_the_pin_is_a_release_tag(tmp_path: Path, settings: Settings, version: str) -> None:
    with pytest.raises(ConfigError, match="version"):
        _load(tmp_path, _pinned(_raw(), version), settings)


@pytest.mark.parametrize("repository", ["braveheart", "a/b/c", "https://github.com/a/b"])
def test_the_artifact_repository_is_owner_slash_name(
    tmp_path: Path, settings: Settings, repository: str
) -> None:
    raw = _pinned(_raw())
    _image(raw)["artifact"]["repository"] = repository
    with pytest.raises(ConfigError, match="repository"):
        _load(tmp_path, raw, settings)


def _with_platform_tags(settings: Settings, tags: dict[str, str]) -> Settings:
    return settings.model_copy(
        update={"context": settings.context.model_copy(update={"tags": tags})}
    )


def test_a_bot_carries_the_platform_s_tags(tmp_path: Path, settings: Settings) -> None:
    tagged = _with_platform_tags(settings, {"Department": "research"})
    assert _load(tmp_path, _raw(), tagged).tags["Department"] == "research"


def test_a_project_file_cannot_state_a_platform_tag(tmp_path: Path, settings: Settings) -> None:
    raw = _raw()
    raw["tags"]["Department"] = "chess"
    with pytest.raises(ConfigError, match=r"tags\.Department is set by jaws \(context\.tags"):
        _load(tmp_path, raw, _with_platform_tags(settings, {"Department": "research"}))


def test_the_stop_commands_still_load_a_file_that_states_a_platform_tag(
    tmp_path: Path, settings: Settings
) -> None:
    """Like a guardrail change, a new platform tag must not strand an instance."""
    raw = _raw()
    raw["tags"]["Department"] = "chess"
    path = tmp_path / "jaws.yaml"
    path.write_text(yaml.safe_dump(raw))
    tagged = _with_platform_tags(settings, {"Department": "research"})
    project = Project.from_config(load_site_config(path), tagged, check_guardrails=False)
    assert project.tags["Department"] == "research"
