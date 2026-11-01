"""Payment gateways (Strategy pattern).

Every gateway offers the same two operations, ``charge`` and ``refund``, so the payment
service calls whichever one the customer chose without knowing which it is. The two test
gateways behave differently on purpose, like real providers would:

- ``TestCardGateway``: the outcome is whatever test scenario the customer picked.
- ``TestWalletGateway``: a prepaid wallet; it also declines payments above its balance.

Both are deterministic: the same idempotency key always gives the same reference, which is
how a real provider recognises a repeated request and does not charge twice. What they share
(the test scenarios, references) lives once in ``TestModeGateway``; each subclass sets its
names and may decline more charges through one hook (Template Method).
"""

from dataclasses import dataclass
from decimal import Decimal
from typing import TYPE_CHECKING, ClassVar, Protocol
from uuid import UUID

from django.utils.translation import gettext_lazy as _

from apps.common.exceptions import ShopBaseError

if TYPE_CHECKING:
    # Only in the type stubs (dev dependency): a str or a lazy translation.
    from django_stubs_ext import StrOrPromise

# What the customer can choose in test mode. Real gateways would not have this.
SCENARIOS = [
    ("approve", _("Approve")),
    ("decline", _("Decline (insufficient funds)")),
    ("error", _("Gateway error")),
]


@dataclass(frozen=True)
class ChargeRequest:
    """What a gateway is asked to charge. ``scenario`` picks the test outcome."""

    amount: Decimal
    currency: str
    idempotency_key: UUID
    scenario: str


@dataclass(frozen=True)
class GatewayResponse:
    """A gateway's answer to a charge: approved or not, its reference and a failure code."""

    approved: bool
    reference: str  # the provider's id for this charge
    failure_code: str = ""


class GatewayError(ShopBaseError):
    """The gateway gave no usable answer (outage, error response)."""


class PaymentGateway(Protocol):
    """What every payment gateway offers (Strategy pattern): charge and refund."""

    code: ClassVar[str]
    label: "ClassVar[StrOrPromise]"

    def charge(self, request: ChargeRequest) -> GatewayResponse: ...

    def refund(self, reference: str, amount: Decimal, idempotency_key: UUID) -> str:
        """Return the refund's reference. Raises GatewayError if it could not be done."""
        ...


class TestModeGateway:
    """What the test-mode gateways share: the customer's scenario decides the answer.

    ``charge()`` is a template method: "error" raises ``GatewayError``, "decline" or a charge
    the subclass refuses in ``_declines()`` is declined, anything else is approved. References
    are derived from the idempotency key, so a repeated request gets the same reference.
    """

    __test__ = False  # "Test" in the name is not a pytest test class
    code: ClassVar[str]
    label: "ClassVar[StrOrPromise]"
    reference_prefix: ClassVar[str]
    refund_prefix: ClassVar[str]
    decline_code: ClassVar[str]
    unavailable_message: ClassVar[str]

    def charge(self, request: ChargeRequest) -> GatewayResponse:
        if request.scenario == "error":
            raise GatewayError(self.unavailable_message)
        reference = f"{self.reference_prefix}_{request.idempotency_key.hex[:16]}"
        if request.scenario == "decline" or self._declines(request):
            return GatewayResponse(False, reference, self.decline_code)
        return GatewayResponse(True, reference)

    def _declines(self, request: ChargeRequest) -> bool:
        """Hook: decline a charge the customer asked to approve. The default declines none."""
        return False

    def refund(self, reference: str, amount: Decimal, idempotency_key: UUID) -> str:
        return f"{self.refund_prefix}_{idempotency_key.hex[:16]}"


class TestCardGateway(TestModeGateway):
    """A card gateway for test mode: the chosen scenario decides the answer."""

    code = "test_card"
    label = _("Card (test mode)")
    reference_prefix = "card"
    refund_prefix = "refund"
    decline_code = "insufficient_funds"
    unavailable_message = "The card gateway did not respond."


class TestWalletGateway(TestModeGateway):
    """A wallet gateway for test mode: also declines a charge above its balance."""

    code = "test_wallet"
    label = _("Wallet (test mode)")
    reference_prefix = "wallet"
    refund_prefix = "wallet_refund"
    decline_code = "insufficient_balance"
    unavailable_message = "The wallet service did not respond."

    def __init__(self, balance: Decimal = Decimal("500.00")):
        self.balance = balance

    def _declines(self, request: ChargeRequest) -> bool:
        return request.amount > self.balance
