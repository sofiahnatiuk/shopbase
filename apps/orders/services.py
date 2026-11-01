"""Placing, paying for and cancelling orders.

Lock order, to avoid deadlocks: order row -> cart row -> stock rows -> reservation rows.
Every function takes the locks it needs in that order (placing an order locks no existing
order, so it starts at the cart). Inventory takes the last two itself, in product-id order.
"""

import logging
import secrets
import uuid

from django.conf import settings
from django.db import transaction
from django.utils.translation import gettext_lazy as _
from django.utils.translation import gettext_noop

from apps.cart.selectors import get_cart_summary
from apps.cart.services import lock_cart, remove_purchased
from apps.common.clock import Clock, system_clock
from apps.inventory.exceptions import ReservationNotActiveError
from apps.inventory.models import Reservation
from apps.inventory.services import (
    commit_reservation,
    expire_reservations,
    release_reservation,
    reserve,
    return_sold_units,
)
from apps.payments import services as payments
from apps.payments.models import Payment
from apps.payments.services import PaymentResult
from apps.shipping import services as shipping
from apps.shipping.services import DeliveryAddress, create_shipment

from .exceptions import (
    AddressNotFoundError,
    CartNotReadyError,
    CheckoutError,
    CouponNotUsableError,
    EmptyCartError,
    OrderNotCancellableError,
    OrderNotFulfillableError,
    OrderNotPayableError,
)
from .models import Order, OrderItem
from .pricing import quote
from .schemas import CheckoutCommand, PayCommand
from .status import change_status, record_placed

logger = logging.getLogger(__name__)

Status = Order.Status

# No 0/O, 1/I/L or U: order numbers are read out on the phone and typed from emails.
_NUMBER_ALPHABET = "23456789ABCDEFGHJKMNPQRSTVWXYZ"


def new_order_number() -> str:
    """A random number such as "SB-7K3M-9Q2X": 30^8 (about 6.6e11) possibilities, so numbers
    cannot be guessed and do not reveal how many orders the shop has."""
    while True:
        chars = "".join(secrets.choice(_NUMBER_ALPHABET) for _ in range(8))
        number = f"SB-{chars[:4]}-{chars[4:]}"
        # A repeat is astronomically unlikely; the unique constraint would still catch it.
        if not Order.objects.filter(number=number).exists():
            return number


@transaction.atomic
def place_order(user, command: CheckoutCommand, *, clock: Clock = system_clock) -> Order:
    """Phase 1 of checkout: reserve the stock and create the order, awaiting payment.

    Everything happens in one transaction: if any step fails (stock taken by someone else a
    moment ago, a coupon that expired), nothing is reserved and no order exists.
    Submitting the same checkout page again returns the order it already created.

    Raises:
        CheckoutError: a problem the customer can fix (a subclass says which).
        InsufficientStockError: stock ran out since the cart was shown (from inventory).
    """
    # The cart lock also serialises two submits of the same page: the second one waits here,
    # then finds the first one's order below.
    lock_cart(user)
    existing = Order.objects.filter(checkout_key=command.checkout_key).first()
    if existing is not None:
        if existing.user_id != user.pk:
            raise CheckoutError(_("This checkout page is not valid any more. Please try again."))
        return existing

    address = user.addresses.filter(pk=command.address_id).first()
    if address is None:
        raise AddressNotFoundError(_("Choose one of your delivery addresses."))

    cart = get_cart_summary(user)
    if not cart.lines:
        raise EmptyCartError(_("Your cart is empty."))
    if not cart.can_checkout:
        raise CartNotReadyError(_("Some products in your cart need your attention first."))

    price = quote(cart.subtotal, command.coupon_code, clock=clock)
    if price.coupon_rejection is not None:
        # The customer typed a code and expects the discount: stop rather than charge more.
        raise CouponNotUsableError(price.coupon_rejection)

    token = uuid.uuid4()
    reserve({line.product.pk: line.quantity for line in cart.lines}, token=token, clock=clock)

    order = Order.objects.create(
        number=new_order_number(),
        user=user,
        currency=settings.SHOP_CURRENCY,
        subtotal=price.subtotal,
        discount_total=price.discount,
        total=price.total,
        coupon_code=price.coupon_code,
        reservation_token=token,
        checkout_key=command.checkout_key,
        placed_at=clock.now(),
    )
    OrderItem.objects.bulk_create(
        OrderItem(
            order=order,
            product=line.product,
            product_name=line.product.name,
            sku=line.product.sku,
            unit_price=line.unit_price,
            quantity=line.quantity,
            line_total=line.line_total,
        )
        for line in cart.lines
    )
    create_shipment(
        order.pk,
        DeliveryAddress(
            recipient_name=address.recipient_name,
            line1=address.line1,
            line2=address.line2,
            city=address.city,
            postal_code=address.postal_code,
            country=address.country,
        ),
    )
    record_placed(order, clock=clock, actor=user)
    # The cart is kept until payment succeeds (D26): a declined payment can be retried.
    logger.info("Order placed: number=%s user id=%s", order.number, user.pk)
    return order


@transaction.atomic
def cancel_order(order: Order, *, reason: str, actor=None, clock: Clock = system_clock) -> None:
    """Cancel an order that is still waiting for payment and put its stock back on sale."""
    order = Order.objects.select_for_update().get(pk=order.pk)
    if order.status != Status.PENDING_PAYMENT:
        raise OrderNotCancellableError(_("Only orders awaiting payment can be cancelled."))
    release_reservation(order.reservation_token)
    _cancel(order, reason=reason, actor=actor, clock=clock)
    logger.info("Order cancelled: number=%s", order.number)


def cancel_expired_orders(*, clock: Clock = system_clock) -> list[str]:
    """Cancel unpaid orders whose reservation ran out. Returns their numbers (D11).

    First inventory expires overdue reservations; then every order still awaiting payment
    whose reservation is expired is cancelled. Looking at all expired reservations (not only
    the ones expired just now) also repairs orders left behind if an earlier run stopped
    between the two steps.
    """
    expire_reservations(clock=clock)
    expired_tokens = Reservation.objects.filter(status=Reservation.Status.EXPIRED).values("token")
    candidates = list(
        Order.objects.filter(
            status=Status.PENDING_PAYMENT, reservation_token__in=expired_tokens
        ).values_list("pk", flat=True)
    )

    cancelled = []
    for order_id in candidates:
        with transaction.atomic():
            order = Order.objects.select_for_update().get(pk=order_id)
            if order.status != Status.PENDING_PAYMENT:  # paid or cancelled meanwhile
                continue
            _cancel(order, reason=gettext_noop("Payment time ran out"), clock=clock)
            cancelled.append(order.number)
    if cancelled:
        logger.info("Expired orders cancelled: %s", len(cancelled))
    return cancelled


def pay_order(
    order: Order, command: PayCommand, *, gateway=None, clock: Clock = system_clock
) -> PaymentResult:
    """Pay for an order: phases 2 and 3 of checkout (CLAUDE.md section 6).

    A. One transaction: lock the order (it must await payment), start a payment attempt or
       resume the pending one (same idempotency key, so a double click charges once).
    B. No transaction: the gateway call. Nothing is locked while waiting for it.
    C. One transaction: lock the order and the cart, record the answer. Approved: sell the
       reserved stock, mark the order PAID, take the bought items out of the cart. Declined or
       failed: nothing else changes; the stock stays reserved for a retry until expiry (D11).
    D. If the money arrived but the order can no longer be fulfilled (the reservation expired,
       or the order was cancelled while the gateway was busy): refund, outside a transaction.

    ``gateway`` lets tests pass a fake; normally the factory picks it from the payment.
    """
    # Phase A
    with transaction.atomic():
        locked = Order.objects.select_for_update().get(pk=order.pk)
        if locked.status != Status.PENDING_PAYMENT:
            raise OrderNotPayableError(locked.status)
        payment = payments.start_payment(
            locked.pk, locked.total, locked.currency, command.gateway, command.scenario, clock=clock
        )

    # Phase B
    outcome = payments.call_gateway(payment, gateway=gateway)

    # Phase C
    must_refund = False
    with transaction.atomic():
        locked = Order.objects.select_for_update().get(pk=order.pk)
        lock_cart(locked.user)
        result = payments.record_outcome(payment.pk, outcome, clock=clock)
        if result.status == Payment.Status.SUCCEEDED:
            must_refund = not _fulfil_paid_order(locked, clock=clock)

    # Phase D
    if must_refund:
        return payments.refund(payment.pk, gateway=gateway, clock=clock)
    return result


def _fulfil_paid_order(order: Order, *, clock: Clock) -> bool:
    """Called with the order locked, after a payment succeeded. False if it must be refunded."""
    if order.status in (Status.PAID, Status.SHIPPED, Status.DELIVERED):
        return True  # a resumed attempt already did this
    if order.status == Status.CANCELLED:
        logger.warning("Payment for a cancelled order, refunding: number=%s", order.number)
        return False
    try:
        commit_reservation(order.reservation_token)
    except ReservationNotActiveError:
        # The expiry job released the stock before the money arrived; it may be sold already.
        _cancel(
            order,
            reason=gettext_noop("Paid after the reservation expired; payment refunded"),
            clock=clock,
        )
        logger.warning("Paid after expiry, refunding: number=%s", order.number)
        return False
    change_status(order, Status.PAID, reason=gettext_noop("Payment received"), clock=clock)
    remove_purchased(order.user, dict(order.items.values_list("product_id", "quantity")))
    logger.info("Order paid: number=%s", order.number)
    return True


def _cancel(order: Order, *, reason: str, actor=None, clock: Clock) -> None:
    """Every cancellation: the order and its shipment, in the caller's transaction."""
    change_status(order, Status.CANCELLED, reason=reason, actor=actor, clock=clock)
    shipping.cancel_shipment(order.pk, clock=clock)


# --- staff: fulfilment and cancelling paid orders -------------------------------------
#
# Called from the admin. Each locks the order row first (lock order: order -> shipment /
# stock), checks the status through the transition tables and records the staff member.


def _lock(order: Order) -> Order:
    return Order.objects.select_for_update().get(pk=order.pk)


@transaction.atomic
def pack_order(order: Order, *, actor, clock: Clock = system_clock) -> None:
    """Warehouse step: the parcel is packed. The order's status does not change."""
    order = _lock(order)
    if order.status != Status.PAID:
        raise OrderNotFulfillableError(order.status)
    shipping.mark_packed(order.pk, clock=clock)


@transaction.atomic
def ship_order(order: Order, tracking_number: str, *, actor, clock: Clock = system_clock) -> None:
    """Staff ship a paid order with a tracking number: shipment and order become SHIPPED.

    Raises:
        OrderNotFulfillableError: the order is not paid.
    """
    order = _lock(order)
    if order.status != Status.PAID:
        raise OrderNotFulfillableError(order.status)
    shipping.mark_shipped(order.pk, tracking_number, clock=clock)
    change_status(
        order,
        Status.SHIPPED,
        reason=gettext_noop("Shipped"),
        actor=actor,
        clock=clock,
    )


@transaction.atomic
def deliver_order(order: Order, *, actor, clock: Clock = system_clock) -> None:
    """Staff mark a shipped order delivered: shipment and order become DELIVERED.

    Raises:
        OrderNotFulfillableError: the order has not shipped.
    """
    order = _lock(order)
    if order.status != Status.SHIPPED:
        raise OrderNotFulfillableError(order.status)
    shipping.mark_delivered(order.pk, clock=clock)
    change_status(
        order, Status.DELIVERED, reason=gettext_noop("Delivered"), actor=actor, clock=clock
    )


def staff_cancel_order(
    order: Order, *, reason: str, actor, gateway=None, clock: Clock = system_clock
) -> PaymentResult | None:
    """Staff cancel an order that has not shipped. Returns the refund result for paid orders.

    Awaiting payment: as a customer cancel (the reservation is released).
    Paid: in one transaction the order and shipment are cancelled and the sold units go back on
    hand (RETURN movements); then, outside the transaction, the payment is refunded through the
    gateway. If the refund fails it is logged for staff and can be retried; the stock is back
    either way, because the goods never left.
    """
    if not reason.strip():
        raise ValueError("a reason is required")
    with transaction.atomic():
        locked = _lock(order)
        if locked.status == Status.PENDING_PAYMENT:
            release_reservation(locked.reservation_token)
            _cancel(locked, reason=reason, actor=actor, clock=clock)
            return None
        if locked.status != Status.PAID:
            raise OrderNotCancellableError(_("Shipped or finished orders cannot be cancelled."))
        _cancel(locked, reason=reason, actor=actor, clock=clock)
        return_sold_units(
            dict(locked.items.values_list("product_id", "quantity")),
            reference=locked.number,
            actor=actor,
        )
        payment = Payment.objects.get(order=locked, status=Payment.Status.SUCCEEDED)
    logger.info("Paid order cancelled by staff: number=%s", locked.number)
    return payments.refund(payment.pk, gateway=gateway, clock=clock)


def retry_refund(
    order: Order, *, gateway=None, clock: Clock = system_clock
) -> PaymentResult | None:
    """Try again to refund a cancelled order whose refund failed (D27, D28).

    Safe to repeat: the refund reuses the payment's idempotency key, so the gateway pays out
    at most once, and a payment already refunded is left alone. Returns None when there is
    nothing left to refund.

    Raises:
        OrderNotFulfillableError: the order is not cancelled (only cancelled orders are
            refunded; a paid order is cancelled with ``staff_cancel_order``).
    """
    order = Order.objects.get(pk=order.pk)  # the current status, not the caller's copy
    if order.status != Status.CANCELLED:
        raise OrderNotFulfillableError(order.status)
    payment = order.payments.filter(status=Payment.Status.SUCCEEDED).first()
    if payment is None:
        return None
    result = payments.refund(payment.pk, gateway=gateway, clock=clock)
    logger.info("Refund retried: number=%s status=%s", order.number, result.status)
    return result
