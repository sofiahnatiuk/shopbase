from apps.common.exceptions import ShopBaseError


class InvalidStatusTransition(ShopBaseError):
    """A status change the transition table does not allow."""

    def __init__(self, current: str, requested: str) -> None:
        self.current = current
        self.requested = requested
        super().__init__(f"An order cannot go from {current} to {requested}.")


class CheckoutError(ShopBaseError):
    """Base for reasons an order cannot be placed. ``str()`` is safe to show to customers."""


class EmptyCartError(CheckoutError):
    pass


class CartNotReadyError(CheckoutError):
    """Some cart lines are unavailable or exceed the stock; the cart page shows which."""


class AddressNotFoundError(CheckoutError):
    pass


class CouponNotUsableError(CheckoutError):
    def __init__(self, rejection) -> None:
        self.rejection = rejection
        super().__init__(f"The coupon cannot be used ({rejection}).")


class OrderNotCancellableError(ShopBaseError):
    pass


class OrderNotPayableError(ShopBaseError):
    """The order is already paid or cancelled."""

    def __init__(self, status: str) -> None:
        self.status = status
        super().__init__(f"An order that is {status} cannot be paid.")


class OrderNotFulfillableError(ShopBaseError):
    """Pack/ship/deliver asked for an order in the wrong status (e.g. not paid yet)."""

    def __init__(self, status: str) -> None:
        self.status = status
        super().__init__(f"This cannot be done for an order that is {status}.")
