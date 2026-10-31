"""Typed input for cart services (decision D17)."""

from django.conf import settings
from pydantic import BaseModel, ConfigDict, Field, field_validator


class CartLineCommand(BaseModel):
    """Add ``quantity`` units of a product, or set a line to ``quantity`` (0 removes it)."""

    model_config = ConfigDict(frozen=True)

    product_id: int = Field(gt=0)
    quantity: int = Field(ge=0)

    @field_validator("quantity")
    @classmethod
    def within_cart_limit(cls, value: int) -> int:
        # Read when validating, not at import, so tests can override the setting.
        if value > settings.CART_MAX_QUANTITY:
            raise ValueError(f"at most {settings.CART_MAX_QUANTITY} units per product")
        return value
