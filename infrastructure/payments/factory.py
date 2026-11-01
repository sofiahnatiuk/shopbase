"""``get_gateway()``: the factory that turns a gateway code into a gateway object.

Which gateways exist is configuration (``settings.PAYMENT_GATEWAYS``: code -> class path and
options), so a gateway is added or removed in settings, without touching payment code.
"""

from django.conf import settings
from django.core.exceptions import ImproperlyConfigured
from django.utils.module_loading import import_string

from apps.common.exceptions import ShopBaseError

from .gateways import PaymentGateway


class UnknownGatewayError(ShopBaseError, LookupError):
    """No gateway with this code in ``settings.PAYMENT_GATEWAYS``.

    Also a ``LookupError``, like ``KeyError``: an unknown key in a configured mapping.
    """


def get_gateway(code: str) -> PaymentGateway:
    """Build the gateway configured under ``code`` in ``settings.PAYMENT_GATEWAYS`` (Factory).

    Raises:
        UnknownGatewayError: no gateway has this code.
    """
    try:
        config = settings.PAYMENT_GATEWAYS[code]
    except KeyError:
        raise UnknownGatewayError(f"No payment gateway called {code!r}.") from None
    try:
        gateway_class = import_string(config["class"])
    except ImportError as error:
        raise ImproperlyConfigured(f"PAYMENT_GATEWAYS[{code!r}]: {error}") from error
    return gateway_class(**config.get("options", {}))


def gateway_choices() -> list[tuple[str, str]]:
    """(code, label) for every configured gateway, for the payment form."""
    return [(code, get_gateway(code).label) for code in settings.PAYMENT_GATEWAYS]
