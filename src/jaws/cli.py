"""The `jaws` command line.

Every command loads the tool configuration (config/, which a platform's image holds at
/etc/jaws/config) and the site file (from the working directory), derives the rest, runs
its preflight checks and then Terraform or S3. Failures map to exit codes: 1
Terraform/AWS, 2 configuration, 3 preflight.
"""

from __future__ import annotations

import functools
import json
import logging
import os
import sys
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from importlib.metadata import PackageNotFoundError
from importlib.metadata import version as package_version
from pathlib import Path
from typing import TYPE_CHECKING, Annotated, Any, Literal

import boto3
import botocore.config
import typer
from botocore.exceptions import BotoCoreError, ClientError

from . import (
    access,
    accounts,
    aws,
    checks,
    costs,
    databricks,
    databricks_auth,
    databricks_destroy,
    databricks_names,
    fingerprints,
    github,
    identity,
    image,
    monitoring,
    platform,
    records,
    releases,
    report,
    rollout,
    run_records,
    stack,
    subjects,
    sync,
    tasks,
)
from . import bot as botlib
from . import mirror as mirrors
from . import private_site as private_sites
from .checks import render as checks_render
from .checks.framework import (
    CheckContext,
    CheckResult,
    Outcome,
    Severity,
    Stage,
    raise_on_errors,
    registered,
    run_stage,
)
from .components import CPU_PROFILE, TaskRunner
from .email import credentials as email_credentials
from .email import reconcile as email_reconcile
from .email import zoho as email_zoho
from .email.provider import Provider as EmailProvider
from .errors import ConfigError, PreflightError, RunError, SitesError
from .events import EventLog, base_fields
from .log import annotate_error, artifacts_dir, phase, setup_logging
from .mirror import Mirror
from .private_site import PrivateSite
from .product import PLAN_COMMENT_MAX_BYTES
from .project import Project, Role
from .settings import (
    DatabricksSection,
    EmailSection,
    MonitoringSection,
    Settings,
    default_config_path,
    load_settings,
    parse_duration,
)
from .site import DEV_PREFIX, ENVIRONMENT, PROD_PREFIX, SITE_FILE, Site, load_site_config

if TYPE_CHECKING:
    from mypy_boto3_s3 import S3Client

app = typer.Typer(
    name="jaws",
    help="Provisions and publishes a site from jaws.yaml.",
    no_args_is_help=True,
    add_completion=False,
    rich_markup_mode=None,
    pretty_exceptions_enable=False,
)
preview_app = typer.Typer(
    help="Pull request previews under previews/pr-<n>/.", no_args_is_help=True
)
config_app = typer.Typer(help="The tool configuration.", no_args_is_help=True)
report_app = typer.Typer(
    help="Render the Markdown the workflows post, from saved output.", no_args_is_help=True
)
bot_app = typer.Typer(
    help="Bot projects: the container image and the Lichess bot server.", no_args_is_help=True
)
secrets_app = typer.Typer(
    help="The bot's secrets in SSM Parameter Store (values are never printed).",
    no_args_is_help=True,
)
task_app = typer.Typer(
    help="Remote CI tasks on ephemeral EC2 instances (projects with a task-runner).",
    no_args_is_help=True,
)
databricks_app = typer.Typer(help="Databricks workspace projects.", no_args_is_help=True)
access_app = typer.Typer(
    help="Onboarded datasets and the handshakes that grant read access to them.",
    no_args_is_help=True,
)
credentials_app = typer.Typer(
    help="The Databricks service principal's client secret.", no_args_is_help=True
)
cost_app = typer.Typer(
    help="The account's spend from Cost Explorer, by the tags every resource carries.",
    no_args_is_help=True,
)
monitoring_app = typer.Typer(
    help="The monitoring and cost platform (config/monitoring.yaml).", no_args_is_help=True
)
monitoring_secrets_app = typer.Typer(
    help="The monitoring stack's secrets in SSM Parameter Store, under /<name_root>/monitoring/ "
    "(values are never printed).",
    no_args_is_help=True,
)
identity_app = typer.Typer(
    help="IAM Identity Center access: who can sign in to which accounts, as which role "
    "(aws.access). Run only from the owner's shell.",
    no_args_is_help=True,
)
accounts_app = typer.Typer(
    help="The accounts' alternate contacts (billing, security, operations) and primary "
    "contact, from aws.contacts, aws.primary_contact and each account's own. Run only from "
    "the owner's shell.",
    no_args_is_help=True,
)
mirror_app = typer.Typer(
    help="Mirror projects: a bucket that follows folders of a repository.", no_args_is_help=True
)
private_site_app = typer.Typer(
    help="Private sites: a static site behind the platform's sign-in.", no_args_is_help=True
)
email_app = typer.Typer(
    help="Organizational email (config/email.yaml): the mailboxes and aliases on the "
    "platform's domain, reconciled with the email provider.",
    no_args_is_help=True,
)
email_credentials_app = typer.Typer(
    help="The email provider's credentials in SSM Parameter Store, under "
    "/<name_root>/email/credentials/ (values are never printed). Run from the owner's shell.",
    no_args_is_help=True,
)
platform_app = typer.Typer(
    help="The platform's own stacks (foundation, monitoring and data-access), run from the "
    "image as a hub's workflows run them.",
    no_args_is_help=True,
)
bot_app.add_typer(secrets_app, name="secrets")
app.add_typer(task_app, name="task")
app.add_typer(bot_app, name="bot")
app.add_typer(preview_app, name="preview")
app.add_typer(config_app, name="config")
app.add_typer(report_app, name="report")
app.add_typer(cost_app, name="cost")
app.add_typer(databricks_app, name="databricks")
app.add_typer(access_app, name="access")
databricks_app.add_typer(credentials_app, name="credentials")
app.add_typer(monitoring_app, name="monitoring")
monitoring_app.add_typer(monitoring_secrets_app, name="secrets")
app.add_typer(platform_app, name="platform")
app.add_typer(identity_app, name="identity")
app.add_typer(accounts_app, name="accounts")
app.add_typer(mirror_app, name="mirror")
app.add_typer(private_site_app, name="private-site")
app.add_typer(email_app, name="email")
email_app.add_typer(email_credentials_app, name="credentials")

LOG_FILE = "jaws.log"


def tool_version() -> str:
    try:
        return package_version("jaws")
    except PackageNotFoundError:
        return "0.0.0+local"


@dataclass
class Run:
    settings: Settings
    site_file: Path
    artifacts: Path
    logger: logging.Logger
    #: `--config` as given.
    config_path: Path | None = None
    #: Off for the cleanup commands (`_cleanup_project`).
    check_guardrails: bool = True
    _site: Site | None = None
    _project: Project | None = None
    _mirror: Mirror | None = None
    _private_site: PrivateSite | None = None

    @property
    def project(self) -> Project:
        """The project file of any kind. Kind-aware commands use this."""
        if self._project is None:
            self._project = Project.from_config(
                load_site_config(self.site_file), self.settings, self.check_guardrails
            )
            self.logger.debug(
                "project %s (%s), state key %s",
                self._project.project,
                self._project.kind,
                self._project.state_key,
            )
        return self._project

    @property
    def kind(self) -> str:
        """The file's kind, before anything is derived from it: a mirror project and a
        private site have no stack, so the kind-aware commands ask this before they ask
        for `project`."""
        return load_site_config(self.site_file).kind

    @property
    def mirror(self) -> Mirror:
        if self._mirror is None:
            self._mirror = Mirror.from_config(load_site_config(self.site_file), self.settings)
            self.logger.debug(
                "mirror %s: bucket %s, paths %s",
                self._mirror.project,
                self._mirror.bucket,
                ", ".join(self._mirror.paths),
            )
        return self._mirror

    @property
    def private_site(self) -> PrivateSite:
        if self._private_site is None:
            self._private_site = PrivateSite.from_config(
                load_site_config(self.site_file), self.settings
            )
            self.logger.debug(
                "private site %s: bucket %s, domain %s, sync role %s",
                self._private_site.project,
                self._private_site.bucket,
                self._private_site.domain,
                self._private_site.sync_role,
            )
        return self._private_site

    @property
    def site(self) -> Site:
        if self._site is None:
            self._site = Site.from_config(load_site_config(self.site_file), self.settings)
            self.logger.debug(
                "site %s: bucket %s, state key %s",
                self._site.project,
                self._site.bucket,
                self._site.state_key,
            )
        return self._site


@app.callback()
def main(
    ctx: typer.Context,
    file: Annotated[Path, typer.Option("--file", "-f", help="Path to the site file.")] = SITE_FILE,
    config: Annotated[
        Path | None,
        typer.Option(
            "--config", help="The tool configuration: the config/ directory, or one file."
        ),
    ] = None,
    debug: Annotated[bool, typer.Option("--debug", help="Console log at debug level.")] = False,
) -> None:
    try:
        artifacts = artifacts_dir()
        settings = load_settings(config)
    except SitesError as exc:
        # Logging is not configured yet: report plainly.
        print(f"error: {exc}", file=sys.stderr)
        raise typer.Exit(exc.exit_code) from exc
    level = "debug" if debug else settings.tool.log_level
    logger = setup_logging(level, settings.tool.log_format, artifacts / LOG_FILE)
    logger.debug("jaws %s, config %s", tool_version(), config or default_config_path())
    ctx.obj = Run(
        settings=settings,
        site_file=file,
        artifacts=artifacts,
        logger=logger,
        config_path=config,
    )


def _command(body: Callable[[Run], None]) -> Callable[[typer.Context], None]:
    """Run a command body, mapping SitesError to an exit code and an annotation."""

    def wrapper(ctx: typer.Context) -> None:
        run: Run = ctx.obj
        try:
            body(run)
        except SitesError as exc:
            run.logger.error("%s", exc)
            annotate_error(str(exc), title=run.settings.brand.name)
            raise typer.Exit(exc.exit_code) from exc

    return wrapper


# -- helpers ------------------------------------------------------------------


def _terraform(run: Run, handshakes: access.Access | None = None) -> stack.Terraform:
    """Terraform for the project's stack: the site stack for a site (exactly as
    before) or the bot stack for a bot or research project. `handshakes` renders
    the project's bucket readers (plan and apply only)."""
    target: stack.Target = run.site if run.project.kind == "site" else run.project
    return stack.Terraform(target, run.settings, run.logger, access=handshakes)


def _project_access(run: Run) -> access.Access | None:
    """The project's handshakes, for plan and apply: None for a project that
    declares no half of one, which then reads no other project's file.

    Reads the registry (datasets/) and each counterpart's file. One that cannot
    be read raises before Terraform runs: readers rendered without it would
    revoke a consumer's access unseen. Each pending handshake naming the project
    is logged with its reason.
    """
    config = run.project.config
    if not access.counterparts(config):
        return None
    root = access.infra_root()
    handshakes = access.access_for_project(
        config, access.load_registry(root / "datasets"), access.project_files_from_env(run.settings)
    )
    project = run.project.project
    for edge in handshakes.edges:
        run.logger.info("handshake: %s reads %s (%s)", edge.consumer, edge.dataset.id, edge.purpose)
    for pending in handshakes.pending:
        if project in (pending.producer, pending.consumer):
            run.logger.info(
                "handshake pending: %s for %s: %s",
                pending.dataset,
                pending.consumer,
                pending.reason,
            )
    return handshakes


def _preflight(run: Run, role: Role, prefix: str | None) -> None:
    with phase("preflight"):
        project = run.project
        session = boto3.session.Session(region_name=project.region)
        aws.check_role(
            session.client("sts"),
            project.role_name(role),
            run.logger,
            account_id=run.settings.aws.account_id,
        )
        if project.kind == "databricks":
            # Two stacks, two state files; `project.state_key` is neither.
            run.logger.info(
                "databricks %s: state %s and %s",
                project.project,
                run.settings.state_key(project.project, ENVIRONMENT, "account"),
                run.settings.state_key(project.project, ENVIRONMENT, "workspace"),
            )
            return
        if project.has_components:
            run.logger.info("%s %s: state %s", project.kind, project.project, project.state_key)
            return
        site = run.site
        if prefix is not None:
            _check_site_bucket(session, site, prefix, run)
        run.logger.info("site %s: bucket %s, state %s", site.project, site.bucket, site.state_key)


def _check_site_bucket(session: boto3.session.Session, site: Site, prefix: str, run: Run) -> None:
    """ListBucket under the prefix the command will use. Roles whose ListBucket
    is conditioned on a prefix (preview, deploy) can still pass this."""
    s3 = session.client("s3")
    try:
        s3.list_objects_v2(Bucket=site.bucket, Prefix=prefix, MaxKeys=1)
    except Exception as exc:
        raise PreflightError(f"cannot list s3://{site.bucket}/{prefix}: {exc}") from exc


def _dist_path(run: Run, dist: Path | None) -> Path:
    # First, so that a project without a site is refused before `release` applies it.
    site = run.site
    path = dist if dist is not None else Path(site.site_section.output_dir)
    if not path.is_dir():
        raise PreflightError(f"built site not found at {path}; pass --dist or build first")
    return path


def _sync_to(
    run: Run, s3: boto3.session.Session, prefix: str, dist: Path, cache_control: str
) -> sync.SyncResult:
    site = run.site
    client = s3.client("s3")
    local = sync.scan_local(
        dist,
        cache_control=cache_control,
        immutable_cache_control=run.settings.sync.immutable_cache_control,
        immutable_paths=site.site_section.immutable_paths,
        html_cache_control=run.settings.sync.html_cache_control,
    )
    remote = sync.list_remote(client, site.bucket, prefix)
    plan = sync.plan_sync(prefix, local, remote)
    run.logger.info(
        "sync plan for s3://%s/%s: %d to upload, %d unchanged, %d to delete",
        site.bucket,
        prefix,
        len(plan.upload),
        len(plan.skip),
        len(plan.delete),
    )
    return sync.execute_sync(client, site.bucket, plan, run.logger)


def _with_terraform(
    run: Run, body: Callable[[stack.Terraform], None], handshakes: access.Access | None = None
) -> None:
    terraform = _terraform(run, handshakes)
    failed = True
    try:
        terraform.prepare()
        body(terraform)
        failed = False
    finally:
        terraform.cleanup(failed=failed)


# -- commands -----------------------------------------------------------------


@app.command()
def validate(ctx: typer.Context) -> None:
    """Validate the tool configuration and the project file, then `terraform validate` offline."""

    def body(run: Run) -> None:
        kind = run.kind
        if kind == "mirror":
            # No stack to render: the file against the hub's entry is the whole check.
            mirror = run.mirror
            with phase("validate"):
                run.logger.info("project file ok: project %s, kind mirror", mirror.project)
                run.logger.info(
                    "derived: bucket %s, paths %s", mirror.bucket, ", ".join(mirror.paths)
                )
            return
        if kind == "private-site":
            # The foundation builds it from the hub's entry: the file against that entry
            # is the whole check.
            private_site = run.private_site
            with phase("validate"):
                run.logger.info(
                    "project file ok: project %s, kind private-site", private_site.project
                )
                run.logger.info(
                    "derived: bucket %s, domain %s", private_site.bucket, private_site.domain
                )
            return
        project = run.project
        if project.kind == "databricks":
            run.logger.info("project file ok: project %s, kind databricks", project.project)
            _databricks_deployment(run, role=None, live=False).validate()
            return
        with phase("validate"):
            if project.kind == "site":
                site = run.site
                run.logger.info("site file ok: project %s, domain %s", site.project, site.domain)
                run.logger.info("derived: bucket %s, state key %s", site.bucket, site.state_key)
            elif project.kind == "research":
                run.logger.info("project file ok: project %s, kind research", project.project)
                run.logger.info("derived: state key %s", project.state_key)
            else:
                run.logger.info(
                    "project file ok: project %s, kind bot, image %s, instance %s",
                    project.project,
                    project.image_repository,
                    project.bot_name,
                )
                run.logger.info("derived: state key %s", project.state_key)

            def tf(terraform: stack.Terraform) -> None:
                terraform.init(backend=False)
                terraform.validate()

            _with_terraform(run, tf)
            run.logger.info("stack validates")

    _command(body)(ctx)


def _keeps_records(project: Project) -> bool:
    return project.kind == "bot" and project.bot.records.s3


def _dropped_records(project: Project, state: list[str]) -> bool:
    """A bot project whose file no longer ships games to S3 (it dropped its bot and
    became a research project, or turned records off) while its state still holds
    the records bucket. The bucket has prevent_destroy, which rejects any plan that
    would delete it, and its games are kept forever: release it from state instead,
    as `destroy` does."""
    return (
        project.has_components
        and not _keeps_records(project)
        and any(a.startswith("module.records") for a in state)
    )


def _dropped_image(project: Project, state: list[str]) -> bool:
    """A project without a bot whose state still holds the image repository: this
    apply deletes it."""
    return project.kind != "bot" and any(a.startswith("module.image") for a in state)


def _prepare_dropped_bot(run: Run, terraform: stack.Terraform, state: list[str]) -> None:
    """Before applying a project that dropped its bot (or its records): refuse while
    the image repository holds images, which ECR would refuse to delete, then release
    the records bucket from state so its games are kept."""
    project = run.project
    if _dropped_image(project, state):
        session = boto3.session.Session(region_name=project.region)
        try:
            tags = image.present_tags(session.client("ecr"), project.image_repository)
        except RunError:
            tags = set()  # the repository is already gone
        if tags:
            raise PreflightError(
                f"{project.project} no longer has a bot, so this apply deletes "
                f"{project.image_repository}, which still holds {len(tags)} image tag(s); "
                "ECR refuses to delete it while it has images. Delete them first with admin "
                "credentials: aws ecr batch-delete-image --repository-name "
                f"{project.image_repository} "
                '--image-ids "$(aws ecr list-images --repository-name '
                f'{project.image_repository} --query imageIds --output json)"'
            )
    if _dropped_records(project, state):
        with phase("keep records"):
            terraform.state_rm("module.records")
            run.logger.info(
                "released %s from Terraform state: the project no longer ships games to it; "
                "the bucket and its games are kept",
                project.records_bucket,
            )


def _dropped_datasets(project: Project, state: list[str]) -> list[str]:
    """Datasets whose buckets are still in the project's Terraform state but no
    longer in its file: given to another project, say. Each bucket has
    prevent_destroy, which rejects any plan that would delete it."""
    if not project.has_components:
        return []
    declared = {d.name for d in project.datasets}
    in_state = stack.dataset_names(stack.dataset_bucket_addresses(state))
    return [name for name in in_state if name not in declared]


def _still_approved(run: Run, name: str) -> bool:
    """Whether config/projects.yaml still approves the dataset's bucket for this project.
    Releasing a bucket takes two changes: the project file drops the dataset and
    a reviewed change to config/projects.yaml drops its approval, so a dataset removed from
    a file by mistake is refused instead of quietly left unmanaged."""
    approved = run.settings.projects.get(run.project.project)
    return approved is not None and run.project.dataset_bucket(name) in approved.datasets


def _dataset_refusal(run: Run, names: list[str]) -> str | None:
    """Why the dropped datasets cannot be released yet, or None when they can."""
    blocked = [name for name in names if _still_approved(run, name)]
    if not blocked:
        return None
    buckets = ", ".join(run.project.dataset_bucket(n) for n in blocked)
    return (
        f"{run.project.project}'s file no longer declares {', '.join(blocked)}, but "
        f"config/projects.yaml still approves {buckets} for it. "
        "Put the dataset back, or remove the "
        "approval from projects."
        f"{run.project.project}.datasets in jaws (a reviewed change); "
        "the next Bot apply then releases the bucket from state and keeps it and its data"
    )


def _release_dropped_datasets(run: Run, terraform: stack.Terraform, state: list[str]) -> None:
    """Before applying: release from state the buckets of datasets the file no longer
    declares and config/projects.yaml no longer approves, as `destroy` does. The bucket and
    its data are kept; its IAM grants go with this apply."""
    dropped = _dropped_datasets(run.project, state)
    if not dropped:
        return
    refusal = _dataset_refusal(run, dropped)
    if refusal:
        raise PreflightError(refusal)
    with phase("keep datasets"):
        for address in stack.dataset_bucket_addresses(state):
            if stack.dataset_names([address])[0] in dropped:
                terraform.state_rm(address)
        for name in dropped:
            run.logger.info(
                "released %s from Terraform state: %s no longer declares the dataset %s; "
                "the bucket and its data are kept",
                run.project.dataset_bucket(name),
                run.project.project,
                name,
            )


#: The plan text when dataset buckets must be released before anything can be planned.
DROPPED_DATASETS_PLAN = (
    "Not planned: {project} no longer declares {buckets}, still in its Terraform state. "
    "Each bucket has prevent_destroy, so Terraform rejects any plan that would delete it. "
    "The next Bot apply releases them from state first (each bucket and its data are kept, "
    "as `destroy` keeps them), then plans and applies the rest, including removing the "
    "datasets' grants from the task roles. Plans run normally after that apply.\n"
)


#: The plan text when a records bucket must be released before anything can be planned.
DROPPED_RECORDS_PLAN = (
    "Not planned: {project} no longer ships games to {bucket}, which is still in its "
    "Terraform state. The bucket has prevent_destroy, so Terraform rejects any plan that "
    "would delete it. The next Bot apply releases it from state first (the bucket and its "
    "games are kept, as `destroy` keeps them), then plans and applies the rest: for a bot "
    "that became a research project, deleting the bot's instance, image repository, role, "
    "security group, log group and parameters. Plans run normally after that apply.\n"
)


def plan_subject(project: str, settings: Settings, domain: str | None = None) -> str:
    """What a plan comment is about: the site's domain or the project."""
    return domain or project


@app.command()
def plan(ctx: typer.Context) -> None:
    """Plan the site's infrastructure and write the plan comment."""

    def body(run: Run) -> None:
        if run.project.kind == "databricks":
            _databricks_deployment(run, role="plan", live=True).plan()
            return
        _preflight(run, "plan", prefix="")
        exit_code = stack.PLAN_ERROR
        plan_text = ""
        refused: str | None = None

        def tf(terraform: stack.Terraform) -> None:
            nonlocal exit_code, plan_text, refused
            with phase("init"):
                terraform.init()
            # The plan role cannot change state, so a release waits for the apply.
            # One listing serves both checks: a dropped bot's records, and datasets.
            state = terraform.state_list() if run.project.has_components else []
            # Only a project without a bot or without records can have dropped them.
            dropped = (
                run.project.has_components
                and not _keeps_records(run.project)
                and _dropped_records(run.project, state)
            )
            if dropped:
                exit_code = stack.PLAN_CHANGES
                plan_text = DROPPED_RECORDS_PLAN.format(
                    project=run.project.project, bucket=run.project.records_bucket
                )
                run.logger.warning("%s", plan_text.strip())
                return
            datasets = _dropped_datasets(run.project, state)
            if datasets:
                refused = _dataset_refusal(run, datasets)
                if refused:
                    exit_code = stack.PLAN_ERROR
                    plan_text = f"Not planned: {refused}.\n"
                else:
                    exit_code = stack.PLAN_CHANGES
                    plan_text = DROPPED_DATASETS_PLAN.format(
                        project=run.project.project,
                        buckets=", ".join(run.project.dataset_bucket(n) for n in datasets),
                    )
                run.logger.warning("%s", plan_text.strip())
                return
            with phase("plan"):
                result = terraform.plan(detailed_exitcode=True)
                exit_code, plan_text = result.returncode, result.output

        handshakes = _project_access(run)
        try:
            _with_terraform(run, tf, handshakes)
        finally:
            (run.artifacts / "plan.txt").write_text(plan_text)
            comment = report.plan_comment(
                exit_code,
                plan_text,
                PLAN_COMMENT_MAX_BYTES,
                plan_subject(run.project.project, run.settings, run.project.config.domain),
                github.provenance(tool_version()),
                # The workflow that applies every bot-stack project, research too.
                applied_by="Bot apply" if run.project.has_components else None,
                brand=run.settings.brand,
            )
            (run.artifacts / "plan-comment.md").write_text(comment)
            github.write_output("result", report.plan_result_name(exit_code))
            github.write_output("changes", "true" if exit_code == stack.PLAN_CHANGES else "false")
        github.append_summary(
            report.run_summary(
                f"Terraform plan: {report.plan_result_name(exit_code)}",
                {"project": run.project.project, "tool": tool_version()},
            )
        )
        if refused:
            raise PreflightError(refused)

    _command(body)(ctx)


@preview_app.command("deploy")
def preview_deploy(
    ctx: typer.Context,
    pr: Annotated[int, typer.Option("--pr", min=1, help="Pull request number.")],
    dist: Annotated[Path | None, typer.Option("--dist", help="Built site directory.")] = None,
) -> None:
    """Publish a built site to previews/pr-<n>/."""

    def body(run: Run) -> None:
        site = run.site
        if not site.config.preview.enabled:
            raise PreflightError("previews are disabled for this site (preview.enabled: false)")
        prefix = site.preview_prefix(pr)
        path = _dist_path(run, dist)
        _preflight(run, "preview", prefix=prefix)
        session = boto3.session.Session(region_name=site.region)
        with phase("sync"):
            result = _sync_to(run, session, prefix, path, run.settings.sync.preview_cache_control)
        url = site.preview_url(pr)
        (run.artifacts / "preview-comment.md").write_text(
            report.preview_comment(
                url, pr, site.domain, github.provenance(tool_version()), brand=run.settings.brand
            )
        )
        github.write_output("preview_url", url)
        github.append_summary(report.sync_summary(f"Preview for #{pr}", url, result, None))
        run.logger.info("preview: %s", url)

    _command(body)(ctx)


@preview_app.command("remove")
def preview_remove(
    ctx: typer.Context,
    pr: Annotated[int, typer.Option("--pr", min=1, help="Pull request number.")],
) -> None:
    """Delete previews/pr-<n>/. Idempotent."""

    def body(run: Run) -> None:
        site = run.site
        prefix = site.preview_prefix(pr)
        _preflight(run, "preview", prefix=prefix)
        session = boto3.session.Session(region_name=site.region)
        with phase("remove"):
            count = sync.delete_prefix(session.client("s3"), site.bucket, prefix, run.logger)
        (run.artifacts / "preview-comment.md").write_text(
            report.preview_removed_comment(
                pr, site.domain, github.provenance(tool_version()), brand=run.settings.brand
            )
        )
        github.append_summary(
            report.run_summary(f"Preview for #{pr} removed", {"objects deleted": str(count)})
        )

    _command(body)(ctx)


@report_app.command("plan-comment")
def report_plan_comment(
    ctx: typer.Context,
    exit_code: Annotated[
        int, typer.Option("--exit-code", help="Exit code of `terraform plan -detailed-exitcode`.")
    ],
    plan: Annotated[
        Path, typer.Option("--plan", help="The saved `terraform plan -no-color` output.")
    ],
    subject: Annotated[str, typer.Option("--subject", help="What was planned, for the title.")],
    out: Annotated[
        Path | None, typer.Option("--out", help="Where to write (default: the artifacts dir).")
    ] = None,
) -> None:
    """Render the plan comment from a saved plan log. This repository's own CI uses it."""

    def body(run: Run) -> None:
        comment = report.plan_comment(
            exit_code,
            plan.read_text(),
            PLAN_COMMENT_MAX_BYTES,
            subject,
            github.provenance(tool_version()),
            brand=run.settings.brand,
        )
        target = out or run.artifacts / "plan-comment.md"
        target.write_text(comment)
        run.logger.info("wrote %s (%s)", target, report.plan_result_name(exit_code))

    _command(body)(ctx)


def _apply(run: Run, terraform: stack.Terraform, init: bool = True) -> dict[str, object]:
    if init:
        with phase("init"):
            terraform.init()
    with phase("plan"):
        planfile = Path(terraform.workdir or ".") / "tfplan"
        terraform.plan(out=planfile)
    with phase("apply"):
        terraform.apply(planfile)
    outputs = terraform.outputs()
    (run.artifacts / "outputs.json").write_text(
        json.dumps(outputs, indent=2, sort_keys=True) + "\n"
    )
    return outputs


def _publish(run: Run, outputs: dict[str, object], environment: str, dist: Path) -> None:
    site = run.site
    prefix = PROD_PREFIX if environment == "prod" else DEV_PREFIX
    distribution_key = f"{environment}_distribution_id"
    distribution_id = outputs.get(distribution_key)
    if not distribution_id:
        raise PreflightError(
            f"the stack has no {environment} distribution (output {distribution_key})"
        )
    session = boto3.session.Session(region_name=site.region)
    with phase("sync"):
        result = _sync_to(run, session, prefix, dist, run.settings.sync.cache_control)
    with phase("invalidate"):
        invalidation = aws.invalidate_distribution(
            session.client("cloudfront"),
            str(distribution_id),
            reference=f"jaws-{github.head_sha() or 'local'}-{environment}",
        )
        run.logger.info("invalidation %s created on %s", invalidation, distribution_id)
    url = str(
        outputs.get(f"{environment}_url")
        or (site.prod_url if environment == "prod" else site.dev_url)
    )
    github.write_output(f"{environment}_url", url)
    github.append_summary(
        report.sync_summary(f"Published {environment}", url, result, invalidation)
    )


@app.command()
def apply(ctx: typer.Context) -> None:
    """Apply the site's infrastructure and write outputs.json."""

    def body(run: Run) -> None:
        if run.project.kind == "databricks":
            _databricks_deployment(run, role="apply", live=True).apply()
            return
        _preflight(run, "apply", prefix="")

        def tf(terraform: stack.Terraform) -> None:
            with phase("init"):
                terraform.init()
            if run.project.has_components:
                # One listing serves both: a dropped bot's records, and datasets.
                state = terraform.state_list()
                # Only a project without a bot or without records can have dropped them.
                if not _keeps_records(run.project):
                    _prepare_dropped_bot(run, terraform, state)
                _release_dropped_datasets(run, terraform, state)
            outputs = _apply(run, terraform, init=False)
            github.append_summary(
                report.run_summary(
                    "Terraform apply",
                    {"project": run.project.project, "outputs": ", ".join(sorted(outputs))},
                )
            )

        _with_terraform(run, tf, _project_access(run))

    _command(body)(ctx)


@app.command()
def publish(
    ctx: typer.Context,
    dist: Annotated[Path | None, typer.Option("--dist", help="Built site directory.")] = None,
    environment: Annotated[str, typer.Option("--environment", help="prod or dev.")] = "prod",
) -> None:
    """Sync a built site to prod/ (or dev/) and invalidate its distribution."""

    def body(run: Run) -> None:
        if environment not in ("prod", "dev"):
            raise PreflightError("--environment must be prod or dev")
        prefix = PROD_PREFIX if environment == "prod" else DEV_PREFIX
        path = _dist_path(run, dist)
        _preflight(run, "apply", prefix=prefix)

        def tf(terraform: stack.Terraform) -> None:
            with phase("init"):
                terraform.init()
            outputs = terraform.outputs()
            _publish(run, outputs, environment, path)

        _with_terraform(run, tf)

    _command(body)(ctx)


@app.command()
def release(
    ctx: typer.Context,
    dist: Annotated[Path | None, typer.Option("--dist", help="Built site directory.")] = None,
) -> None:
    """`apply`, then `publish --environment prod`."""

    def body(run: Run) -> None:
        path = _dist_path(run, dist)
        _preflight(run, "apply", prefix=PROD_PREFIX)

        def tf(terraform: stack.Terraform) -> None:
            outputs = _apply(run, terraform)
            _publish(run, outputs, "prod", path)

        _with_terraform(run, tf)

    _command(body)(ctx)


def _destroy_warning(project: Project) -> str:
    """What `destroy` does to this project, for the refusal without --yes."""
    if project.kind == "bot":
        deleted = "its instance, VPC and image repository are deleted"
    elif project.task_runner is not None:
        deleted = "its task launch templates, instance roles, logs and VPC are deleted"
    else:
        deleted = "Terraform stops managing it"
    return f"{deleted}; its buckets and their data are kept"


def _destroy_summary(project: Project, released: list[str]) -> str:
    """What is left after `destroy`. `released` are the buckets it let go of here."""
    kept = [f"the bucket {bucket} (no longer managed by Terraform)" for bucket in released]
    if project.kind == "bot":
        kept = [
            f"the records bucket {project.records_bucket} (no longer managed by Terraform)",
            *kept,
            "the secret parameters, which Terraform never owned",
        ]
    return f"destroyed {project.project}" + (f"; kept: {'; '.join(kept)}" if kept else "")


def _image_tags(session: boto3.session.Session, project: Project) -> set[str]:
    """The tags that would stop a destroy. Only a bot has an image repository."""
    if project.kind != "bot":
        return set()
    try:
        return image.present_tags(session.client("ecr"), project.image_repository)
    except RunError:
        return set()  # no repository (never applied, or already destroyed)


@app.command()
def destroy(
    ctx: typer.Context,
    yes: Annotated[bool, typer.Option("--yes", help="Confirm: destroy the stack.")] = False,
) -> None:
    """Destroy a project's stacks. A bot or research project keeps its buckets and
    secrets; a Databricks project loses both its buckets and their data, and the
    full deletion list is printed first. Not for sites."""

    def body(run: Run) -> None:
        project = run.project
        if project.kind == "site" or not project.has_components:
            raise PreflightError("destroy is not supported for sites")
        if project.kind == "databricks":
            _destroy_databricks(run, project, yes)
            return
        if not yes:
            raise PreflightError(
                f"pass --yes to destroy {project.project}: {_destroy_warning(project)}"
            )
        _preflight(run, "apply", prefix=None)
        session = boto3.session.Session(region_name=project.region)
        tags = _image_tags(session, project)
        running = tasks.running_tasks(session.client("ec2"), project.project)
        if running:
            ids = ", ".join(t.id for t in running)
            raise PreflightError(
                f"task instances are running ({ids}); destroying would remove their network "
                "and role under them. Wait for them, or stop them with `task terminate --all` "
                "(as the task role, or with admin credentials outside CI)"
            )
        if tags:
            raise PreflightError(
                f"{project.image_repository} still holds {len(tags)} image tag(s); the repository "
                "refuses deletion while it has images. Delete them first with admin credentials: "
                f"aws ecr batch-delete-image --repository-name {project.image_repository} "
                '--image-ids "$(aws ecr list-images --repository-name '
                f'{project.image_repository} --query imageIds --output json)"'
            )

        released: list[str] = []

        def tf(terraform: stack.Terraform) -> None:
            with phase("init"):
                terraform.init()
            state = terraform.state_list()
            # The records bucket has prevent_destroy, which would reject the whole
            # plan. Releasing it from state keeps the bucket and its games.
            if any(a.startswith("module.records") for a in state):
                with phase("keep records"):
                    terraform.state_rm("module.records")
                    run.logger.info(
                        "released %s from Terraform state; the bucket and its games are kept",
                        project.records_bucket,
                    )
            # The task results bucket too; it expires its own contents.
            if any(a.startswith("module.task_results") for a in state):
                with phase("keep task results"):
                    terraform.state_rm("module.task_results")
                    run.logger.info(
                        "released %s from Terraform state; it expires its contents on its own",
                        project.task_bucket,
                    )
                    released.append(project.task_bucket)
            # Datasets too, but only their buckets: the IAM grants sit on the task
            # roles, so released grants would block deleting those roles.
            dataset_addresses = stack.dataset_bucket_addresses(state)
            if dataset_addresses:
                with phase("keep datasets"):
                    for address in dataset_addresses:
                        terraform.state_rm(address)
                    for name in stack.dataset_names(dataset_addresses):
                        bucket = project.dataset_bucket(name)
                        run.logger.info(
                            "released %s from Terraform state; the bucket and its data are kept",
                            bucket,
                        )
                        released.append(bucket)
            with phase("destroy"):
                terraform.destroy()

        _with_terraform(run, tf)
        run.logger.info("%s", _destroy_summary(project, released))

    _command(body)(ctx)


@app.command()
def outputs(ctx: typer.Context) -> None:
    """Print the stack's outputs as JSON (both stacks' for a Databricks project)."""

    def body(run: Run) -> None:
        if run.project.kind == "databricks":
            merged = _databricks_deployment(run, role="plan", live=False).outputs()
            print(json.dumps(merged, indent=2, sort_keys=True))
            return
        _preflight(run, "plan", prefix=None)

        def tf(terraform: stack.Terraform) -> None:
            with phase("init"):
                terraform.init()
            print(json.dumps(terraform.outputs(), indent=2, sort_keys=True))

        _with_terraform(run, tf)

    _command(body)(ctx)


# -- mirror projects ----------------------------------------------------------

#: The plan comment `mirror-plan.yml` posts, under the artifacts directory.
MIRROR_COMMENT = "mirror-plan-comment.md"


def _mirror_client(run: Run, role: mirrors.MirrorRole) -> S3Client:
    """An S3 client for the mirror's bucket, once the credentials are the role the
    command expects: a pull request plans, and only the main branch syncs."""
    mirror = run.mirror
    with phase("preflight"):
        session = boto3.session.Session(region_name=mirror.region)
        aws.check_role(
            session.client("sts"),
            mirror.role_name(role),
            run.logger,
            account_id=run.settings.aws.account_id,
        )
        run.logger.info("mirror %s: bucket %s", mirror.project, mirror.bucket)
    return session.client("s3")


def _mirror_plan(run: Run, client: S3Client) -> mirrors.MirrorPlan:
    """The files under the declared folders of the working directory, which the
    workflow checked out, against a listing of the bucket."""
    mirror = run.mirror
    with phase("plan"):
        # The folders are the repository's: beside the project file, wherever the run is.
        local = mirrors.scan(run.site_file.resolve().parent, mirror.paths)
        try:
            remote = sync.list_remote(client, mirror.bucket, "")
        except Exception as exc:  # boto3 raises several ClientError subclasses
            raise PreflightError(f"cannot list s3://{mirror.bucket}/: {exc}") from exc
        planned = mirrors.plan(local, remote)
        run.logger.info(
            "mirror plan for s3://%s: %d to add, %d to change, %d to remove, %d unchanged",
            mirror.bucket,
            len(planned.add),
            len(planned.change),
            len(planned.remove),
            len(planned.unchanged),
        )
    return planned


def _mirror_subject(run: Run) -> str:
    """What a failed plan's comment is about when the file is no valid mirror's."""
    try:
        return load_site_config(run.site_file).project
    except SitesError:
        return "mirror"


def _mirror_outputs(planned: mirrors.MirrorPlan | None) -> str:
    result = "failed" if planned is None else "changes" if planned.changes else "no-changes"
    github.write_output("result", result)
    github.write_output("changes", "true" if result == "changes" else "false")
    return result


@mirror_app.command("plan")
def mirror_plan(ctx: typer.Context) -> None:
    """List what a sync would add, change and remove, and write the plan comment."""

    def body(run: Run) -> None:
        mirror: Mirror | None = None
        planned: mirrors.MirrorPlan | None = None
        error: str | None = None
        try:
            mirror = run.mirror
            planned = _mirror_plan(run, _mirror_client(run, "plan"))
        except SitesError as exc:
            error = str(exc)
            raise
        except Exception as exc:
            error = f"{type(exc).__name__}: {exc}"
            raise
        finally:
            # Always: a run that fails with no comment leaves an earlier run's
            # "no changes" beside a red check. A file that could not be read has no
            # bucket to speak of, so the comment then says nothing of one.
            comment = report.mirror_plan_comment(
                planned,
                mirror.bucket if mirror else "",
                mirror.project if mirror else _mirror_subject(run),
                mirror.retention if mirror else None,
                PLAN_COMMENT_MAX_BYTES,
                github.provenance(tool_version()),
                brand=run.settings.brand,
                error=error,
            )
            (run.artifacts / MIRROR_COMMENT).write_text(comment)
            result = _mirror_outputs(planned)
        assert mirror is not None  # the try raised otherwise
        github.append_summary(
            report.run_summary(
                f"Mirror plan: {result}",
                {"project": mirror.project, "bucket": mirror.bucket, "tool": tool_version()},
            )
        )

    _command(body)(ctx)


@mirror_app.command("sync")
def mirror_sync(ctx: typer.Context) -> None:
    """Make the bucket's current objects equal the declared folders: upload what was
    added or changed, then remove what the repository no longer has."""

    def body(run: Run) -> None:
        mirror = run.mirror
        client = _mirror_client(run, "sync")
        planned = _mirror_plan(run, client)
        commit = github.head_sha()
        with phase("sync"):
            result = mirrors.execute(client, mirror.bucket, planned, commit, run.logger)
        _mirror_outputs(planned)
        github.append_summary(report.mirror_sync_summary(mirror.bucket, planned, result, commit))

    _command(body)(ctx)


# -- private sites ----------------------------------------------------------------


@private_site_app.command("deploy")
def private_site_deploy(
    ctx: typer.Context,
    dist: Annotated[Path, typer.Argument(help="The built site: the folder holding index.html.")],
) -> None:
    """Make the site's prod/ equal the built site: upload what changed, HTML last, then
    remove what is gone, and invalidate the paths that changed.

    A failed invalidation fails the run after the uploads and removals, which stand.
    A re-run finds nothing to change, so it invalidates nothing. Recover in one of
    three ways: wait out the cache; push again with the affected files actually
    changed; or have an administrator run, for the site's distribution:

    \b
    aws cloudfront create-invalidation --distribution-id <id> --paths "/*"
    """

    def body(run: Run) -> None:
        site = run.private_site
        with phase("preflight"):
            session = boto3.session.Session(region_name=site.region)
            aws.check_role(
                session.client("sts"),
                site.sync_role,
                run.logger,
                account_id=run.settings.aws.account_id,
            )
            cloudfront = session.client("cloudfront")
            distribution_id = private_sites.find_distribution(cloudfront, site.domain)
            run.logger.info(
                "private site %s: bucket %s, distribution %s for %s",
                site.project,
                site.bucket,
                distribution_id,
                site.domain,
            )
        with phase("plan"):
            local = private_sites.scan(dist, site.sync_settings)
            client = session.client("s3")
            # The role may list under prod/ only.
            try:
                remote = sync.list_remote(client, site.bucket, PROD_PREFIX)
            except Exception as exc:  # boto3 raises several ClientError subclasses
                raise PreflightError(
                    f"cannot list s3://{site.bucket}/{PROD_PREFIX}: {exc}"
                ) from exc
            planned = sync.plan_sync(PROD_PREFIX, local, remote)
            run.logger.info(
                "sync plan for s3://%s/%s: %d to upload, %d unchanged, %d to delete",
                site.bucket,
                PROD_PREFIX,
                len(planned.upload),
                len(planned.skip),
                len(planned.delete),
            )
        with phase("sync"):
            result = sync.execute_sync(client, site.bucket, planned, run.logger)
        invalidation: str | None = None
        paths = private_sites.invalidation_paths(planned, run.logger)
        if paths:
            with phase("invalidate"):
                try:
                    invalidation = aws.invalidate_distribution(
                        cloudfront,
                        distribution_id,
                        # Never reused: CloudFront refuses a reference it has seen with
                        # other paths.
                        reference=f"jaws-{github.head_sha() or 'local'}-{int(_now().timestamp())}",
                        paths=paths,
                    )
                except (RunError, BotoCoreError) as exc:
                    raise RunError(
                        f"{exc}. The files are deployed, but CloudFront may serve its old "
                        f"copies of {', '.join(paths)} until their cache time ends. A re-run "
                        "finds nothing to change, so it invalidates nothing. Recover in one "
                        "of three ways: wait out the cache; push again with the affected "
                        "files actually changed; or have an administrator run aws cloudfront "
                        f"create-invalidation --distribution-id {distribution_id} "
                        '--paths "/*"'
                    ) from exc
                run.logger.info(
                    "invalidation %s created on %s for %d paths",
                    invalidation,
                    distribution_id,
                    len(paths),
                )
        else:
            run.logger.info("nothing changed: no invalidation")
        github.append_summary(report.sync_summary("Deployed", site.url, result, invalidation))

    _command(body)(ctx)


def _databricks_state(settings: Settings) -> str:
    """`ready`, `awaiting-host` or `disabled`: whether Databricks has anything to reconcile."""
    dbx = settings.databricks
    if dbx is None or not dbx.enabled:
        return "disabled"
    return "ready" if dbx.shared_host_url else "awaiting-host"


@config_app.command("env")
def config_env(
    ctx: typer.Context,
    databricks: Annotated[
        bool,
        typer.Option(
            "--databricks",
            help="Also print `databricks=ready|awaiting-host|disabled` (the Data access "
            "workflow's gate).",
        ),
    ] = False,
    monitoring: Annotated[
        bool,
        typer.Option(
            "--monitoring",
            help="Also print `monitoring=configured|absent` (the monitoring stack's plan and "
            "apply gate: without config/monitoring.yaml's section it has no roles).",
        ),
    ] = False,
    email: Annotated[
        bool,
        typer.Option(
            "--email",
            help="Also print `email=configured|absent` (the email plan and apply gate: "
            "without config/email.yaml's section there are no email roles).",
        ),
    ] = False,
    brand: Annotated[
        bool,
        typer.Option(
            "--brand",
            help="Also print `check_prefix=<brand.check_prefix>`, the first word of the "
            "workflows' job names. The site workflows take it as their `check-prefix` input, "
            "and `jaws platform check` holds each hub caller's to it.",
        ),
    ] = False,
    platform: Annotated[
        bool,
        typer.Option(
            "--platform",
            help="Also print `platform_image=<the hub's image repository>` and "
            "`platform_repository=<the hub's repository>`, for the hub's workflows.",
        ),
    ] = False,
) -> None:
    """Print the account's values as `key=value` lines, for a workflow to append
    to GITHUB_OUTPUT: every workflow builds its role ARNs and state bucket from these,
    and nowhere else."""
    settings = ctx.obj.settings
    lines = [
        ("account_id", settings.aws.account_id),
        ("name_root", settings.context.name_root),
        ("state_bucket", settings.state.bucket),
    ]
    if databricks:
        lines.append(("databricks", _databricks_state(settings)))
    if monitoring:
        lines.append(("monitoring", "absent" if settings.monitoring is None else "configured"))
    if email:
        lines.append(("email", "absent" if settings.email is None else "configured"))
    if brand:
        lines.append(("check_prefix", settings.brand.check_prefix))
    if platform:
        hub = settings.platform.hub
        if hub is None:
            print(
                "platform.hub is not set (config/platform.yaml): "
                "a hub's workflows push and run its image",
                file=sys.stderr,
            )
            raise typer.Exit(2)
        lines.append(("platform_image", hub.image))
        lines.append(("platform_repository", hub.repository))
    for key, value in lines:
        print(f"{key}={value}")


PROJECT_TYPES = ("site", "bot", "research", "databricks", "mirror", "private-site")


@config_app.command("projects")
def config_projects(
    ctx: typer.Context,
    types: Annotated[
        list[str],
        typer.Argument(
            help="Project types to list: site, bot, research, databricks, mirror or private-site."
        ),
    ],
) -> None:
    """Print the onboarded projects of the given types as one line of compact JSON,
    `[{"project", "repository", "type"}]` in the registry's order: the matrices
    and lookups of the workflows."""
    settings = ctx.obj.settings
    for project_type in types:
        if project_type not in PROJECT_TYPES:
            print(
                f"unknown project type: {project_type} "
                "(site, bot, research, databricks, mirror or private-site)",
                file=sys.stderr,
            )
            raise typer.Exit(2)
    listed = [
        {"project": key, "repository": settings.repository(key), "type": project.type}
        for key, project in settings.projects.items()
        if project.type in types
    ]
    print(json.dumps(listed, separators=(",", ":")))


@config_app.command("show")
def config_show(ctx: typer.Context) -> None:
    """Print the effective tool configuration as JSON."""
    run: Run = ctx.obj
    print(json.dumps(run.settings.model_dump(mode="json", by_alias=True), indent=2, sort_keys=True))


# -- dataset access ------------------------------------------------------------------


@access_app.command("render")
def access_render(
    ctx: typer.Context,
    out: Annotated[
        Path,
        typer.Option("--out", help="Directory for terraform.tfvars.json and access-summary.md."),
    ],
    base_registry: Annotated[
        Path | None,
        typer.Option(
            "--base-registry",
            help="The base branch's datasets/: a dataset it onboards that this branch drops "
            "must have no half of a handshake left.",
        ),
    ] = None,
) -> None:
    """Render data-access/'s variables and a summary from datasets/ and every project's file.

    Reads every Databricks workspace project's file (config/projects.yaml projects with a
    databricks entry) and every onboarded dataset's owner's. One that cannot be
    read, or an offboarding that leaves a half of a handshake, writes nothing.
    """

    def body(run: Run) -> None:
        tfvars, summary = access.render_access(
            run.settings, access.infra_root(), base_registry, run.logger
        )
        out.mkdir(parents=True, exist_ok=True)
        (out / "terraform.tfvars.json").write_text(
            json.dumps(tfvars, indent=2, sort_keys=True) + "\n"
        )
        (out / "access-summary.md").write_text(summary)
        run.logger.info("wrote the variables and the summary into %s", out)

    _command(body)(ctx)


# -- bot and research projects -------------------------------------------------------


def _refuse_databricks(project: Project, commands: str) -> None:
    if project.kind == "databricks":
        raise ConfigError(
            f"{project.project} is a databricks project; {commands} work on "
            "bot and research projects (a Databricks project uses validate, plan, apply, "
            "destroy, outputs and the databricks commands)"
        )


def _bot_project(run: Run) -> Project:
    project = run.project
    _refuse_databricks(project, "the bot commands")
    if project.kind != "bot":
        raise PreflightError(
            f"{project.project} is a {project.kind} project; the bot commands work on bot projects"
        )
    return project


def _component_project(run: Run) -> Project:
    """A bot or research project, for the commands they share (the task commands).
    A site or a Databricks project is refused."""
    project = run.project
    _refuse_databricks(project, "the task commands")
    if not project.has_components:
        raise PreflightError(
            f"{project.project} is a site; this command works on bot and research projects"
        )
    return project


def _cleanup_project(run: Run) -> Project:
    """`_component_project` without the central guardrails, for the commands that
    only find and stop instances: a guardrail change must not strand one. Every
    other load error still applies. `destroy` keeps the check."""
    run.check_guardrails = False
    return _component_project(run)


def _project_session(run: Run, roles: list[Role] | None) -> boto3.session.Session:
    """A session in the project's region, after checking the role when `roles` is given."""
    project = _component_project(run)
    session = boto3.session.Session(region_name=project.region)
    with phase("preflight"):
        if roles is None:
            account, arn = aws.caller_identity(session.client("sts"))
            aws.check_account(account, run.settings.aws.account_id, arn)
            run.logger.info("running as %s", arn)
        else:
            aws.check_any_role(
                session.client("sts"),
                [project.role_name(r) for r in roles],
                run.logger,
                account_id=run.settings.aws.account_id,
            )
    return session


def _secret_parameter(project: Project, name: str) -> str:
    try:
        return project.secret_parameters[name]
    except KeyError:
        declared = ", ".join(sorted(project.bot.secrets))
        raise ConfigError(
            f"{name} is not a declared secret; the project declares {declared}"
        ) from None


@secrets_app.command("set")
def secrets_set(
    ctx: typer.Context,
    name: Annotated[
        str, typer.Argument(help="Secret name from lichess-bot.secrets, e.g. LICHESS_TOKEN.")
    ],
) -> None:
    """Prompt for a secret (no echo) and write it as a SecureString. Run from the owner's shell."""

    def body(run: Run) -> None:
        project = _bot_project(run)
        parameter = _secret_parameter(project, name)
        session = _project_session(run, roles=None)
        value = typer.prompt(f"{name}", hide_input=True)
        if not value.strip():
            raise PreflightError(f"{name} must not be empty")
        botlib.put_secret(session.client("ssm"), parameter, value.strip())
        run.logger.info(
            "wrote %s to %s; a running bot picks it up with `bot deploy --restart`", name, parameter
        )

    _command(body)(ctx)


@secrets_app.command("check")
def secrets_check(
    ctx: typer.Context,
    name: Annotated[str, typer.Argument(help="Secret name from lichess-bot.secrets.")],
) -> None:
    """Exit 0 if the secret exists, 3 if not. Never reads its value."""

    def body(run: Run) -> None:
        project = _bot_project(run)
        parameter = _secret_parameter(project, name)
        session = _project_session(run, roles=None)
        if not botlib.secret_exists(session.client("ssm"), parameter):
            raise PreflightError(f"{name} ({parameter}) is not set")
        run.logger.info("%s (%s) is set", name, parameter)

    _command(body)(ctx)


@bot_app.command("status")
def bot_status(ctx: typer.Context) -> None:
    """The instance, desired and running versions, rollout status and last records sync."""

    def body(run: Run) -> None:
        project = _bot_project(run)
        session = _project_session(run, roles=["plan", "release"])
        print(botlib.render_status(botlib.status(session, project)))

    _command(body)(ctx)


@bot_app.command("start")
def bot_start(ctx: typer.Context) -> None:
    """Start the stopped bot instance and wait until the bot is up. With running
    hours it then runs until `bot stop` or the next scheduled drain."""

    def body(run: Run) -> None:
        project = _bot_project(run)
        session = _project_session(run, roles=["release"])
        with phase("start"):
            status = botlib.start_instance(
                session.client("ec2"), session.client("ssm"), project, run.logger
            )
        if project.bot.schedule is not None and status != "already running":
            run.logger.info(
                "it runs until `bot stop` or the next scheduled drain (%s)",
                project.bot.schedule.describe(),
            )
        if status.startswith("failed:"):
            raise RunError(f"the bot started but its reconcile failed: {status}")

    _command(body)(ctx)


@bot_app.command("stop")
def bot_stop(
    ctx: typer.Context,
    wait: Annotated[
        bool, typer.Option("--wait", help="Wait until the instance has stopped.")
    ] = False,
) -> None:
    """Stop the bot gracefully, as its scheduled drain does: it finishes the game
    in progress, ships its records and powers off. It stays stopped until
    `bot start` or the next scheduled start."""

    def body(run: Run) -> None:
        project = _bot_project(run)
        session = _project_session(run, roles=["release"])
        with phase("stop"):
            botlib.drain_instance(
                session.client("ec2"), session.client("ssm"), project, run.logger, wait=wait
            )

    _command(body)(ctx)


@bot_app.command("logs")
def bot_logs(
    ctx: typer.Context,
    since: Annotated[str, typer.Option("--since", help="How far back, e.g. 10m, 2h.")] = "10m",
    follow: Annotated[
        bool, typer.Option("--follow", "-f", help="Keep printing new events.")
    ] = False,
) -> None:
    """Print the bot container's CloudWatch logs."""

    def body(run: Run) -> None:
        project = _bot_project(run)
        try:
            seconds = parse_duration(since)
        except ValueError as exc:
            raise ConfigError(f"--since: {exc}") from exc
        session = _project_session(run, roles=["plan"])
        for line in botlib.tail_logs(
            session.client("logs"), project.log_group, seconds, follow, run.logger
        ):
            print(line, flush=True)

    _command(body)(ctx)


# -- images and rollouts ------------------------------------------------------------


def _version(value: str | None) -> str | None:
    if value is not None and not releases.RELEASE_TAG.match(value):
        raise typer.BadParameter("must be a release tag like v1.2.3")
    return value


VersionOption = Annotated[
    str | None,
    typer.Option(
        "--version",
        help="Engine release tag, e.g. v0.14.0. Required, unless the bot is pinned "
        "(lichess-bot.track: pinned), where it defaults to the pin.",
        callback=_version,
    ),
]


def _release_version(project: Project, requested: str | None) -> str:
    """The engine release a command works on: `--version`, or a pinned bot's pin.
    A pinned bot refuses any other release: the pin in the project file decides."""
    pinned = project.pinned_version
    if pinned is None:
        if requested is None:
            raise PreflightError("--version is required: the release tag, e.g. v0.14.0")
        return requested
    if requested is not None and requested != pinned:
        raise PreflightError(
            f"{project.project} is pinned to {pinned} (container-image.artifact.version); "
            f"change the pin in the project file to ship {requested}"
        )
    return pinned


def _image_tag(run: Run, project: Project, version: str) -> str:
    # Paths in the project file (lichess/config.yml, dockerfile) are relative to
    # the file's own directory, wherever the command runs from.
    return image.image_tag(project, version, run.site_file.resolve().parent)


def _build(run: Run, project: Project, version: str) -> str:
    """Download, verify, extract, build and smoke-test release `version`; returns
    the local image name."""
    tag = _image_tag(run, project, version)
    work = run.artifacts / "build" / tag
    with phase("release"):
        found = releases.list_releases(project.release_repository)
        releases.find(found, version)  # a published vX.Y.Z release, not a draft or prerelease
        asset, checksum = releases.asset_names(project.image, version)
        release = releases.wait_for_assets(
            project.release_repository,
            version,
            (asset, checksum),
            run.settings.bot.asset_wait_seconds,
            run.logger,
        )
        archive = releases.download(releases.asset_url(release, asset), work / "download" / asset)
        check = releases.download(
            releases.asset_url(release, checksum), work / "download" / checksum
        )
        digest = releases.verify_sha256(archive, check)
        run.logger.info("%s: sha256 %s verified", asset, digest)
        binary = releases.extract_binary(archive, project.image.artifact.binary, work / "engine")
    with phase("build"):
        # Paths in the project file (lichess/config.yml, dockerfile) are relative to
        # the file's own directory, wherever the command runs from.
        consumer_root = run.site_file.resolve().parent
        context = image.prepare_context(project, tag, binary, work / "context", consumer_root)
        name = image.build(
            context,
            project,
            tag,
            run.logger,
            engine_version=version,
            label_namespace=image.label_namespace(run.settings.dns.zone),
        )
    with phase("smoke test"):
        nodes = image.smoke_test(name, project, run.logger)
    record = {"tag": tag, "version": version, "image": name, "sha256": digest, "nodes": nodes}
    (run.artifacts / "build.json").write_text(json.dumps(record, indent=2) + "\n")
    github.append_summary(
        report.run_summary(
            f"Built {name}",
            {
                "release": f"{project.release_repository} {version}",
                "release asset": asset,
                "sha256": digest,
                "bench nodes (depth 6)": nodes,
            },
        )
    )
    return name


def _push(run: Run, project: Project, session: boto3.session.Session, tag: str) -> str:
    ecr = session.client("ecr")
    if image.tag_exists(ecr, project.image_repository, tag):
        raise PreflightError(f"{project.image_repository}:{tag} already exists; tags are immutable")
    with phase("push"):
        registry = image.login(ecr, run.logger)
        return image.push(project, registry, tag, run.logger)


def _deploy(
    run: Run, project: Project, session: boto3.session.Session, tag: str, restart: bool
) -> None:
    ssm = session.client("ssm")
    if not image.tag_exists(session.client("ecr"), project.image_repository, tag):
        raise PreflightError(
            f"{project.image_repository}:{tag} is not in the repository; push it first"
        )
    instance = botlib.find_instance(session.client("ec2"), project.project)
    schedule = project.bot.schedule
    if instance is not None and instance.state in ("stopped", "stopping") and schedule is not None:
        # Outside its running hours. Run Command cannot reach a stopped
        # instance; the reconciler at its next boot converges to the desired
        # version, so setting it is the whole deploy.
        with phase("deploy"):
            botlib.put_parameter(ssm, project.parameter("desired-version"), tag)
        run.logger.info(
            "%s is %s outside its running hours (%s); %s is the desired version and runs "
            "at the next start (or `bot start`)",
            instance.id,
            instance.state,
            schedule.describe(),
            tag,
        )
        github.write_output("version", tag)
        github.append_summary(
            report.run_summary(
                f"{tag} set; it runs at the next start",
                {
                    "instance": f"{instance.id} ({instance.state})",
                    "running hours": schedule.describe(),
                },
            )
        )
        return
    # Not "pending": its SSM agent is not registered yet and would refuse the
    # command; a booting instance converges to the desired version on its own.
    if instance is None or instance.state != "running":
        raise PreflightError(
            f"no running instance tagged tag:Project={project.project}, "
            f"tag:Component={botlib.INSTANCE_COMPONENT}"
            + (f" ({instance.id} is {instance.state})" if instance else "")
            + ("; start it with `bot start`" if instance else "; run `apply` first")
        )
    before = botlib.get_parameters(ssm, [project.parameter("running-version")])[
        project.parameter("running-version")
    ]
    with phase("deploy"):
        botlib.put_parameter(ssm, project.parameter("desired-version"), tag)
        # Not finished until the reconciler writes ok or failed: a stale `ok`
        # from the previous run must never end this deploy early.
        botlib.put_parameter(ssm, project.parameter("status"), f"{rollout.PENDING}{tag}")
        command_id = rollout.send_reconcile(ssm, instance.id, restart=restart)
        run.logger.info(
            "asked %s to reconcile to %s; it waits for the game in progress", instance.id, tag
        )
        outcome = rollout.follow(ssm, command_id, instance.id, project, tag, run.logger)
    if outcome == "superseded":
        run.logger.info("%s was superseded by a newer deploy; that one is being shipped", tag)
        github.append_summary(
            report.run_summary(
                f"{tag} superseded", {"instance": instance.id, "previous": before or "nothing"}
            )
        )
        return
    run.logger.info("deployed %s (was %s)", tag, before or "nothing")
    github.write_output("version", tag)
    github.append_summary(
        report.run_summary(
            f"Deployed {tag}",
            {"instance": instance.id, "previous": before or "nothing", "now": tag},
        )
    )


@bot_app.command("build")
def bot_build(
    ctx: typer.Context,
    version: VersionOption = None,
    from_source: Annotated[
        bool, typer.Option("--from-source", help="Reserved: rebuild the engine from source.")
    ] = False,
) -> None:
    """Build the image for a release from its verified Linux asset; smoke-test it. Docker only."""

    def body(run: Run) -> None:
        project = _bot_project(run)
        if from_source:
            raise PreflightError(
                "--from-source is not implemented in v1; build from the release asset"
            )
        _build(run, project, _release_version(project, version))

    _command(body)(ctx)


@bot_app.command("push")
def bot_push(ctx: typer.Context, version: VersionOption = None) -> None:
    """Push a built image to ECR under its tag. Refuses an existing tag."""

    def body(run: Run) -> None:
        project = _bot_project(run)
        tag = _image_tag(run, project, _release_version(project, version))
        session = _project_session(run, roles=["release"])
        _push(run, project, session, tag)

    _command(body)(ctx)


@bot_app.command("deploy")
def bot_deploy(
    ctx: typer.Context,
    version: VersionOption = None,
    restart: Annotated[
        bool,
        typer.Option("--restart", help="Swap even if this version runs (e.g. a rotated secret)."),
    ] = False,
) -> None:
    """Roll the bot to a pushed version and follow the swap to its end."""

    def body(run: Run) -> None:
        project = _bot_project(run)
        tag = _image_tag(run, project, _release_version(project, version))
        session = _project_session(run, roles=["release"])
        _deploy(run, project, session, tag, restart)

    _command(body)(ctx)


@bot_app.command("reconcile")
def bot_reconcile(
    ctx: typer.Context,
    version: Annotated[
        str | None,
        typer.Option(
            "--version",
            help="Release tag; default: the newest release, or a pinned bot's pin.",
        ),
    ] = None,
    dry_run: Annotated[
        bool, typer.Option("--dry-run", help="Print the plan as JSON and change nothing.")
    ] = False,
) -> None:
    """Build and push the release if it is missing, then deploy it if it is the newest
    (or, for a pinned bot, the pin with the current config). Safe to repeat. The
    release workflow runs this."""

    def body(run: Run) -> None:
        project = _bot_project(run)
        if version is not None:
            _version(version)
        session = _project_session(run, roles=None if dry_run else ["release"])
        present = image.present_tags(session.client("ecr"), project.image_repository)
        running = botlib.get_parameters(
            session.client("ssm"), [project.parameter("running-version")]
        )[project.parameter("running-version")]
        if project.pinned_version is not None:
            pinned = _release_version(project, version)
            tag = _image_tag(run, project, pinned)
            plan = rollout.decide_pinned(pinned, tag, present, running)
        else:
            found = releases.list_releases(project.release_repository)
            plan = rollout.decide(version, found, present, running, project.bot.track)
        run.logger.info("plan: %s", plan.reason)
        if dry_run:
            print(json.dumps(plan.as_dict(), sort_keys=True))
            return
        if plan.build:
            _build(run, project, plan.version)
        if plan.push:
            _push(run, project, session, plan.tag)
        if plan.deploy:
            _deploy(run, project, session, plan.tag, restart=False)

    _command(body)(ctx)


# -- remote tasks -----------------------------------------------------------------


#: The lifetime guard counts from the task's start, after setup: sweep only
#: instances older than their lifetime plus this headroom.
SWEEP_SETUP_HOURS = 1


def _now() -> datetime:
    return datetime.now(UTC)


def _task_runner(project: Project) -> TaskRunner:
    runner = project.task_runner
    if runner is None:
        raise ConfigError(f"{project.project} has no task-runner component")
    return runner


def _run_records(run: Run, session: boto3.session.Session) -> run_records.RunRecords | None:
    """The task-run records' writer (run_records.py), or None without
    monitoring.cost: then no record is written, and nothing is said."""
    return run_records.RunRecords.from_settings(run.settings, session, run.logger)


def _default_run_id() -> str:
    run_id = os.environ.get("GITHUB_RUN_ID")
    if run_id:
        return f"{run_id}-{os.environ.get('GITHUB_RUN_ATTEMPT', '1')}"
    return _now().strftime("local-%Y%m%dT%H%M%SZ")


@task_app.command("run", context_settings={"allow_interspersed_args": False})
def task_run(
    ctx: typer.Context,
    script: Annotated[
        str, typer.Option("--script", help="Task script, relative to the repository root.")
    ],
    ref: Annotated[str, typer.Option("--ref", help="Commit SHA of the repository to run.")],
    args: Annotated[
        list[str] | None, typer.Argument(help="Arguments for the script, after --.")
    ] = None,
    profile_name: Annotated[
        str,
        typer.Option("--profile", help="The task profile: cpu, or one of task-runner.profiles."),
    ] = CPU_PROFILE,
    instance_type: Annotated[
        str | None, typer.Option("--instance-type", help="One of the profile's instance_types.")
    ] = None,
    max_hours: Annotated[
        int | None, typer.Option("--max-hours", help="Hard limit; at most the profile's max_hours.")
    ] = None,
    out: Annotated[Path, typer.Option("--out", help="Where the task's outputs are copied.")] = Path(
        "out"
    ),
    run_id: Annotated[
        str | None, typer.Option("--run-id", help="Default: GITHUB_RUN_ID-GITHUB_RUN_ATTEMPT.")
    ] = None,
    task_id: Annotated[str | None, typer.Option("--task-id", help="Default: GITHUB_JOB.")] = None,
    market: Annotated[
        str | None,
        typer.Option("--market", help="spot or on-demand; default the profile's market."),
    ] = None,
    max_price_fraction: Annotated[
        float | None,
        typer.Option(
            "--max-price-fraction",
            help="Spot price cap, a fraction of on demand; default from the project file.",
        ),
    ] = None,
    on_demand_fallback: Annotated[
        bool | None,
        typer.Option(
            "--on-demand-fallback/--no-on-demand-fallback",
            help="On demand at launch when spot has no capacity; default from the project file.",
        ),
    ] = None,
    pull_request: Annotated[
        str | None, typer.Option("--pull-request", help="Pull request number, for the tags.")
    ] = None,
    campaign: Annotated[
        str | None,
        typer.Option(
            "--campaign",
            help="The campaign this run belongs to (lowercase letters, digits and -, at most "
            "63): the Campaign tag on its instance and volume, and its run records.",
        ),
    ] = None,
) -> None:
    """Run one script on a fresh instance (spot by default) and exit with its code.

    The instance is terminated whatever happens. Exit codes: the task's own,
    1 for a runtime failure, 2 configuration, 3 preflight or no capacity, 75 spot
    interruption (never a result: re-run), 124 timed out, 130 cancelled.
    """

    def body(run: Run) -> None:
        # Until the task reports otherwise, any refusal reads as failed.
        github.write_output("outcome", "failed")
        github.write_output("interrupted-at", "")
        project = _component_project(run)
        runner = _task_runner(project)
        if profile_name not in runner.profile_names:
            known = ", ".join(runner.profile_names)
            raise ConfigError(f"--profile {profile_name} is not a task profile; use one of {known}")
        profile = runner.profile(profile_name)
        chosen = instance_type or profile.default_instance_type
        if chosen not in profile.instance_types:
            allowed = ", ".join(profile.instance_types)
            raise ConfigError(
                f"--instance-type {chosen} is not allowed in the {profile_name} profile; "
                f"use one of {allowed}"
            )
        hours = max_hours if max_hours is not None else profile.max_hours
        if not 1 <= hours <= profile.max_hours:
            raise ConfigError(
                f"--max-hours must be 1 to the {profile_name} profile's max_hours "
                f"({profile.max_hours})"
            )
        chosen_market = market or profile.market
        if chosen_market not in ("spot", "on-demand"):
            raise ConfigError(f"--market must be spot or on-demand, got {chosen_market}")
        fraction = profile.max_price_fraction if max_price_fraction is None else max_price_fraction
        if not 0 < fraction <= 1:
            raise ConfigError(f"--max-price-fraction must be above 0 and at most 1, got {fraction}")
        if pull_request is not None and not pull_request.isdigit():
            raise ConfigError(f"--pull-request must be a number, got {pull_request}")
        if campaign is not None and not tasks.CAMPAIGN.fullmatch(campaign):
            raise ConfigError(
                "--campaign must be lowercase letters, digits and -, at most 63 characters, "
                f"got {campaign!r}"
            )
        spec = tasks.TaskSpec(
            project=project,
            instance_type=chosen,
            max_hours=hours,
            run_id=run_id or _default_run_id(),
            task_id=task_id or os.environ.get("GITHUB_JOB") or "local",
            workflow=os.environ.get("GITHUB_WORKFLOW") or "local",
            repository=project.config.repository,
            ref=ref,
            script=script,
            args=tuple(args or ()),
            market=chosen_market,
            max_price_fraction=fraction,
            on_demand_fallback=(
                profile.on_demand_fallback if on_demand_fallback is None else on_demand_fallback
            ),
            spot_wait_minutes=profile.spot_wait_minutes,
            pull_request=pull_request,
            profile=profile_name,
            whole_cores=profile.whole_cores,
            gpu=profile.gpu,
            scratch=profile.scratch,
            max_run_cost_usd=run.settings.run_cost_ceiling(project.project),
            campaign=campaign,
        )
        session = _project_session(run, roles=["task"])
        run.logger.info(
            "task %s/%s: %s on %s %s, %s profile (at most %dh)",
            spec.run_id, spec.task_id, script, chosen, chosen_market, profile_name, hours,
        )  # fmt: skip
        code = tasks.run_task(
            session,
            spec,
            out,
            run.logger,
            write=lambda line: print(line, flush=True),
            poll=run.settings.tasks.poll_seconds,
            records=_run_records(run, session),
        )
        if code:
            raise typer.Exit(code)

    _command(body)(ctx)


def _render_tasks(instances: list[tasks.TaskInstance]) -> str:
    if not instances:
        return "no task instances running"
    lines = [
        f"{'instance':<21} {'profile':<8} {'type':<13} {'state':<9} {'run':<14} {'task':<14} "
        "launched"
    ]
    for t in instances:
        lines.append(
            f"{t.id:<21} {t.profile:<8} {t.type:<13} {t.state:<9} {t.run_id or '-':<14} "
            f"{t.task_id or '-':<14} {t.launched_at:%Y-%m-%d %H:%M}Z"
        )
    return "\n".join(lines)


@task_app.command("list")
def task_list(ctx: typer.Context) -> None:
    """List the project's running task instances. Read-only."""

    def body(run: Run) -> None:
        project = _cleanup_project(run)
        session = _project_session(run, roles=["plan", "task"])
        print(_render_tasks(tasks.running_tasks(session.client("ec2"), project.project)))

    _command(body)(ctx)


@task_app.command("terminate")
def task_terminate(
    ctx: typer.Context,
    instance: Annotated[
        str | None, typer.Option("--instance", help="One task instance ID.")
    ] = None,
    run_id: Annotated[str | None, typer.Option("--run-id", help="Every task of this run.")] = None,
    task_id: Annotated[
        str | None, typer.Option("--task-id", help="With --run-id: only this task.")
    ] = None,
    all_: Annotated[bool, typer.Option("--all", help="Every running task instance.")] = False,
) -> None:
    """Terminate task instances. Only instances tagged Purpose=ci-task of this project match."""

    def body(run: Run) -> None:
        project = _cleanup_project(run)
        if sum([instance is not None, run_id is not None, all_]) != 1 or (
            task_id is not None and run_id is None
        ):
            raise ConfigError("give exactly one of --instance, --run-id [--task-id] or --all")
        session = _project_session(run, roles=["task"])
        ec2 = session.client("ec2")
        running = tasks.running_tasks(ec2, project.project)
        if instance is not None:
            chosen = [t for t in running if t.id == instance]
            if not chosen:
                raise PreflightError(
                    f"{instance} is not a running task instance of {project.project}"
                )
        elif run_id is not None:
            chosen = [
                t
                for t in running
                if t.run_id == run_id and (task_id is None or t.task_id == task_id)
            ]
        else:
            chosen = running
        if not chosen:
            run.logger.info("no task instance matches; nothing to terminate")
        for t in chosen:
            tasks.terminate(ec2, t.id, run.logger)

    _command(body)(ctx)


@task_app.command("sweep")
def task_sweep(
    ctx: typer.Context,
    dry_run: Annotated[bool, typer.Option("--dry-run", help="List, terminate nothing.")] = False,
) -> None:
    """Terminate task instances past their MaxLifetimeHours, by hand. Leaks are
    rare (the CLI, the workflow's cleanup step and the instance's own shutdown
    all terminate), and with monitoring.cost.guardrails the guardrails' guard
    sweeps every 5 minutes as well. Each instance it terminates gets a `swept`
    run record."""

    def body(run: Run) -> None:
        project = _cleanup_project(run)
        runner = _task_runner(project)
        session = _project_session(run, roles=["task"])
        ec2 = session.client("ec2")
        records = None if dry_run else _run_records(run, session)
        now = _now()
        expired = [
            t
            for t in tasks.running_tasks(ec2, project.project)
            if now - t.launched_at
            > timedelta(hours=(t.max_hours or runner.max_hours) + SWEEP_SETUP_HOURS)
        ]
        if not expired:
            run.logger.info("no task instance is past its lifetime")
        for t in expired:
            age = (now - t.launched_at).total_seconds() / 3600
            if dry_run:
                run.logger.info("would terminate %s (%.1fh old, run %s)", t.id, age, t.run_id)
            else:
                run.logger.warning("terminating %s (%.1fh old, run %s)", t.id, age, t.run_id)
                tasks.terminate(ec2, t.id, run.logger)
                if records is not None:
                    reason = (
                        f"past its lifetime: {age:.1f} h since launch, over MaxLifetimeHours "
                        f"{t.max_hours or runner.max_hours} plus {SWEEP_SETUP_HOURS} h of setup"
                    )
                    tasks.write_swept(records, project.project, t, reason, run.logger)

    _command(body)(ctx)


if __name__ == "__main__":  # pragma: no cover
    app()


# -- costs --------------------------------------------------------------------


@cost_app.command("report")
def cost_report(
    ctx: typer.Context,
    project: Annotated[
        str | None,
        typer.Option(
            "--project", help="One project by component; omit for every project and the untagged."
        ),
    ] = None,
    months: Annotated[
        int,
        typer.Option(
            "--months", min=1, max=costs.MAX_MONTHS, help="Calendar months, this one included."
        ),
    ] = 3,
    by: Annotated[
        str,
        typer.Option("--by", help="With --project, split task spend by workflow or profile."),
    ] = "workflow",
) -> None:
    """Monthly spend by project and component. Run with the owner's credentials:
    Cost Explorer is account-wide, so no CI role may read it. Each Cost Explorer
    request costs $0.01; this makes one or two."""

    def body(run: Run) -> None:
        if project is not None and not costs.PROJECT_NAME.match(project):
            raise ConfigError(f"--project must be a kebab-case project name: {project!r}")
        if by not in ("workflow", "profile"):
            raise ConfigError(f"--by must be workflow or profile: {by!r}")
        if project is None and by != "workflow":
            raise ConfigError("--by needs --project")
        start, end = costs.period(_now().date(), months)
        session = boto3.session.Session(region_name=costs.CE_REGION)
        with phase("preflight"):
            _, arn = aws.caller_identity(session.client("sts"))
            run.logger.info("running as %s", arn)
        ce = session.client("ce")
        if project is not None:
            split: Literal["workflow", "profile"] = "profile" if by == "profile" else "workflow"
            print(costs.render(costs.project_table(ce, project, start, end, by=split)))
        else:
            print(costs.render(costs.account_table(ce, start, end)))
            print()
            untagged = costs.untagged_table(ce, start, end)
            print(costs.render(untagged, limit=costs.UNTAGGED_ROWS))
        run.logger.info(
            "%s from %s to %s; Cost Explorer lags about a day and charges $0.01 a request",
            costs.METRIC, start, end - timedelta(days=1),
        )  # fmt: skip

    _command(body)(ctx)


# -- databricks -----------------------------------------------------------------

STAGE_ORDER = (Stage.CONFIG, Stage.LIVE, Stage.BETWEEN, Stage.AFTER)


def _databricks_project(run: Run, command: str = "`databricks doctor`") -> Project:
    project = run.project
    if project.kind != "databricks":
        raise ConfigError(
            f"{project.project} is a {project.kind} project; {command} works on databricks projects"
        )
    return project


def _databricks_section(run: Run) -> DatabricksSection:
    section = run.settings.databricks
    if section is None:
        raise ConfigError("no databricks section is configured (config/databricks.yaml)")
    return section


def _account_outputs(run: Run, project: Project, secret: str) -> dict[str, object]:
    """The account stack's outputs (read-only: init and output), None if it has none yet."""
    terraform = stack.Terraform(
        project,
        run.settings,
        run.logger,
        stack="account",
        extra_env=databricks_auth.terraform_env(run.settings, secret),
    )
    failed = True
    try:
        terraform.prepare()
        with phase("account outputs"):
            terraform.init()
            outputs = terraform.outputs()
        failed = False
    finally:
        terraform.cleanup(failed=failed)
    return outputs


def _skipped_for_missing_account(stage: Stage, project: Project) -> list[CheckResult]:
    return [
        CheckResult(
            check_id=c.check_id,
            title=c.title,
            outcome=Outcome.SKIP,
            severity=Severity.WARNING,
            facts={"reason": "the account stack has no outputs"},
            remediation="apply the account stack first",
            runbook=c.runbook,
        )
        for c in registered(stage, project.config.kind)
    ]


def _doctor_failure(
    check_id: str, title: str, error: Exception, remediation: str, anchor: str
) -> CheckResult:
    """A failed ERROR finding for something doctor itself could not do. The facts carry the
    error's type only: its text could name a path or a value."""
    return CheckResult(
        check_id=check_id,
        title=title,
        outcome=Outcome.FAIL,
        severity=Severity.ERROR,
        facts={"error": type(error).__name__},
        remediation=remediation,
        runbook=f"docs/databricks.md#{anchor}",
    )


def _load_databricks_secret(ssm: object, parameter: str) -> str:
    """The client secret from SSM. On a GitHub runner it is masked at once: the runner then
    hides it in every later line of the job's log, whatever prints it."""
    secret = databricks_auth.load_secret(ssm, parameter)
    if os.environ.get("GITHUB_ACTIONS") == "true":
        typer.echo(f"::add-mask::{secret}")
    return secret


def _databricks_deployment(
    run: Run, role: Role | None, live: bool
) -> databricks.DatabricksDeployment:
    """The orchestrator for a Databricks project. `live` commands (plan, apply,
    destroy) need the account enabled and the client secret; `role` is the CI role
    to check (None: offline, as `validate` is)."""
    project = run.project
    section = _databricks_section(run)
    if live and not section.enabled:
        raise PreflightError(
            f"{project.project}: the Databricks account is not set up yet "
            f"(config/databricks.yaml databricks.enabled is false); see {databricks.SETUP_RUNBOOK}"
        )
    session: boto3.session.Session | None = None
    if role is not None:
        _preflight(run, role, prefix=None)
        session = boto3.session.Session(region_name=project.region)
    secret = ""
    clients: databricks_auth.DatabricksClients | None = None
    env: dict[str, str] = {}
    if live:
        assert session is not None
        secret = _load_databricks_secret(session.client("ssm"), section.secret_parameter)
        clients = databricks_auth.DatabricksClients(run.settings, secret)
        env = databricks_auth.terraform_env(run.settings, secret)
    events = EventLog(
        session.client("s3") if session is not None else None,
        section.audit_bucket,
        section.events_prefix,
        base_fields(project, run.settings, tool_version()),
        run.logger,
    )
    # Plan and apply render the workspace's endpoint statements from its handshakes.
    handshakes = _project_access(run) if live and role in ("plan", "apply") else None
    factory = functools.partial(
        stack.Terraform, project, run.settings, run.logger, extra_env=env, access=handshakes
    )
    return databricks.DatabricksDeployment(
        run,
        project,
        events,
        clients,
        factory,
        session=session,
        secret=secret,
        version=tool_version(),
    )


def _destroy_databricks(run: Run, project: Project, yes: bool) -> None:
    typer.echo(databricks_destroy.render_deletion_list(project))
    if not yes:
        raise PreflightError(f"pass --yes to destroy {project.project} and everything listed above")
    deleted = _databricks_deployment(run, role="apply", live=True).destroy()
    run.logger.info("destroyed %s: %s", project.project, "; ".join(deleted) or "nothing was left")


@databricks_app.command("doctor")
def databricks_doctor(
    ctx: typer.Context,
    stage: Annotated[
        list[Stage] | None,
        typer.Option(
            "--stage",
            help="A check stage to run: config, live, between or after. Repeatable; default all.",
        ),
    ] = None,
) -> None:
    """Run the read-only checks against the live project and print the table."""
    # Filled once the secret is loaded: everything the logger writes from then on (Terraform's
    # output, a check's traceback, the final error) is masked, as in plan and apply.
    secrets: list[str] = []

    def body(run: Run) -> None:
        project = _databricks_project(run)
        section = _databricks_section(run)
        wanted = set(stage) if stage else set(STAGE_ORDER)
        stages = [s for s in STAGE_ORDER if s in wanted]
        with phase("preflight"):
            session = boto3.session.Session(region_name=project.region)
            # Read-only: the plan role (a PR or a shell) or the apply role (the Databricks
            # apply workflow's `doctor` action).
            aws.check_any_role(
                session.client("sts"),
                [project.role_name("plan"), project.role_name("apply")],
                run.logger,
                account_id=run.settings.aws.account_id,
            )
        checks.load_builtin_checks()
        results: list[CheckResult] = []
        clients: databricks_auth.DatabricksClients | None = None
        secret = ""
        outputs: dict[str, object] | None = None
        # Doctor reports what is broken: a finding below stands in for the stages that
        # cannot run, and the table and checks.json are still written.
        credential_failed = False
        state_failed = False
        for current in stages:
            if current is not Stage.CONFIG:
                if credential_failed:
                    continue
                if clients is None:
                    # Until the owner enables the account, the checks SKIP and the secret
                    # may not exist.
                    try:
                        if section.enabled:
                            secret = _load_databricks_secret(
                                session.client("ssm"), section.secret_parameter
                            )
                            secrets.append(secret)
                    except SitesError as exc:
                        run.logger.warning("%s", exc)
                        results.append(
                            _doctor_failure(
                                "DBX-DOC-002",
                                "Databricks credential loadable",
                                exc,
                                "The live, between and after checks did not run. Run "
                                "`jaws databricks credentials set` as the "
                                "owner, then `databricks credentials check`.",
                                "credentials",
                            )
                        )
                        credential_failed = True
                        continue
                    clients = databricks_auth.DatabricksClients(run.settings, secret)
            if current in (Stage.BETWEEN, Stage.AFTER) and section.enabled:
                if state_failed:
                    continue
                if outputs is None:
                    try:
                        outputs = _account_outputs(run, project, secret)
                    except SitesError as exc:
                        run.logger.warning("%s", exc)
                        results.append(
                            _doctor_failure(
                                "DBX-DOC-001",
                                "Account stack state readable",
                                exc,
                                "The between and after checks did not run. Check that the "
                                "CI role (ci-plan or ci-apply) can read the state bucket; run "
                                "`jaws plan` to see Terraform's own error.",
                                "account-state",
                            )
                        )
                        state_failed = True
                        continue
                if not outputs:
                    run.logger.warning(
                        "the account stack has no outputs: apply the account stack first "
                        "(skipping the %s checks)",
                        current.value,
                    )
                    results += _skipped_for_missing_account(current, project)
                    continue
                if clients is not None:
                    clients.account_outputs = outputs
            context = CheckContext(
                project=project,
                settings=run.settings,
                logger=run.logger,
                session=None if current is Stage.CONFIG else session,
                databricks=None if current is Stage.CONFIG else clients,
                # Doctor reports the current state: the readiness checks try once each
                # instead of waiting out databricks.readiness_timeout as apply does.
                max_wait_seconds=0,
            )
            results += run_stage(current, context)
        checks_render.write_json(results, run.artifacts / "checks.json")
        typer.echo(checks_render.console_table(results))
        raise_on_errors(results)

    run: Run = ctx.obj
    with databricks.redacting(run.logger, secrets):
        _command(body)(ctx)


def _credentials_session(run: Run) -> tuple[boto3.session.Session, str]:
    project = _databricks_project(run, command="`databricks credentials`")
    section = _databricks_section(run)
    session = boto3.session.Session(region_name=project.region)
    with phase("preflight"):
        account, arn = aws.caller_identity(session.client("sts"))
        aws.check_account(account, run.settings.aws.account_id, arn)
        run.logger.info("running as %s", arn)
    return session, section.secret_parameter


@credentials_app.command("set")
def databricks_credentials_set(ctx: typer.Context) -> None:
    """Prompt for the service principal's client secret (no echo) and store it. Owner's shell."""

    def body(run: Run) -> None:
        session, parameter = _credentials_session(run)
        value = typer.prompt("Databricks client secret", hide_input=True)
        if not value.strip():
            raise PreflightError("the client secret must not be empty")
        botlib.put_secret(session.client("ssm"), parameter, value.strip())
        run.logger.info("wrote the Databricks client secret to %s", parameter)

    _command(body)(ctx)


@credentials_app.command("check")
def databricks_credentials_check(ctx: typer.Context) -> None:
    """Exit 0 if the client secret is stored and decrypts, 3 if not. Never prints it."""

    def body(run: Run) -> None:
        session, parameter = _credentials_session(run)
        present, modified = databricks_auth.secret_status(session.client("ssm"), parameter)
        if not present:
            raise PreflightError(
                f"the Databricks client secret is not set: {parameter} does not exist "
                f"(run `databricks credentials set`, see {databricks_auth.RUNBOOK})"
            )
        run.logger.info(
            "the Databricks client secret is set at %s, last modified %s",
            parameter,
            modified.strftime("%Y-%m-%d") if modified else "unknown",
        )

    _command(body)(ctx)


# -- monitoring -----------------------------------------------------------------


def _monitoring_section(run: Run) -> MonitoringSection:
    section = run.settings.monitoring
    if section is None:
        raise ConfigError(
            "the tool configuration has no monitoring section (config/monitoring.yaml), "
            "so the monitoring stack has no secrets"
        )
    return section


def _owner_session(run: Run, region: str | None = None) -> boto3.session.Session:
    """A session in `region` (the primary account's by default), after checking the
    credentials are that account's: the owner's shell, as `databricks credentials` runs."""
    session = boto3.session.Session(region_name=region or run.settings.state.region)
    with phase("preflight"):
        account, arn = aws.caller_identity(session.client("sts"))
        aws.check_account(account, run.settings.aws.account_id, arn)
        run.logger.info("running as %s", arn)
    return session


@monitoring_secrets_app.command("set")
def monitoring_secrets_set(
    ctx: typer.Context,
    name: Annotated[
        str,
        typer.Argument(
            help="grafana-admin-user, grafana-admin-password, or slack/<channel> for a "
            "channel in monitoring.slack.channels."
        ),
    ],
) -> None:
    """Prompt for a secret (no echo) and write it as a SecureString. Run from the owner's shell."""

    def body(run: Run) -> None:
        parameter = monitoring.secret_parameter(
            _monitoring_section(run), name, name_root=run.settings.context.name_root
        )
        session = _owner_session(run)
        value = typer.prompt(f"{name}", hide_input=True)
        if not value.strip():
            raise PreflightError(f"{name} must not be empty")
        botlib.put_secret(session.client("ssm"), parameter, value.strip())
        run.logger.info(
            "wrote %s to %s; the node picks it up at its next reconcile (5 minutes)",
            name,
            parameter,
        )

    _command(body)(ctx)


@monitoring_secrets_app.command("check")
def monitoring_secrets_check(ctx: typer.Context) -> None:
    """List the secrets that are not set: exit 0 if every one is, 3 if any is
    missing. Never reads a value."""

    def body(run: Run) -> None:
        secrets = monitoring.secret_parameters(
            _monitoring_section(run), name_root=run.settings.context.name_root
        )
        session = _owner_session(run)
        ssm = session.client("ssm")
        missing = [n for n, p in secrets.items() if not botlib.secret_exists(ssm, p)]
        for name, parameter in secrets.items():
            if name in missing:
                run.logger.warning("missing %s (%s)", name, parameter)
            else:
                run.logger.info("%s (%s) is set", name, parameter)
        if missing:
            raise PreflightError(
                f"{len(missing)} of {len(secrets)} monitoring secrets are not set: "
                f"{', '.join(missing)} (`jaws monitoring secrets set <name>`)"
            )
        run.logger.info("all %d monitoring secrets are set", len(secrets))

    _command(body)(ctx)


# -- organizational email ---------------------------------------------------------

#: Where the email credentials live and the email roles are checked: the product's region,
#: where the foundation grants the two parameters.
EMAIL_REGION = "us-east-1"
#: The plan comment `platform-ci.yml` posts, under the artifacts directory.
EMAIL_COMMENT = "plan-comment.md"
#: How many times an apply retries a throttled access token, 60 s apart; a plan fails at once.
EMAIL_APPLY_THROTTLE_RETRIES = 3


def _email_section(settings: Settings) -> EmailSection:
    section = settings.email
    if section is None:
        raise ConfigError("the tool configuration has no email section (config/email.yaml)")
    return section


def _email_provider(
    settings: Settings, credential: email_credentials.Credential, throttle_retries: int
) -> EmailProvider:
    """The provider the section names, signed in with `credential`. The one place a
    provider is made, so tests replace it."""
    section = _email_section(settings)
    if section.zoho is None:  # the section's validation requires it for zoho
        raise ConfigError("email.zoho: provider zoho needs its zoho block")
    return email_zoho.Zoho(section.zoho, credential, throttle_retries=throttle_retries)


def _mask(values: list[str] | tuple[str, ...], secrets: list[str]) -> None:
    """Add each new value to `secrets`, which the logger's redaction reads, and on a
    GitHub runner to its mask, once: the runner then hides it in every later line."""
    for value in values:
        if value and value not in secrets:
            if os.environ.get("GITHUB_ACTIONS") == "true":
                typer.echo(f"::add-mask::{value}")
            secrets.append(value)


def _mask_provider(provider: EmailProvider | None, secrets: list[str]) -> None:
    """The provider's own secrets, the access token among them once it is minted."""
    _mask(list(getattr(provider, "secrets", ())), secrets)


def _masked_text(text: str, secrets: list[str]) -> str:
    for secret in sorted((s for s in secrets if s), key=len, reverse=True):
        text = text.replace(secret, "***")
    return text


def _redacted(body: Callable[[Run], None], secrets: list[str]) -> Callable[[Run], None]:
    """`body`, with `secrets` masked in the message of the error it fails with: `_command`
    also prints that message as a workflow annotation, outside the logger's redaction."""

    def wrapped(run: Run) -> None:
        try:
            body(run)
        except SitesError as exc:
            exc.args = (_masked_text(str(exc), secrets),)
            raise

    return wrapped


def _email_ci_provider(
    run: Run, role: Literal["plan", "apply"], secrets: list[str]
) -> EmailProvider:
    """The provider, once the credentials are the email role `role` expects; the plan
    reads the read credential, and the apply the write one."""
    settings = run.settings
    name_root = settings.context.name_root
    session = boto3.session.Session(region_name=EMAIL_REGION)
    with phase("preflight"):
        aws.check_role(
            session.client("sts"),
            f"{name_root}-email-ci-{role}",
            run.logger,
            account_id=settings.aws.account_id,
        )
        kind = "read" if role == "plan" else "write"
        credential = email_credentials.load(
            session.client("ssm"), email_credentials.parameter(name_root, kind)
        )
        _mask(email_credentials.secret_values(credential), secrets)
    retries = EMAIL_APPLY_THROTTLE_RETRIES if role == "apply" else 0
    provider = _email_provider(settings, credential, retries)
    _mask_provider(provider, secrets)
    return provider


def _email_plan(
    run: Run, section: EmailSection, provider: EmailProvider, secrets: list[str]
) -> email_reconcile.EmailPlan:
    with phase("plan"):
        try:
            planned = email_reconcile.plan(section, provider)
        finally:
            _mask_provider(provider, secrets)
        run.logger.info(
            "email plan for %s: %d changes, %d refusals, %d mailboxes not managed",
            planned.domain,
            len(planned.changes),
            len(planned.refusals),
            len(planned.unmanaged),
        )
    return planned


def _refusals(planned: email_reconcile.EmailPlan, section: EmailSection) -> list[str]:
    """The plan's refusals without the unmanaged mailboxes' addresses: a refusal reaches
    the run log (an artifact), the error annotation and the summary of a public hub."""
    return report.scrub_email_refusals(planned, section, planned.refusals)


def _refusal_error(planned: email_reconcile.EmailPlan, section: EmailSection) -> RunError:
    return RunError(
        "the email plan refuses, so nothing can be applied:\n"
        + "\n".join(f"- {r}" for r in _refusals(planned, section))
    )


@email_app.command("plan")
def email_plan(
    ctx: typer.Context,
    release: Annotated[
        bool,
        typer.Option(
            "--release",
            help="A hub release's plan before its prod approval, as the email plan role: "
            "put the whole plan in the step summary and write its fingerprint as the "
            "output `fingerprint`, for `email apply --expect-fingerprint`.",
        ),
    ] = False,
) -> None:
    """Compare the section with the provider as the email plan role, and write the plan
    comment and `changes`. Writes nothing at the provider."""
    secrets: list[str] = []

    def body(run: Run) -> None:
        section: EmailSection | None = None
        planned: email_reconcile.EmailPlan | None = None
        error: str | None = None
        try:
            section = _email_section(run.settings)
            provider = _email_ci_provider(run, "plan", secrets)
            planned = _email_plan(run, section, provider, secrets)
        except SitesError as exc:
            error = _masked_text(str(exc), secrets)
            raise
        except Exception:
            # Not one of Jaws's own errors: its text is unredacted, so the public
            # comment doesn't carry it.
            error = "unexpected error, see the run log"
            raise
        finally:
            # Always: a run that fails with no comment leaves an earlier run's
            # "no changes" beside a red check.
            comment = report.email_plan_comment(
                None if error else planned,
                github.provenance(tool_version()),
                run.settings.brand,
                error,
                section=section,
                release=release,
            )
            (run.artifacts / EMAIL_COMMENT).write_text(_masked_text(comment, secrets))
            failed = planned is None or error is not None or bool(planned.refusals)
            changed = planned is not None and planned.has_changes
            result = "failed" if failed else "changes" if changed else "no-changes"
            github.write_output("result", result)
            github.write_output("changes", "true" if changed else "false")
            if release and planned is not None and not failed:
                github.write_output("fingerprint", planned.fingerprint)
            if release:
                github.append_summary(_masked_text(comment, secrets))
            github.append_summary(
                report.run_summary(
                    f"Email plan: {result}",
                    {
                        "domain": section.domain if section else "none",
                        "changes": str(len(planned.changes)) if planned else "unknown",
                        "tool": tool_version(),
                    },
                )
            )
        assert planned is not None  # the try raised otherwise
        if planned.refusals:
            assert section is not None
            raise _refusal_error(planned, section)

    run: Run = ctx.obj
    with databricks.redacting(run.logger, secrets):
        _command(_redacted(body, secrets))(ctx)


@email_app.command("apply")
def email_apply(
    ctx: typer.Context,
    expect_fingerprint: Annotated[
        str | None,
        typer.Option(
            "--expect-fingerprint",
            help="The fingerprint `email plan --release` wrote for the plan the release's "
            "reviewer approved. A plan with changes is applied only when it is that plan.",
        ),
    ] = None,
) -> None:
    """Plan as the email apply role, refuse whatever the plan refuses, then make the
    changes in order: the domain, mailboxes, display names, aliases, enabled or disabled."""
    secrets: list[str] = []

    def body(run: Run) -> None:
        section = _email_section(run.settings)
        result = "failed"
        try:
            provider = _email_ci_provider(run, "apply", secrets)
            planned = _email_plan(run, section, provider, secrets)
            if planned.refusals:
                github.append_summary(
                    report.email_apply_summary(
                        planned.domain, [], tuple(_refusals(planned, section))
                    )
                )
                raise _refusal_error(planned, section)
            if planned.has_changes:
                fingerprints.check(
                    expect_fingerprint, planned.fingerprint, f"the email of {section.domain}"
                )
            with phase("apply"):
                try:
                    done = email_reconcile.apply(planned, section, provider, run.logger)
                finally:
                    _mask_provider(provider, secrets)
            result = "applied" if done else "no-changes"
            run.logger.info("email apply for %s: %d changes made", section.domain, len(done))
            github.append_summary(report.email_apply_summary(section.domain, done))
        finally:
            github.write_output("result", result)

    run: Run = ctx.obj
    with databricks.redacting(run.logger, secrets):
        _command(_redacted(body, secrets))(ctx)


def _table(header: tuple[str, ...], rows: Sequence[tuple[str, ...]]) -> list[str]:
    widths = [max(len(r[i]) for r in [header, *rows]) for i in range(len(header))]
    return [
        "  "
        + "  ".join(cell.ljust(width) for cell, width in zip(row, widths, strict=True)).rstrip()
        for row in [header, *rows]
    ]


def _email_status_lines(section: EmailSection, planned: email_reconcile.EmailPlan) -> list[str]:
    """The plan's view for the owner's terminal, naming the mailboxes Jaws doesn't manage."""
    lines = [f"email: {section.domain} at {section.provider}", ""]
    state = planned.state
    if state is not None:

        def check(ok: bool, yes: str = "verified", no: str = "not verified") -> str:
            return yes if ok else no

        rows = [
            ("ownership", check(state.ownership_verified)),
            ("mail hosting", check(state.hosting_enabled, "on", "off")),
            ("MX", check(state.mx_verified)),
            ("SPF", check(state.spf_verified)),
            *(
                (
                    f"DKIM {s.selector}",
                    check(s.verified) + (", default" if s.default else ""),
                )
                for s in state.dkim
            ),
            ("DMARC", f"p={section.dmarc.policy}, published from the section"),
        ]
        lines += [*_table(("DOMAIN", "STATE"), rows), ""]
    licenses = planned.licenses
    if licenses is not None:
        free = licenses.total - licenses.used
        lines += [f"licenses: {licenses.used} in use, {free} free ({licenses.total} bought)", ""]
    managed = {section.address(n).lower(): n for n in section.mailboxes}

    def mailbox_row(address: str) -> tuple[str, ...]:
        mailbox = planned.observed[address]
        return (
            address,
            mailbox.display_name,
            ("enabled" if mailbox.enabled else "disabled")
            + (", administrator" if mailbox.administrator else ""),
            ", ".join(sorted(mailbox.aliases)) or "-",
        )

    header = ("ADDRESS", "DISPLAY NAME", "STATE", "ALIASES")
    present = [a for a in managed if a in planned.observed]
    if present:
        lines += ["managed mailboxes:", *_table(header, [mailbox_row(a) for a in present]), ""]
    if planned.unmanaged:
        lines += [
            "not managed (Jaws leaves these alone):",
            *_table(header, [mailbox_row(a) for a in planned.unmanaged]),
            "",
        ]
    if planned.changes:
        rows = [(c.address, report.email_change_text(c)) for c in planned.changes]
        lines += ["the next apply:", *_table(("ADDRESS", "CHANGE"), rows), ""]
    else:
        lines += ["the next apply changes nothing", ""]
    if planned.refusals:
        lines += ["refused:", *(f"  - {r}" for r in planned.refusals), ""]
    if planned.missing_dkim:
        lines += [
            "DKIM selectors the section lacks; add under zoho.dkim in config/email.yaml:",
            *(f"    {s.selector}: {json.dumps(s.public_key)}" for s in planned.missing_dkim),
            "",
        ]
    return lines


@email_app.command("status")
def email_status(ctx: typer.Context) -> None:
    """The plan's view as a table, naming the mailboxes Jaws doesn't manage. Read-only;
    run from the owner's shell (it decrypts the read credential)."""
    secrets: list[str] = []

    def body(run: Run) -> None:
        settings = run.settings
        section = _email_section(settings)
        session = _owner_session(run, EMAIL_REGION)
        credential = email_credentials.load(
            session.client("ssm"),
            email_credentials.parameter(settings.context.name_root, "read"),
        )
        _mask(email_credentials.secret_values(credential), secrets)
        provider = _email_provider(settings, credential, 0)
        _mask_provider(provider, secrets)
        planned = _email_plan(run, section, provider, secrets)
        typer.echo(_masked_text("\n".join(_email_status_lines(section, planned)), secrets))

    run: Run = ctx.obj
    with databricks.redacting(run.logger, secrets):
        _command(_redacted(body, secrets))(ctx)


def _email_kind(kind: str) -> str:
    if kind not in email_credentials.KINDS:
        raise ConfigError(
            f"{kind!r} is not an email credential: one of {', '.join(email_credentials.KINDS)}"
        )
    return kind


@email_credentials_app.command("set")
def email_credentials_set(
    ctx: typer.Context,
    kind: Annotated[str, typer.Argument(metavar="KIND", help="read or write.")],
) -> None:
    """Prompt for the Self Client's ID, its secret and a one-time grant code (the last two
    without echo), exchange the code, and store the credential. Owner's shell."""
    secrets: list[str] = []

    def body(run: Run) -> None:
        settings = run.settings
        _email_kind(kind)
        section = _email_section(settings)
        if section.zoho is None:
            raise ConfigError("email.zoho: provider zoho needs its zoho block")
        parameter = email_credentials.parameter(settings.context.name_root, kind)
        session = _owner_session(run, EMAIL_REGION)
        typer.echo(
            f"Generate the grant code with exactly these scopes for the {kind} credential:\n"
            f"  {','.join(email_credentials.SCOPES[kind])}"
        )
        client_id = typer.prompt("Client ID").strip()
        client_secret = typer.prompt("Client secret", hide_input=True).strip()
        code = typer.prompt("Grant code", hide_input=True).strip()
        for label, value in (
            ("client ID", client_id),
            ("client secret", client_secret),
            ("grant code", code),
        ):
            if not value:
                raise PreflightError(f"the {label} must not be empty")
        _mask([client_secret, code], secrets)
        credential = email_zoho.exchange_code(
            section.zoho.datacenter, client_id, client_secret, code
        )
        _mask(email_credentials.secret_values(credential), secrets)
        problems = email_credentials.check_scopes(kind, credential.scopes)
        if problems:
            raise PreflightError(
                f"the {kind} credential's scopes are wrong, so it was not stored:\n"
                + "\n".join(f"- {p}" for p in problems)
                + "\ngenerate a code with only the scopes above and run this again"
            )
        if credential.scopes is None:
            run.logger.warning(
                "Zoho didn't say which scopes it granted; check the code was generated "
                "with exactly the %s scopes above",
                kind,
            )
        email_credentials.store(session.client("ssm"), parameter, credential)
        run.logger.info("stored the %s email credential at %s", kind, parameter)

    run: Run = ctx.obj
    with databricks.redacting(run.logger, secrets):
        _command(_redacted(body, secrets))(ctx)


@email_credentials_app.command("check")
def email_credentials_check(ctx: typer.Context) -> None:
    """Whether each credential is stored and still works at the provider: exit 0 if both
    do, 3 if either is missing or fails. Never prints a value. Owner's shell."""
    secrets: list[str] = []

    def body(run: Run) -> None:
        settings = run.settings
        _email_section(settings)
        session = _owner_session(run, EMAIL_REGION)
        ssm = session.client("ssm")
        failing: list[str] = []
        for kind in email_credentials.KINDS:
            parameter = email_credentials.parameter(settings.context.name_root, kind)
            try:
                exists = botlib.secret_exists(ssm, parameter)
            except ClientError as exc:
                code = exc.response.get("Error", {}).get("Code", "")
                raise PreflightError(
                    f"cannot look up the email credential {parameter} in SSM ({code}); "
                    "check the AWS credentials"
                ) from None
            if not exists:
                verdict = "missing"
            else:
                try:
                    credential = email_credentials.load(ssm, parameter)
                    _mask(email_credentials.secret_values(credential), secrets)
                    provider = _email_provider(settings, credential, 0)
                    try:
                        provider.licenses()  # mints an access token from the refresh token
                    finally:
                        _mask_provider(provider, secrets)
                    verdict = "set, works"
                except email_zoho.ZohoError as exc:
                    verdict = f"set, refresh failed ({_masked_text(str(exc), secrets)})"
                except PreflightError as exc:
                    verdict = f"set, unreadable ({exc})"
            if verdict != "set, works":
                failing.append(kind)
            typer.echo(f"{kind} ({parameter}): {verdict}")
        if failing:
            raise PreflightError(
                f"the {' and '.join(failing)} email "
                f"{'credential needs' if len(failing) == 1 else 'credentials need'} setting "
                "again: `jaws email credentials set <kind>`"
            )

    run: Run = ctx.obj
    with databricks.redacting(run.logger, secrets):
        _command(_redacted(body, secrets))(ctx)


# -- the platform's own stacks ----------------------------------------------------

PlatformStackName = Annotated[
    str, typer.Argument(metavar="STACK", help="foundation, monitoring or data-access.")
]


def _platform_terraform(
    run: Run,
    name: str,
    role: Literal["plan", "apply"],
    secrets: list[str],
    session: boto3.session.Session | None = None,
) -> platform.PlatformTerraform:
    """Terraform for the platform's stack `name`, once the credentials are its `role` role.

    Its environment holds the stack's variables, with the configuration's path and the
    datasets beside it made absolute, since Terraform runs in a working copy elsewhere.
    A stack that needs Databricks gets its credential too while `databricks.enabled`: the
    secret is read from `databricks.secret_parameter` and added to `secrets`.
    """
    settings = run.settings
    target = platform.platform_stack(name)
    # The product's region (spec 6.7): the stacks build there, and the foundation grants the
    # secret's parameter there. The state bucket's region is the backend's alone.
    session = session or boto3.session.Session(region_name=databricks_names.REGION)
    with phase("preflight"):
        aws.check_role(
            session.client("sts"),
            platform.platform_role(settings, target, role),
            run.logger,
            account_id=settings.aws.account_id,
        )
    env = platform.stack_variables(
        target,
        (run.config_path or default_config_path()).resolve(),
        (access.infra_root() / "datasets").resolve(),
    )
    section = settings.databricks
    if target.databricks and section is not None and section.enabled:
        secret = _load_databricks_secret(session.client("ssm"), section.secret_parameter)
        secrets.append(secret)
        env.update(databricks_auth.terraform_env(settings, secret))
    return platform.PlatformTerraform(target, settings, run.logger, extra_env=env)


def _data_access_waits(run: Run) -> bool:
    """Whether data access has nothing to reconcile yet: Databricks is not `ready`. Then
    it logs why and writes `result=skipped`, before any role is taken on or AWS called."""
    state = _databricks_state(run.settings)
    if state == "ready":
        return False
    run.logger.info("Databricks is %s: nothing to reconcile", state)
    github.write_output("result", "skipped")
    return True


def _render_data_access(
    run: Run, terraform: platform.PlatformTerraform, base_registry: Path | None
) -> str:
    """Render data access's variables into `terraform`'s working copy, with the access
    summary beside them. Returns the summary."""
    tfvars, summary = access.render_access(
        run.settings, access.infra_root(), base_registry, run.logger
    )
    terraform.tfvars_override = tfvars
    terraform.files = {"access-summary.md": summary}
    return summary


@platform_app.command("plan")
def platform_plan(
    ctx: typer.Context,
    name: PlatformStackName,
    base_registry: Annotated[
        Path | None,
        typer.Option(
            "--base-registry",
            help="data-access only: the base branch's datasets/, so that a dataset it onboards "
            "that this branch drops must have no half of a handshake left.",
        ),
    ] = None,
    release: Annotated[
        bool,
        typer.Option(
            "--release",
            help="A hub release's plan before its prod approval, as the stack's plan role: "
            "put the whole plan in the step summary and write its fingerprint as the "
            "output `fingerprint`, for `platform apply --expect-fingerprint`. Applies nothing.",
        ),
    ] = False,
    rollback: Annotated[
        bool,
        typer.Option(
            "--rollback",
            help="A hub rollback's preview before its prod approval, run with the build it "
            "rolls back to: put the whole plan in the step summary, worded for what the next "
            "apply with that build would do. Applies nothing.",
        ),
    ] = False,
) -> None:
    """Plan one of the platform's stacks as its plan role and write the plan comment."""
    # Filled once the secret is loaded: everything the logger writes from then on
    # (Terraform's output, the final error) is masked, as in `databricks doctor`.
    secrets: list[str] = []

    if release and rollback:
        raise typer.BadParameter("--release and --rollback are two different plans: pass one")

    def body(run: Run) -> None:
        data_access = name == "data-access"
        if data_access and _data_access_waits(run):
            return
        session = boto3.session.Session(region_name=databricks_names.REGION)
        terraform = _platform_terraform(run, name, "plan", secrets, session)
        summary = _render_data_access(run, terraform, base_registry) if data_access else ""
        record_check = None
        if name == "foundation":
            zone_id = run.settings.dns.zone_id

            def record_check(plan_json: Mapping[str, Any]) -> list[str]:
                planned = records.planned_creates(plan_json)
                if not planned:
                    return []
                try:
                    present = records.existing(session.client("route53"), zone_id)
                except ClientError as exc:
                    code = exc.response.get("Error", {}).get("Code", "unknown error")
                    raise PreflightError(
                        f"could not list the records of zone {zone_id} to check for a clash "
                        f"({code}); the record check did not run"
                    ) from exc
                except BotoCoreError as exc:
                    raise PreflightError(
                        f"could not list the records of zone {zone_id} to check for a clash "
                        f"({type(exc).__name__}); the record check did not run"
                    ) from exc
                return records.conflicts(planned, present)

        platform.plan(
            terraform,
            run.artifacts,
            tool_version(),
            secrets,
            comment_suffix=summary,
            record_check=record_check,
            release=release,
            rollback=rollback,
        )

    run: Run = ctx.obj
    with databricks.redacting(run.logger, secrets):
        _command(body)(ctx)


@platform_app.command("apply")
def platform_apply(
    ctx: typer.Context,
    name: PlatformStackName,
    expect_fingerprint: Annotated[
        str | None,
        typer.Option(
            "--expect-fingerprint",
            help="The fingerprint `platform plan --release` wrote for the plan the release's "
            "reviewer approved. A plan with changes is applied only when it is that plan.",
        ),
    ] = None,
) -> None:
    """Plan one of the platform's stacks as its apply role, and apply the plan if it has changes.

    data-access is the sweep: it renders first, and its step summary says what it applied."""
    secrets: list[str] = []  # masked as in `platform plan`

    def body(run: Run) -> None:
        data_access = name == "data-access"
        if data_access and _data_access_waits(run):
            return
        terraform = _platform_terraform(run, name, "apply", secrets)
        if not data_access:
            platform.apply(terraform, tool_version(), expected=expect_fingerprint)
            return
        summary: str | None = None  # not rendered yet: a failed render has none to show
        try:
            summary = _render_data_access(run, terraform, None)
            platform.apply(terraform, tool_version(), sweep_summary=summary)
        except Exception:
            platform.sweep_failed(summary)  # as data-access.yml's always() summary did
            raise

    run: Run = ctx.obj
    with databricks.redacting(run.logger, secrets):
        _command(body)(ctx)


@platform_app.command("check")
def platform_check(
    ctx: typer.Context,
    root: Annotated[
        Path, typer.Option("--root", help="The hub's checkout: its Dockerfile and workflows.")
    ] = Path("."),
) -> None:
    """Check that the hub's pins and identity agree with its configuration and this image."""
    run: Run = ctx.obj
    version = tool_version()
    problems = platform.check_hub(root, run.settings, version, os.environ.get("GITHUB_REPOSITORY"))
    for problem in problems:
        message = f"{problem.path}: {problem.message}"
        run.logger.error("%s", message)
        annotate_error(message, title=run.settings.brand.name)
    if problems:
        raise typer.Exit(1)
    typer.echo(f"the hub's pins and identity agree: Jaws v{version}")


@platform_app.command("subjects")
def platform_subjects(
    ctx: typer.Context,
    days: Annotated[
        int,
        typer.Option(
            "--days",
            min=1,
            max=90,
            help="How far back to read sign-ins (CloudTrail keeps 90 days of events).",
        ),
    ] = 14,
    regions: Annotated[
        list[str] | None,
        typer.Option(
            "--region",
            help="A region whose STS endpoint the workflows sign in through; repeat for "
            f"several. Default: {databricks_names.REGION}, where every Jaws workflow signs in.",
        ),
    ] = None,
) -> None:
    """Report which form of GitHub's OIDC subject each trusted repository signs in with.

    Read-only: it reads the account's CloudTrail `AssumeRoleWithWebIdentity` events and
    changes nothing. Run it before an upgrade that drops the name form from the trust
    policies. It fails when a repository still signs in with the name form and its entry
    does not set `trust_name_subject`, since its roles would refuse it. Needs
    `cloudtrail:LookupEvents` in the primary account."""

    def body(run: Run) -> None:
        settings = run.settings
        chosen = regions or [databricks_names.REGION]
        repositories = subjects.trusted_repositories(settings)
        end = datetime.now(UTC)
        start = end - timedelta(days=days)
        sign_ins: list[subjects.SignIn] = []
        for region in chosen:
            session = boto3.session.Session(region_name=region)
            with phase("preflight"):
                account = session.client("sts").get_caller_identity()["Account"]
                if account != settings.aws.account_id:
                    raise PreflightError(
                        f"these credentials are account {account}'s, not the primary "
                        f"account's ({settings.aws.account_id})"
                    )
            client = session.client(
                "cloudtrail",
                config=botocore.config.Config(retries={"mode": "standard", "max_attempts": 10}),
            )
            try:
                sign_ins.extend(subjects.lookup_sign_ins(client, start, end))
            except (ClientError, BotoCoreError) as exc:
                code = (
                    exc.response.get("Error", {}).get("Code", "unknown error")
                    if isinstance(exc, ClientError)
                    else type(exc).__name__
                )
                raise PreflightError(
                    f"could not read CloudTrail in {region} ({code}); "
                    "the check needs cloudtrail:LookupEvents"
                ) from exc
        found = subjects.findings(repositories, subjects.tally(sign_ins, repositories))
        typer.echo(subjects.render(found, days, chosen))
        problems = [f for f in found if f.status == "problem"]
        for problem in problems:
            message = f"{problem.repository.repository}: {problem.message}"
            run.logger.error("%s", message)
            annotate_error(message, title=run.settings.brand.name)
        if problems:
            raise typer.Exit(1)

    _command(body)(ctx)


# -- identity -----------------------------------------------------------------------


def _stdin_is_tty() -> bool:
    return sys.stdin.isatty()


def _identity(run: Run, apply: bool) -> None:
    """Plan the identity stack from what Identity Center has, show the summary and, when
    `apply` and the owner types yes, apply that same planfile."""
    settings = run.settings
    identity.access(settings)
    session = boto3.session.Session(region_name=identity.region(settings))
    with phase("preflight"):
        arn = identity.check_owner_shell(session.client("sts"), settings, os.environ)
        run.logger.info("running as %s", arn)
    with phase("discover"):
        inst = identity.instance(session.client("sso-admin"))
        found = identity.discover(
            settings, inst, session.client("sso-admin"), session.client("identitystore")
        )
    terraform = identity.IdentityTerraform(
        settings, run.logger, identity.render_tfvars(settings, inst, found)
    )
    with platform._working_copy(terraform) as workdir:
        with phase("init"):
            terraform.init()
        planfile = workdir / "tfplan"
        with phase("plan"):
            terraform.plan(out=planfile, detailed_exitcode=True)
        summary = identity.summarize(terraform.show_json(planfile))
        typer.echo(identity.render_summary(summary, found.warnings))
        proceed = False
        if summary.has_changes and apply:
            replaced = ", ".join(summary.replaces) or "nothing"
            answer = typer.prompt(
                f"Apply these changes to Identity Center? This deletes: {summary.deletes_text}; "
                f"replaces: {replaced}. Type yes",
                default="",
                show_default=False,
            )
            proceed = answer == "yes"
            if proceed:
                with phase("apply"):
                    terraform.apply(planfile)
    if not summary.has_changes:
        return
    if not apply:
        raise typer.Exit(stack.PLAN_CHANGES)
    if not proceed:
        typer.echo("Not applied.")
        raise typer.Exit(1)
    typer.echo(f"Applied. Sign in at {inst.portal_url}")


@identity_app.command("plan")
def identity_plan(ctx: typer.Context) -> None:
    """Show what the configuration would change in Identity Center (exit 2 if anything)."""
    _command(lambda run: _identity(run, apply=False))(ctx)


@identity_app.command("apply")
def identity_apply(ctx: typer.Context) -> None:
    """Plan, show the changes and, once you type yes, apply that plan. Needs a terminal."""

    def body(run: Run) -> None:
        if not _stdin_is_tty():
            raise PreflightError("apply needs an interactive terminal to confirm")
        _identity(run, apply=True)

    _command(body)(ctx)


@identity_app.command("profiles")
def identity_profiles(
    ctx: typer.Context,
    user: Annotated[
        str | None, typer.Argument(help="The user; by default, the one signed in.")
    ] = None,
) -> None:
    """Print the ~/.aws/config blocks for a user's grants."""

    def body(run: Run) -> None:
        settings = run.settings
        identity.access(settings)
        session = boto3.session.Session(region_name=identity.region(settings))
        arn = identity.check_owner_shell(
            session.client("sts"), settings, os.environ, require_owner=False
        )
        name = user if user is not None else identity.caller_user(arn)
        inst = identity.instance(session.client("sso-admin"))
        typer.echo(identity.profiles(settings, name, inst.portal_url), nl=False)

    _command(body)(ctx)


# -- accounts -----------------------------------------------------------------------


def _accounts(run: Run, apply: bool) -> None:
    """Plan the accounts stack, show the summary and, when `apply` and the owner types
    yes, apply that same planfile and stop managing the contacts the configuration no
    longer has, leaving their values in AWS."""
    settings = run.settings
    # Opt-in: with no contacts configured, nothing below runs and AWS is never called.
    tfvars = accounts.render_tfvars(settings)
    session = boto3.session.Session(region_name=accounts.region(settings))
    with phase("preflight"):
        arn = identity.check_owner_shell(
            session.client("sts"),
            settings,
            os.environ,
            require_owner=settings.aws.access is not None,
            command="jaws accounts",
        )
        run.logger.info("running as %s", arn)
    terraform = accounts.AccountsTerraform(settings, run.logger, tfvars)
    with platform._working_copy(terraform) as workdir:
        with phase("init"):
            terraform.init()
        released = accounts.released(terraform.state_list(), tfvars)
        planfile = workdir / "tfplan"
        with phase("plan"):
            terraform.plan(
                out=planfile,
                detailed_exitcode=True,
                targets=accounts.targets(tfvars, released),
            )
        summary = accounts.summarize(terraform.show_json(planfile), released)
        written = accounts.written_primary(summary)
        if written:
            # The primary contact decides the account's recovery, so the summary shows
            # each changed field, old and new, read from AWS: on the terminal, never logged.
            client = session.client("account")
            for key in written:
                account = key.rpartition("/")[0]
                wanted = tfvars["primary_contacts"][account]
                current = accounts.read_primary(
                    client, wanted["account_id"], tfvars["management_account_id"]
                )
                summary.fields[key] = accounts.primary_changes(wanted, current)
        typer.echo(accounts.render_summary(summary))
        proceed = False
        if summary.has_changes and apply:
            replaced = ", ".join(summary.replaces + summary.deletes) or "nothing"
            answer = typer.prompt(
                "Apply these changes to the accounts' contacts? This deletes or "
                f"replaces: {replaced}. Type yes",
                default="",
                show_default=False,
            )
            proceed = answer == "yes"
            if proceed:
                with phase("apply"):
                    terraform.apply(planfile)
                    for key in summary.released:
                        terraform.state_rm(accounts.address(key))
    if not summary.has_changes:
        return
    if not apply:
        raise typer.Exit(stack.PLAN_CHANGES)
    if not proceed:
        typer.echo("Not applied.")
        raise typer.Exit(1)
    typer.echo("Applied.")


@accounts_app.command("plan")
def accounts_plan(ctx: typer.Context) -> None:
    """Show what the configuration would change in the accounts' contacts (exit 2 if
    anything)."""
    _command(lambda run: _accounts(run, apply=False))(ctx)


@accounts_app.command("apply")
def accounts_apply(ctx: typer.Context) -> None:
    """Plan, show the changes and, once you type yes, apply that plan. Needs a terminal."""

    def body(run: Run) -> None:
        if not _stdin_is_tty():
            raise PreflightError("apply needs an interactive terminal to confirm")
        _accounts(run, apply=True)

    _command(body)(ctx)
