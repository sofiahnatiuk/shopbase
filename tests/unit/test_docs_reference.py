"""The API reference pages (docs/reference/*.md) and the code stay in step.

The docs build itself runs in its own image; these checks make a renamed or new module fail
``pytest`` too, so the reference cannot silently go stale.
"""

import importlib.util
import re
from pathlib import Path

import pytest
from django.conf import settings

BASE_DIR = Path(settings.BASE_DIR)
REFERENCE = BASE_DIR / "docs" / "reference"
DIRECTIVE = re.compile(r"^::: ([\w.]+)$", re.MULTILINE)


def documented_modules():
    return {
        module
        for page in REFERENCE.glob("*.md")
        for module in DIRECTIVE.findall(page.read_text(encoding="utf-8"))
    }


def test_every_page_is_in_the_site_navigation():
    nav = (BASE_DIR / "mkdocs.yml").read_text(encoding="utf-8")

    for page in REFERENCE.glob("*.md"):
        assert f"reference/{page.name}" in nav, page.name


@pytest.mark.parametrize("module", sorted(documented_modules()))
def test_every_documented_module_exists(module):
    # find_spec locates the file without running the module's code.
    assert importlib.util.find_spec(module) is not None


def test_every_service_selector_and_schema_module_is_documented():
    expected = {
        f"apps.{path.parent.name}.{path.stem}"
        for kind in ("services", "selectors", "schemas")
        for path in (BASE_DIR / "apps").glob(f"*/{kind}.py")
    }

    assert expected - documented_modules() == set()
