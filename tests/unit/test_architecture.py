"""Architecture rules from CLAUDE.md, checked on the code itself so they cannot erode unnoticed.

- Dependency direction between apps (section 4): an app imports only the apps listed for it.
- Exceptions (D20): every exception the project defines derives from ``ShopBaseError``, and an
  app keeps its exceptions in its own ``exceptions.py``.
"""

import ast
import importlib
import inspect
import pkgutil
from pathlib import Path

import pytest
from django.conf import settings

import apps
import infrastructure
from apps.common.exceptions import ShopBaseError

BASE_DIR = Path(settings.BASE_DIR)

# Which other apps each app may import (CLAUDE.md section 4). Model references by label
# ("orders.Order") are not imports and are allowed. Keep this in step with CLAUDE.md.
ALLOWED_APP_IMPORTS = {
    "common": set(),
    "accounts": {"common"},
    "catalog": {"common"},
    "inventory": {"common", "catalog"},
    "cart": {"common", "catalog", "inventory"},
    # Leaf services: they never import orders (the order is referenced by label only).
    "payments": {"common"},
    "shipping": {"common"},
    # Orchestrates checkout, payment, fulfilment; reads the profile for customer emails.
    "orders": {"common", "accounts", "catalog", "inventory", "cart", "payments", "shipping"},
    "imports": {"common", "catalog", "inventory"},
    # Reads the database only through SQLAlchemy.
    "reports": {"common"},
}


def imported_modules(path: Path):
    """Absolute module names imported by a source file."""
    tree = ast.parse(path.read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
            yield node.module
        elif isinstance(node, ast.Import):
            yield from (alias.name for alias in node.names)


def source_files(package_dir: Path):
    return [path for path in package_dir.rglob("*.py") if "migrations" not in path.parts]


def test_every_app_has_a_dependency_rule():
    app_dirs = {path.parent.name for path in (BASE_DIR / "apps").glob("*/apps.py")}

    assert app_dirs == set(ALLOWED_APP_IMPORTS)


@pytest.mark.parametrize("app", sorted(ALLOWED_APP_IMPORTS))
def test_apps_import_only_what_the_dependency_rules_allow(app):
    allowed = ALLOWED_APP_IMPORTS[app] | {app}
    wrong = sorted(
        f"{path.relative_to(BASE_DIR)} imports {module}"
        for path in source_files(BASE_DIR / "apps" / app)
        for module in imported_modules(path)
        if module.startswith("apps.") and module.split(".")[1] not in allowed
    )

    assert wrong == []


def test_infrastructure_imports_no_business_app():
    wrong = sorted(
        f"{path.relative_to(BASE_DIR)} imports {module}"
        for path in source_files(BASE_DIR / "infrastructure")
        for module in imported_modules(path)
        if module.startswith("apps.") and not module.startswith("apps.common")
    )

    assert wrong == []


def project_exceptions():
    """Every public exception class defined in apps/ or infrastructure/ (outside migrations).

    Private ones (``_DryRunFinished`` in imports) are control flow inside one function: raised
    and caught there to roll a transaction back, never an error anyone else sees.
    """
    found = []
    for package in (apps, infrastructure):
        for module_info in pkgutil.walk_packages(package.__path__, f"{package.__name__}."):
            if ".migrations" in module_info.name:
                continue
            module = importlib.import_module(module_info.name)
            for name, cls in inspect.getmembers(module, inspect.isclass):
                if (
                    issubclass(cls, BaseException)
                    and cls.__module__ == module.__name__
                    and not name.startswith("_")
                ):
                    found.append(cls)
    return found


def test_every_project_exception_derives_from_shopbaseerror():
    wrong = [
        f"{cls.__module__}.{cls.__name__}"
        for cls in project_exceptions()
        if not issubclass(cls, ShopBaseError)
    ]

    assert wrong == []


def test_app_exceptions_live_in_the_apps_exceptions_module():
    wrong = [
        f"{cls.__module__}.{cls.__name__}"
        for cls in project_exceptions()
        if cls.__module__.startswith("apps.") and not cls.__module__.endswith(".exceptions")
    ]

    assert wrong == []
