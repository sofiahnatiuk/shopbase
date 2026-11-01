"""Writes to the catalog from code (the admin edits products through model forms).

Used by product imports (CLAUDE.md section 4: "imports calls catalog/inventory services").
"""

import logging
from dataclasses import dataclass

from django.db import transaction

from .exceptions import ProductDataError
from .models import Category, Product
from .schemas import ProductUpsertCommand

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class UpsertResult:
    """The product after an upsert and what happened to it: created, updated or unchanged."""

    product: Product
    outcome: str  # "created", "updated" or "unchanged"


def _category(slug: str) -> Category:
    category = Category.objects.filter(slug=slug).first()
    if category is None:
        # Not created on the fly: a typo in a file would otherwise add junk categories.
        raise ProductDataError("category", f"no category with slug {slug!r}")
    return category


@transaction.atomic
def upsert_product(command: ProductUpsertCommand) -> UpsertResult:
    """Create the product with this SKU, or change only the fields the command sets."""
    sku = command.sku.strip().upper()  # the same normalisation as Product.save()
    product = Product.objects.select_for_update().filter(sku=sku).first()

    if product is None:
        if command.name is None:
            raise ProductDataError("name", "required for a new product")
        if command.price is None:
            raise ProductDataError("price", "required for a new product")
        if command.category_slug is None:
            raise ProductDataError("category", "required for a new product")
        product = Product.objects.create(
            sku=sku,
            name=command.name,
            description=command.description or "",
            price=command.price,
            category=_category(command.category_slug),
            is_active=True if command.is_active is None else command.is_active,
        )
        logger.info("Product created: sku=%s id=%s", sku, product.pk)
        return UpsertResult(product, "created")

    changes: dict[str, object] = {
        field: value
        for field, value in {
            "name": command.name,
            "description": command.description,
            "price": command.price,
            "is_active": command.is_active,
        }.items()
        if value is not None and getattr(product, field) != value
    }
    if command.category_slug is not None:
        category = _category(command.category_slug)
        if category.pk != product.category_id:
            changes["category"] = category
    if not changes:
        return UpsertResult(product, "unchanged")
    for field, value in changes.items():
        setattr(product, field, value)
    product.save(update_fields=[*changes, "updated_at"])
    logger.info("Product updated: sku=%s fields=%s", sku, ",".join(sorted(changes)))
    return UpsertResult(product, "updated")
