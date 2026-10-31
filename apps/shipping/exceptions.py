from apps.common.exceptions import ShopBaseError


class InvalidShipmentTransition(ShopBaseError):
    def __init__(self, current: str, requested: str) -> None:
        self.current = current
        self.requested = requested
        super().__init__(f"A shipment cannot go from {current} to {requested}.")
