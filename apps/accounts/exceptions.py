"""Account errors."""

from apps.common.exceptions import ShopBaseError


class EmailAlreadyRegisteredError(ShopBaseError):
    """Raised when registering an email address that already belongs to an account."""

    def __init__(self, email: str) -> None:
        super().__init__("An account with this email address already exists.")
        # Kept on the exception for callers, but deliberately not in the message,
        # so it cannot leak into logs by accident (email addresses are personal data).
        self.email = email
