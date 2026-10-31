"""Base class for ShopBase's own exceptions.

Each app defines its specific errors next to the code that raises them
(for example ``apps/accounts/exceptions.py``) and inherits from ``ShopBaseError``.
This keeps ``common`` free of domain knowledge while letting callers catch every
expected business error with a single ``except ShopBaseError``.
"""


class ShopBaseError(Exception):
    """An expected business-rule failure, as opposed to a programming error."""
