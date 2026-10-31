"""One import row, validated (decision D17: Pydantic between raw input and services)."""

from decimal import Decimal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from apps.catalog.schemas import ProductUpsertCommand


class ProductRow(BaseModel):
    """A product line from an import file. Empty cells mean "leave unchanged"."""

    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")

    sku: str = Field(min_length=1, max_length=64)
    name: str | None = Field(default=None, max_length=200)
    description: str | None = None
    price: Decimal | None = Field(default=None, gt=0, max_digits=12, decimal_places=2)
    category: str | None = Field(default=None, max_length=170)
    # Accepts true/false, 1/0, yes/no, on/off (Pydantic's boolean parsing).
    is_active: bool | None = None
    # The counted stock level; applied as an adjustment of the difference.
    on_hand: int | None = Field(default=None, ge=0)

    # Not "sku": an empty SKU is an error ("at least 1 character"), not "unchanged".
    @field_validator(
        "name", "description", "price", "category", "is_active", "on_hand", mode="before"
    )
    @classmethod
    def empty_means_unchanged(cls, value):
        if isinstance(value, str) and not value.strip():
            return None
        return value

    @field_validator("price", mode="before")
    @classmethod
    def dot_as_decimal_separator(cls, value):
        if isinstance(value, str) and "," in value:
            # "1,250" could be 1.25 or 1250; refuse rather than guess.
            raise ValueError("use a dot as the decimal separator, e.g. 12.50")
        if isinstance(value, float):
            raise ValueError("price must be written exactly, e.g. 12.50")
        return value

    def to_command(self) -> ProductUpsertCommand:
        return ProductUpsertCommand(
            sku=self.sku,
            name=self.name,
            description=self.description,
            price=self.price,
            category_slug=self.category,
            is_active=self.is_active,
        )
