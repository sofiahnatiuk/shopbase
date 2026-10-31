"""Typed input for order services (decision D17)."""

from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class CheckoutCommand(BaseModel):
    """Everything needed to place an order from the customer's cart."""

    model_config = ConfigDict(frozen=True, str_strip_whitespace=True)

    # A random key printed into the checkout page; the same page submitted twice reuses it.
    checkout_key: UUID
    address_id: int = Field(gt=0)
    coupon_code: str = Field(default="", max_length=32)
