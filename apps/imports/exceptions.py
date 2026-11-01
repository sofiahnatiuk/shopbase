"""Import errors."""

from apps.common.exceptions import ShopBaseError


class ImportFileError(ShopBaseError):
    """The file as a whole cannot be imported (wrong type, too big, missing ``sku`` column...)."""
