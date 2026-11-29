"""No product test reads a configuration at the repository root."""

from __future__ import annotations

from tests.conftest import REPO_ROOT


def test_no_test_reads_a_configuration_at_the_repository_root() -> None:
    """The product's tests read tests/fixtures/platform/; a platform's own checks are its hub's."""
    readers = sorted(
        path.relative_to(REPO_ROOT).as_posix()
        for path in (REPO_ROOT / "tests").rglob("*.py")
        if path.name != "test_no_owner_configuration.py"
        and (
            "PLATFORM_CONFIG_DIR" in path.read_text() or 'REPO_ROOT / "config"' in path.read_text()
        )
    )
    assert readers == []
