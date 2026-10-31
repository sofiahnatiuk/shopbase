"""Fixtures shared by integration tests."""

import itertools
from decimal import Decimal

import pytest

from apps.catalog.models import Category, Product
from infrastructure.database.engine import dispose_engines


@pytest.fixture
def make_category():
    def make(name="Tea", parent=None, **fields):
        return Category.objects.create(name=name, parent=parent, **fields)

    return make


@pytest.fixture
def make_product(make_category):
    numbers = itertools.count(1)
    default_category = None

    def make(name="Green tea", price="10.00", category=None, **fields):
        nonlocal default_category
        if category is None:
            default_category = default_category or make_category("General")
            category = default_category
        fields.setdefault("sku", f"SKU-{next(numbers)}")
        return Product.objects.create(name=name, price=Decimal(price), category=category, **fields)

    return make


@pytest.fixture(scope="session", autouse=True)
def close_reporting_connections(django_db_setup):
    """Reports talk to the test database through SQLAlchemy's own connection pool. Close it
    before pytest-django drops the test database, which fails while connections are open.
    (Depending on django_db_setup makes this run its teardown first.)"""
    yield
    dispose_engines()
