"""Read queries for the catalog: the category tree and product search."""

from django.contrib.postgres.search import SearchQuery, SearchRank
from django.db import connection
from django.db.models import F, QuerySet

from .models import Category, Product
from .schemas import ProductQuery, ProductSort

# Stops a recursive query if the tree ever contains a loop despite the checks in
# Category.clean(); real trees are a few levels deep.
MAX_CATEGORY_DEPTH = 20

# Recursive CTEs: the ORM cannot express "follow parent_id to any depth" in one query.
# Both are parameterised; the only values are ids and the depth limit.
_DESCENDANTS_SQL = """
    WITH RECURSIVE tree (id, depth) AS (
        SELECT id, 0 FROM catalog_category WHERE id = %s
        UNION ALL
        SELECT child.id, tree.depth + 1
        FROM catalog_category AS child
        JOIN tree ON child.parent_id = tree.id
        WHERE tree.depth < %s
    )
    SELECT id FROM tree
"""

_ANCESTORS_SQL = """
    WITH RECURSIVE chain (id, name, slug, parent_id, depth) AS (
        SELECT id, name, slug, parent_id, 0 FROM catalog_category WHERE id = %s
        UNION ALL
        SELECT parent.id, parent.name, parent.slug, parent.parent_id, chain.depth + 1
        FROM catalog_category AS parent
        JOIN chain ON parent.id = chain.parent_id
        WHERE chain.depth < %s
    )
    SELECT id, name, slug, parent_id FROM chain ORDER BY depth DESC
"""


def category_descendant_ids(category_id: int) -> list[int]:
    """The category's id plus the ids of all its subcategories, at any depth."""
    with connection.cursor() as cursor:
        cursor.execute(_DESCENDANTS_SQL, [category_id, MAX_CATEGORY_DEPTH])
        return [row[0] for row in cursor.fetchall()]


def category_path(category_id: int) -> list[Category]:
    """The chain from the top-level category down to this one, for breadcrumbs. One query."""
    return list(Category.objects.raw(_ANCESTORS_SQL, [category_id, MAX_CATEGORY_DEPTH]))


def category_ancestor_ids(category_id: int) -> set[int]:
    """The category's id plus the ids of all its parents."""
    return {category.pk for category in category_path(category_id)}


def search_products(query: ProductQuery) -> QuerySet[Product]:
    """Active products matching the query, in the requested order.

    The category is loaded in the same query (``select_related``) and the images in one
    extra query for the whole page (``prefetch_related``), so the number of queries does
    not grow with the number of products shown.
    """
    products = (
        Product.objects.filter(is_active=True)
        # "stock" is the inventory app's one-to-one relation, joined by name so pages can
        # show availability without a query per product. Catalog code never imports
        # inventory; this relation name is its only knowledge of it.
        .select_related("category", "stock")
        .prefetch_related("images")
    )

    if query.category_id is not None:
        products = products.filter(category_id__in=category_descendant_ids(query.category_id))
    if query.min_price is not None:
        products = products.filter(price__gte=query.min_price)
    if query.max_price is not None:
        products = products.filter(price__lte=query.max_price)

    sort = query.sort
    if query.text:
        # "websearch" understands what people type into search boxes: several words
        # (all must match), "quoted phrases" and -excluded words. It never raises a
        # syntax error on odd input, unlike the raw tsquery syntax.
        search = SearchQuery(query.text, config="simple", search_type="websearch")
        products = products.filter(search_vector=search).annotate(
            rank=SearchRank(F("search_vector"), search)
        )
        sort = sort or ProductSort.RELEVANCE
    elif sort is None or sort is ProductSort.RELEVANCE:
        # Relevance means nothing without search words.
        sort = ProductSort.NEWEST

    # The id is a tiebreaker: without a total order, rows with equal prices could swap
    # places between page requests and appear on two pages or none.
    order = {
        ProductSort.RELEVANCE: ["-rank", "-id"],
        ProductSort.NEWEST: ["-created_at", "-id"],
        ProductSort.PRICE_ASC: ["price", "id"],
        ProductSort.PRICE_DESC: ["-price", "-id"],
        ProductSort.NAME: ["name", "id"],
    }[sort]
    return products.order_by(*order)
