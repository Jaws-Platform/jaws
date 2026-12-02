"""The roots' test plans run side by side. Each run block plans in a state of its own
(`state_key`) under `test { parallel = true }`; without a key of its own, every run shares the
configuration's state and Terraform runs them one at a time. Only plans may: an apply's state is
what a later run reads, and `identity/` keeps its applies in order."""

from __future__ import annotations

import re

import pytest

from tests.conftest import REPO_ROOT

PARALLEL = [
    "foundation/tests/foundation.tftest.hcl",
    "foundation/registry/tests/registry.tftest.hcl",
    "data-access/tests/data_access.tftest.hcl",
    "monitoring/tests/monitoring.tftest.hcl",
    "release-infra/tests/release_infra.tftest.hcl",
    "accounts/tests/accounts.tftest.hcl",
]

RUN = re.compile(r'^run "([^"]+)" \{\n(.*?)^\}', re.M | re.S)


@pytest.mark.parametrize("path", PARALLEL)
def test_every_run_plans_in_a_state_of_its_own_and_in_parallel(path: str) -> None:
    text = (REPO_ROOT / path).read_text()
    assert re.search(r"^test \{\n  parallel = true\n\}", text, re.M), path
    runs = RUN.findall(text)
    assert runs, path
    for name, body in runs:
        assert re.search(rf'^  state_key += "{re.escape(name)}"$', body, re.M), name
        assert re.search(r"^  command += plan$", body, re.M), f"{name} is not a plan"
        assert not re.search(r"\brun\.", body), f"{name} reads another run"
