from __future__ import annotations

from pathlib import Path

import pytest

from jaws.errors import ConfigError
from jaws.platform import PLATFORM_STACKS, platform_stack

GITHUB = Path(__file__).parent.parent / ".github"
FORBIDDEN = ("identity plan", "identity apply", "identity profiles", "stacks/identity")


def test_no_workflow_or_action_names_jaws_identity() -> None:
    for path in sorted(GITHUB.rglob("*")):
        if path.is_file():
            text = path.read_text(errors="ignore")
            assert not any(word in text for word in FORBIDDEN), str(path.relative_to(GITHUB))


def test_identity_is_not_a_platform_stack() -> None:
    assert "identity" not in PLATFORM_STACKS
    with pytest.raises(ConfigError):
        platform_stack("identity")
