"""``get_gateway()``: the factory that turns a gateway code into a gateway object.

Which gateways exist is configuration (``settings.PAYMENT_GATEWAYS``: code -> class path and
options), so a gateway is added or removed in settings, without touching payment code.
"""

from typing import TYPE_CHECKING

from django.conf import settings
from django.core.exceptions import ImproperlyConfigured
from django.utils.module_loading import import_string

from apps.common.exceptions import ShopBaseError

from .gateways import PaymentGateway

if TYPE_CHECKING:
    from django_stubs_ext import StrOrPromise


class UnknownGatewayError(ShopBaseError, LookupError):
    """No gateway with this code in ``settings.PAYMENT_GATEWAYS``.

    Also a ``LookupError``, like ``KeyError``: an unknown key in a configured mapping.
    """


def _config(code: str) -> dict:
    try:
        return settings.PAYMENT_GATEWAYS[code]
    except KeyError:
        raise UnknownGatewayError(f"No payment gateway called {code!r}.") from None


def gateway_class(code: str) -> type[PaymentGateway]:
    """The class configured under ``code`` in ``settings.PAYMENT_GATEWAYS``, not built.

    Enough to read ``code`` and ``label``; building a gateway may need credentials or a
    connection (a real provider), which listing the choices must not depend on.

    Raises:
        UnknownGatewayError: no gateway has this code.
    """
    try:
        return import_string(_config(code)["class"])
    except ImportError as error:
        raise ImproperlyConfigured(f"PAYMENT_GATEWAYS[{code!r}]: {error}") from error


def get_gateway(code: str) -> PaymentGateway:
    """Build the gateway configured under ``code`` in ``settings.PAYMENT_GATEWAYS`` (Factory).

    Raises:
        UnknownGatewayError: no gateway has this code.
    """
    return gateway_class(code)(**_config(code).get("options", {}))


def gateway_choices() -> "list[tuple[str, StrOrPromise]]":
    """(code, label) for every configured gateway, for the payment form; labels are lazy
    translations, so they show in the viewer's language."""
    return [(code, gateway_class(code).label) for code in settings.PAYMENT_GATEWAYS]
