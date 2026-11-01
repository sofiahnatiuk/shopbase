"""Order errors. Messages that reach customers or staff are lazy translations, so ``str()``
gives them in the language active where they are shown, not where they were raised."""

from django.utils.text import format_lazy
from django.utils.translation import gettext_lazy as _

from apps.common.exceptions import ShopBaseError

from .models import Order


def _status_label(status: str):
    return Order.Status(status).label


class InvalidStatusTransition(ShopBaseError):
    """A status change the transition table does not allow."""

    def __init__(self, current: str, requested: str) -> None:
        self.current = current
        self.requested = requested
        super().__init__(
            format_lazy(
                _("An order cannot go from “{current}” to “{requested}”."),
                current=_status_label(current),
                requested=_status_label(requested),
            )
        )


class CheckoutError(ShopBaseError):
    """Base for reasons an order cannot be placed. ``str()`` is safe to show to customers."""


class EmptyCartError(CheckoutError):
    """Checkout with an empty cart."""


class CartNotReadyError(CheckoutError):
    """Some cart lines are unavailable or exceed the stock; the cart page shows which."""


class AddressNotFoundError(CheckoutError):
    """The chosen delivery address is not one of the customer's."""


class CouponNotUsableError(CheckoutError):
    """The coupon cannot be applied; ``rejection`` says why."""

    def __init__(self, rejection) -> None:
        self.rejection = rejection
        super().__init__(f"The coupon cannot be used ({rejection}).")


class OrderNotCancellableError(ShopBaseError):
    """The order is past the point where it can be cancelled."""


class OrderNotPayableError(ShopBaseError):
    """The order is already paid or cancelled."""

    def __init__(self, status: str) -> None:
        self.status = status
        super().__init__(
            format_lazy(
                _("An order with status “{status}” cannot be paid."), status=_status_label(status)
            )
        )


class OrderNotFulfillableError(ShopBaseError):
    """Pack/ship/deliver asked for an order in the wrong status (e.g. not paid yet)."""

    def __init__(self, status: str) -> None:
        self.status = status
        super().__init__(
            format_lazy(
                _("This cannot be done for an order with status “{status}”."),
                status=_status_label(status),
            )
        )
