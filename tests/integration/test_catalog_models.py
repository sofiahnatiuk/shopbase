"""Catalog models: slugs, SKUs, constraints and the category tree checks."""

from decimal import Decimal

import pytest
from django.core.exceptions import ValidationError
from django.db import IntegrityError, connection, transaction
from django.db.models import ProtectedError

from apps.catalog.models import Product

pytestmark = pytest.mark.django_db


# --- slugs and SKUs --------------------------------------------------------------


def test_slug_is_generated_from_the_name(make_product):
    assert make_product(name="Green Tea Sencha").slug == "green-tea-sencha"


def test_cyrillic_names_keep_their_letters(make_product):
    assert make_product(name="Зелений чай").slug == "зелений-чай"


def test_duplicate_names_get_numbered_slugs(make_product):
    slugs = [make_product(name="Green tea").slug for _ in range(3)]

    assert slugs == ["green-tea", "green-tea-2", "green-tea-3"]


def test_sku_is_used_when_the_name_gives_no_slug(make_product):
    assert make_product(name="!!!", sku="tea-001").slug == "tea-001"


def test_a_given_slug_is_kept(make_product):
    assert make_product(name="Green tea", slug="sencha").slug == "sencha"


def test_renaming_keeps_the_slug_so_links_do_not_break(make_product):
    product = make_product(name="Green tea")
    product.name = "Sencha"
    product.save()

    assert product.slug == "green-tea"


def test_sku_is_stored_upper_case_and_unique(make_product):
    make_product(sku=" tea-1 ")

    assert Product.objects.get().sku == "TEA-1"
    with pytest.raises(IntegrityError), transaction.atomic():
        make_product(sku="Tea-1")


# --- constraints ------------------------------------------------------------------


@pytest.mark.parametrize("price", ["0.00", "-5.00"])
def test_database_rejects_non_positive_prices(make_product, price):
    with pytest.raises(IntegrityError), transaction.atomic():
        make_product(price=price)


def test_price_is_stored_as_exact_decimal(make_product):
    product = make_product(price="19.99")

    assert Product.objects.get(pk=product.pk).price == Decimal("19.99")


def test_category_with_products_cannot_be_deleted(make_category, make_product):
    tea = make_category("Tea")
    make_product(category=tea)

    with pytest.raises(ProtectedError):
        tea.delete()


def test_category_with_subcategories_cannot_be_deleted(make_category):
    tea = make_category("Tea")
    make_category("Green", parent=tea)

    with pytest.raises(ProtectedError):
        tea.delete()


def test_database_rejects_a_category_that_is_its_own_parent(make_category):
    tea = make_category("Tea")
    tea.parent_id = tea.pk

    with pytest.raises(IntegrityError), transaction.atomic():
        tea.save()


def test_clean_rejects_moving_a_category_below_its_own_subcategory(make_category):
    tea = make_category("Tea")
    green = make_category("Green", parent=tea)
    sencha = make_category("Sencha", parent=green)

    tea.parent = sencha
    with pytest.raises(ValidationError) as error:
        tea.full_clean()

    assert "parent" in error.value.message_dict


def test_clean_allows_a_valid_move(make_category):
    tea = make_category("Tea")
    drinks = make_category("Drinks")

    tea.parent = drinks
    tea.full_clean()


# --- search document ---------------------------------------------------------------


def test_search_document_is_computed_by_the_database(make_product):
    product = make_product(name="Green tea", sku="TEA-1", description="Fresh leaves")

    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT search_vector::text FROM catalog_product WHERE id = %s", [product.pk]
        )
        document = cursor.fetchone()[0]

    # Name and SKU carry weight A, the description weight B. PostgreSQL's parser splits the
    # SKU "TEA-1" into "tea" and "-1"; search input is split the same way, so SKU searches
    # still match (see test_full_text_search).
    assert "'green':1A" in document
    assert "'tea':2A,3A" in document
    assert "'-1':4A" in document
    assert "'fresh':5B" in document
