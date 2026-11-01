"""Typed input for catalog queries (decision D17)."""

from decimal import Decimal
from enum import StrEnum
from typing import Self

from pydantic import BaseModel, ConfigDict, Field, model_validator


class ProductSort(StrEnum):
    """The orders the product list can be sorted in; the values appear in URLs."""

    # The values appear in URLs (?sort=price), so they stay short and stable.
    RELEVANCE = "relevance"
    NEWEST = "newest"
    PRICE_ASC = "price"
    PRICE_DESC = "-price"
    NAME = "name"


class ProductQuery(BaseModel):
    """What the customer asked the product list for. Every part is optional."""

    model_config = ConfigDict(frozen=True, str_strip_whitespace=True)

    text: str = Field(default="", max_length=200)
    category_id: int | None = None
    # Same precision as Product.price; Decimal, never float (D6).
    min_price: Decimal | None = Field(default=None, ge=0, max_digits=12, decimal_places=2)
    max_price: Decimal | None = Field(default=None, ge=0, max_digits=12, decimal_places=2)
    sort: ProductSort | None = None

    @model_validator(mode="after")
    def price_range_is_ordered(self) -> Self:
        if (
            self.min_price is not None
            and self.max_price is not None
            and self.min_price > self.max_price
        ):
            raise ValueError("min_price must not be greater than max_price")
        return self


class ProductUpsertCommand(BaseModel):
    """Create or update the product with this SKU. ``None`` means "leave unchanged" for an
    existing product; a new product needs name, price and category."""

    model_config = ConfigDict(frozen=True, str_strip_whitespace=True)

    sku: str = Field(min_length=1, max_length=64)
    name: str | None = Field(default=None, min_length=1, max_length=200)
    description: str | None = None
    price: Decimal | None = Field(default=None, gt=0, max_digits=12, decimal_places=2)
    category_slug: str | None = Field(default=None, min_length=1, max_length=170)
    is_active: bool | None = None
