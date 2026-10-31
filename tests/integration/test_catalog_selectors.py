"""Category tree (recursive CTEs) and product search."""

from datetime import timedelta
from decimal import Decimal

import pytest
from django.utils import timezone

from apps.catalog.models import Product
from apps.catalog.schemas import ProductQuery, ProductSort
from apps.catalog.selectors import (
    category_ancestor_ids,
    category_descendant_ids,
    category_path,
    search_products,
)

pytestmark = pytest.mark.django_db


def names(products):
    return [product.name for product in products]


@pytest.fixture
def tree(make_category):
    """Drinks > Tea > Green, and Drinks > Coffee. Snacks is separate."""
    drinks = make_category("Drinks")
    tea = make_category("Tea", parent=drinks)
    green = make_category("Green", parent=tea)
    coffee = make_category("Coffee", parent=drinks)
    snacks = make_category("Snacks")
    return {"drinks": drinks, "tea": tea, "green": green, "coffee": coffee, "snacks": snacks}


# --- category tree ---------------------------------------------------------------


def test_descendants_include_every_level(tree):
    ids = category_descendant_ids(tree["drinks"].pk)

    assert set(ids) == {tree[name].pk for name in ("drinks", "tea", "green", "coffee")}


def test_a_leaf_has_only_itself(tree):
    assert category_descendant_ids(tree["green"].pk) == [tree["green"].pk]


def test_path_runs_from_the_top_down_in_one_query(tree, django_assert_num_queries):
    with django_assert_num_queries(1):
        path = category_path(tree["green"].pk)

    assert [category.name for category in path] == ["Drinks", "Tea", "Green"]


def test_ancestors(tree):
    assert category_ancestor_ids(tree["green"].pk) == {
        tree["drinks"].pk,
        tree["tea"].pk,
        tree["green"].pk,
    }


def test_a_loop_in_the_data_does_not_hang_the_queries(tree):
    """Defence in depth: if bad data ever slips past clean(), the depth limit stops recursion."""
    tree["drinks"].parent = tree["green"]
    tree["drinks"].save()  # save() skips clean(), so this creates a loop

    assert set(category_descendant_ids(tree["drinks"].pk)) >= {tree["green"].pk}
    assert tree["green"].pk in category_ancestor_ids(tree["green"].pk)


# --- search and filters ----------------------------------------------------------


def test_only_active_products_are_listed(make_product):
    make_product(name="Visible")
    make_product(name="Hidden", is_active=False)

    assert names(search_products(ProductQuery())) == ["Visible"]


def test_category_filter_includes_subcategories(tree, make_product):
    make_product(name="Sencha", category=tree["green"])
    make_product(name="Earl Grey", category=tree["tea"])
    make_product(name="Espresso", category=tree["coffee"])

    found = search_products(ProductQuery(category_id=tree["tea"].pk, sort=ProductSort.NAME))

    assert names(found) == ["Earl Grey", "Sencha"]


def test_price_range_is_inclusive(make_product):
    for price in ("5.00", "10.00", "15.00", "20.00"):
        make_product(name=f"P{price}", price=price)

    query = ProductQuery(
        min_price=Decimal("10.00"), max_price=Decimal("15.00"), sort=ProductSort.PRICE_ASC
    )
    assert names(search_products(query)) == ["P10.00", "P15.00"]


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("tea", {"Green tea", "Black tea"}),
        ("green tea", {"Green tea"}),  # every word must match
        ("tea -black", {"Green tea"}),  # minus excludes
        ('"black tea"', {"Black tea"}),  # quoted phrase
        ("TEA-7", {"Black tea"}),  # SKU
        ("чай", {"Зелений чай"}),  # Cyrillic
        ("leaves", {"Green tea"}),  # description
        ("coffee", set()),
    ],
)
def test_full_text_search(make_product, text, expected):
    make_product(name="Green tea", description="Fresh leaves")
    make_product(name="Black tea", sku="TEA-7")
    make_product(name="Зелений чай")

    assert set(names(search_products(ProductQuery(text=text)))) == expected


@pytest.mark.parametrize("text", ['"', "(", "-", "&|!", "tea:*"])
def test_odd_search_input_never_raises(make_product, text):
    make_product(name="Green tea")

    list(search_products(ProductQuery(text=text)))


def test_name_matches_rank_above_description_matches(make_product):
    make_product(name="Teapot", description="For green tea")
    make_product(name="Green tea", description="Loose leaves")

    assert names(search_products(ProductQuery(text="green"))) == ["Green tea", "Teapot"]


def test_default_order_without_search_is_newest_first(make_product):
    old = make_product(name="Old")
    make_product(name="New")
    Product.objects.filter(pk=old.pk).update(created_at=timezone.now() - timedelta(days=1))

    assert names(search_products(ProductQuery())) == ["New", "Old"]


@pytest.mark.parametrize(
    ("sort", "expected"),
    [
        (ProductSort.PRICE_ASC, ["B", "A", "C"]),
        (ProductSort.PRICE_DESC, ["C", "A", "B"]),
        (ProductSort.NAME, ["A", "B", "C"]),
    ],
)
def test_sorting(make_product, sort, expected):
    make_product(name="A", price="20.00")
    make_product(name="B", price="10.00")
    make_product(name="C", price="30.00")

    assert names(search_products(ProductQuery(sort=sort))) == expected


def test_equal_prices_have_a_stable_order(make_product):
    """Without a tiebreaker, pages could show a product twice or skip it."""
    for number in range(5):
        make_product(name=f"Same {number}", price="10.00")

    first = names(search_products(ProductQuery(sort=ProductSort.PRICE_ASC)))
    second = names(search_products(ProductQuery(sort=ProductSort.PRICE_ASC)))

    assert first == second == [f"Same {number}" for number in range(5)]


def test_listing_costs_two_queries_however_many_products(
    tree, make_product, django_assert_num_queries
):
    for number in range(10):
        make_product(name=f"Tea {number}", category=tree["green"])

    # One for the products with their categories, one for all their images.
    with django_assert_num_queries(2):
        # Touching the category and image of every row must not trigger extra queries (N+1).
        [(p.category.name, p.main_image) for p in search_products(ProductQuery())]
