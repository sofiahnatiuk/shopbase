"""Payment attempts and gateway calls. Used by orders in the phases of checkout:

- ``start_payment``  inside the caller's transaction (phase A): a PENDING attempt.
- ``call_gateway``   outside any transaction (phase B): the slow, external call. No database
                     writes and no locks held, so a slow gateway cannot block other customers.
- ``record_outcome`` inside the caller's transaction (phase C): stores the answer.
- ``refund``         outside any transaction: gateway call, then a short transaction.

This app returns a ``PaymentResult``; it never changes the order (orders decides).
"""

import logging
from dataclasses import dataclass
from decimal import Decimal

from django.db import transaction

from apps.common.clock import Clock, system_clock
from infrastructure.payments.factory import get_gateway
from infrastructure.payments.gateways import (
    ChargeRequest,
    GatewayError,
    GatewayResponse,
    PaymentGateway,
)

from .models import Payment

logger = logging.getLogger(__name__)

Status = Payment.Status


@dataclass(frozen=True)
class PaymentResult:
    """The outcome of a payment attempt (or refund) that ``orders`` acts on."""

    payment_id: int
    status: str
    failure_code: str = ""


@dataclass(frozen=True)
class GatewayOutcome:
    """The gateway's answer, or the fact that there was none (``response`` is None)."""

    response: GatewayResponse | None
    error: str = ""


def start_payment(
    order_id: int,
    amount: Decimal,
    currency: str,
    gateway: str,
    scenario: str = "",
    *,
    clock: Clock = system_clock,
) -> Payment:
    """A PENDING attempt for the order, or the one already pending.

    Reusing the pending attempt (and so its idempotency key) is what makes a double click, or
    pressing Pay again after a timeout, safe: the gateway sees the same request twice and
    answers it once. The caller must hold a lock on the order row.
    """
    pending = Payment.objects.filter(order_id=order_id, status=Status.PENDING).first()
    if pending is not None:
        return pending
    get_gateway(gateway)  # fail now, before anything is saved, if the code is unknown
    return Payment.objects.create(
        order_id=order_id,
        amount=amount,
        currency=currency,
        gateway=gateway,
        scenario=scenario,
        created_at=clock.now(),
    )


def call_gateway(payment: Payment, *, gateway: PaymentGateway | None = None) -> GatewayOutcome:
    """Ask the gateway to charge. Must be called outside a transaction (phase B)."""
    gateway = gateway or get_gateway(payment.gateway)
    request = ChargeRequest(
        amount=payment.amount,
        currency=payment.currency,
        idempotency_key=payment.idempotency_key,
        scenario=payment.scenario,
    )
    try:
        return GatewayOutcome(response=gateway.charge(request))
    except GatewayError as error:
        logger.warning("Gateway error: payment id=%s gateway=%s", payment.pk, payment.gateway)
        return GatewayOutcome(response=None, error=str(error))


def record_outcome(
    payment_id: int, outcome: GatewayOutcome, *, clock: Clock = system_clock
) -> PaymentResult:
    """Store the gateway's answer on the attempt (phase C, inside the caller's transaction).

    Idempotent: if the attempt was already completed (a resumed attempt finished first), the
    stored result is returned unchanged.
    """
    payment = Payment.objects.select_for_update().get(pk=payment_id)
    if payment.status == Status.PENDING:
        response = outcome.response
        if response is None:
            payment.status = Status.FAILED
            payment.failure_code = "gateway_error"
        else:
            payment.status = Status.SUCCEEDED if response.approved else Status.DECLINED
            payment.provider_reference = response.reference
            payment.failure_code = response.failure_code
        payment.completed_at = clock.now()
        payment.save(update_fields=["status", "provider_reference", "failure_code", "completed_at"])
        logger.info("Payment %s: id=%s order id=%s", payment.status, payment.pk, payment.order_id)
    return PaymentResult(payment.pk, payment.status, payment.failure_code)


def refund(
    payment_id: int, *, gateway: PaymentGateway | None = None, clock: Clock = system_clock
) -> PaymentResult:
    """Give the money back for a succeeded payment. Call outside a transaction.

    If the gateway fails, the payment stays SUCCEEDED and the error is logged for staff;
    calling again later is safe (same idempotency key).
    """
    payment = Payment.objects.get(pk=payment_id)
    if payment.status != Status.SUCCEEDED:
        return PaymentResult(payment.pk, payment.status, payment.failure_code)
    gateway = gateway or get_gateway(payment.gateway)
    try:
        reference = gateway.refund(
            payment.provider_reference, payment.amount, payment.idempotency_key
        )
    except GatewayError:
        logger.error("Refund failed, staff action needed: payment id=%s", payment.pk)
        return PaymentResult(payment.pk, payment.status, "refund_failed")
    with transaction.atomic():
        payment = Payment.objects.select_for_update().get(pk=payment_id)
        if payment.status == Status.SUCCEEDED:
            payment.status = Status.REFUNDED
            payment.refund_reference = reference
            payment.save(update_fields=["status", "refund_reference"])
            logger.info("Payment refunded: id=%s order id=%s", payment.pk, payment.order_id)
    return PaymentResult(payment.pk, payment.status, payment.failure_code)
