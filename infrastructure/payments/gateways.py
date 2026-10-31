"""Payment gateways (Strategy pattern).

Every gateway offers the same two operations, ``charge`` and ``refund``, so the payment
service calls whichever one the customer chose without knowing which it is. The two test
gateways behave differently on purpose, like real providers would:

- ``TestCardGateway``: the outcome is whatever test scenario the customer picked.
- ``TestWalletGateway``: a prepaid wallet; it also declines payments above its balance.

Both are deterministic: the same idempotency key always gives the same reference, which is
how a real provider recognises a repeated request and does not charge twice.
"""

from dataclasses import dataclass
from decimal import Decimal
from typing import ClassVar, Protocol
from uuid import UUID

from django.utils.translation import gettext_lazy as _

from apps.common.exceptions import ShopBaseError

# What the customer can choose in test mode. Real gateways would not have this.
SCENARIOS = [
    ("approve", _("Approve")),
    ("decline", _("Decline (insufficient funds)")),
    ("error", _("Gateway error")),
]


@dataclass(frozen=True)
class ChargeRequest:
    amount: Decimal
    currency: str
    idempotency_key: UUID
    scenario: str


@dataclass(frozen=True)
class GatewayResponse:
    approved: bool
    reference: str  # the provider's id for this charge
    failure_code: str = ""


class GatewayError(ShopBaseError):
    """The gateway gave no usable answer (outage, error response)."""


class PaymentGateway(Protocol):
    code: ClassVar[str]
    label: ClassVar[str]

    def charge(self, request: ChargeRequest) -> GatewayResponse: ...

    def refund(self, reference: str, amount: Decimal, idempotency_key: UUID) -> str:
        """Return the refund's reference. Raises GatewayError if it could not be done."""
        ...


class TestCardGateway:
    __test__ = False  # "Test" in the name is not a pytest test class
    code = "test_card"
    label = _("Card (test mode)")

    def charge(self, request: ChargeRequest) -> GatewayResponse:
        if request.scenario == "error":
            raise GatewayError("The card gateway did not respond.")
        reference = f"card_{request.idempotency_key.hex[:16]}"
        if request.scenario == "decline":
            return GatewayResponse(False, reference, "insufficient_funds")
        return GatewayResponse(True, reference)

    def refund(self, reference: str, amount: Decimal, idempotency_key: UUID) -> str:
        return f"refund_{idempotency_key.hex[:16]}"


class TestWalletGateway:
    __test__ = False  # "Test" in the name is not a pytest test class
    code = "test_wallet"
    label = _("Wallet (test mode)")

    def __init__(self, balance: Decimal = Decimal("500.00")):
        self.balance = balance

    def charge(self, request: ChargeRequest) -> GatewayResponse:
        if request.scenario == "error":
            raise GatewayError("The wallet service did not respond.")
        reference = f"wallet_{request.idempotency_key.hex[:16]}"
        if request.scenario == "decline" or request.amount > self.balance:
            return GatewayResponse(False, reference, "insufficient_balance")
        return GatewayResponse(True, reference)

    def refund(self, reference: str, amount: Decimal, idempotency_key: UUID) -> str:
        return f"wallet_refund_{idempotency_key.hex[:16]}"
