"""A payment gateway for tests: answers as told and records every call."""

import threading
from dataclasses import dataclass, field

from infrastructure.payments.gateways import ChargeRequest, GatewayError, GatewayResponse


@dataclass
class FakeGateway:
    """``outcome`` is "approve", "decline" or "error". ``during_charge`` runs inside the
    charge call, i.e. while the real gateway would be busy: tests use it to make something
    happen at that moment (the expiry job, a customer cancelling in another tab)."""

    outcome: str = "approve"
    refund_fails: bool = False
    during_charge: object = None
    charges: list[ChargeRequest] = field(default_factory=list)
    refunds: list[str] = field(default_factory=list)
    _lock: threading.Lock = field(default_factory=threading.Lock, repr=False)

    code = "fake"
    label = "Fake gateway"

    def charge(self, request: ChargeRequest) -> GatewayResponse:
        with self._lock:
            self.charges.append(request)
        if self.during_charge is not None:
            self.during_charge()
        if self.outcome == "error":
            raise GatewayError("fake outage")
        reference = f"fake_{request.idempotency_key.hex[:12]}"
        if self.outcome == "decline":
            return GatewayResponse(False, reference, "insufficient_funds")
        return GatewayResponse(True, reference)

    def refund(self, reference, amount, idempotency_key) -> str:
        if self.refund_fails:
            raise GatewayError("fake refund outage")
        self.refunds.append(reference)
        return f"fake_refund_{idempotency_key.hex[:12]}"
