"""Typed input for order services (decision D17)."""

from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator

from infrastructure.payments.gateways import SCENARIOS


class CheckoutCommand(BaseModel):
    """Everything needed to place an order from the customer's cart."""

    model_config = ConfigDict(frozen=True, str_strip_whitespace=True)

    # A random key printed into the checkout page; the same page submitted twice reuses it.
    checkout_key: UUID
    address_id: int = Field(gt=0)
    coupon_code: str = Field(default="", max_length=32)


class PayCommand(BaseModel):
    """Which gateway to pay with, and (test mode only) which outcome to simulate."""

    model_config = ConfigDict(frozen=True)

    gateway: str = Field(min_length=1, max_length=32)
    scenario: str = Field(default="approve", max_length=16)

    @field_validator("scenario")
    @classmethod
    def known_scenario(cls, value: str) -> str:
        if value not in {code for code, _label in SCENARIOS}:
            raise ValueError("unknown test scenario")
        return value
