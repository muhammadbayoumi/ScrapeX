"""Every agent here is sent to the owner's platform architecture before it plans or builds.

`AGENTS.md` is generated from `CLAUDE.md`, so the address is written once, in `CLAUDE.md`,
and both are read here: an agent that is not Claude loads the copy.

MARKED `docs`, because a change that only drops the pointer is a documentation change.
"""
from __future__ import annotations

import pathlib
import re

import pytest

pytestmark = pytest.mark.docs

ROOT = pathlib.Path(__file__).resolve().parents[1]
ADDRESS = "https://github.com/muhammadbayoumi/Xadd-in/blob/main/docs/platform/architecture.md"


@pytest.mark.parametrize("name", ["CLAUDE.md", "AGENTS.md"])
def test_the_rules_give_the_address_of_the_architecture(name):
    text = re.sub(r"<!--.*?-->|^```.*?^```", "", (ROOT / name).read_text(encoding="utf-8"),
                  flags=re.S | re.M)
    assert re.search(re.escape(ADDRESS) + r"(?![\w/-]|\.\w)", text), (
        f"{name} no longer sends an agent to the platform architecture: {ADDRESS}. "
        "Write it in CLAUDE.md, then run: python -m scrapex.cli export-version")
