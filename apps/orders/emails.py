"""Emails to customers when their order changes status (placed, paid, shipped, cancelled).

``status.py`` schedules them with ``transaction.on_commit``, so an email goes out only for a
change that was really saved. Each email is written in the customer's own language and
timezone, whoever triggered the change (the customer, staff, the expiry command).

Sending is synchronous (no task queue, as for imports) and never raises: the order has
already changed, so a mail server problem is logged for staff instead of turning the
customer's successful action into an error page.
"""

import logging
import zoneinfo

from django.conf import settings
from django.core.mail import EmailMultiAlternatives
from django.db.models import Min
from django.template.loader import render_to_string
from django.urls import reverse
from django.utils import timezone, translation
from django.utils.functional import Promise
from django.utils.translation import gettext_lazy as _

from apps.accounts.services import ensure_profile
from apps.inventory.models import Reservation
from apps.payments.models import Payment

from .models import Order

logger = logging.getLogger(__name__)

Status = Order.Status

# Statuses that send an email: template name and subject. "Delivered" sends none: the
# customer is holding the parcel already.
EMAILS: dict[str, tuple[str, Promise]] = {
    Status.PENDING_PAYMENT: ("placed", _("Order %(number)s placed: please complete the payment")),
    Status.PAID: ("paid", _("Payment received for order %(number)s")),
    Status.SHIPPED: ("shipped", _("Order %(number)s is on its way")),
    Status.CANCELLED: ("cancelled", _("Order %(number)s has been cancelled")),
}


def send_status_email(order_id: int, status: str) -> None:
    """Email the customer that their order reached ``status`` (no-op for other statuses)."""
    if status not in EMAILS:
        return
    try:
        order = Order.objects.select_related("user", "shipment").get(pk=order_id)
        build_status_email(order, status).send()
    except Exception:
        # Anything (the mail server, a template, the database) must not undo or hide the
        # order change that already happened. The traceback goes to the log.
        logger.exception("Order email not sent: order id=%s status=%s", order_id, status)
        return
    logger.info("Order email sent: order id=%s status=%s", order_id, status)


def build_status_email(order: Order, status: str) -> EmailMultiAlternatives:
    """The email for ``order`` reaching ``status``: plain text with an HTML alternative."""
    template, subject = EMAILS[status]
    profile = ensure_profile(order.user)
    with (
        translation.override(profile.language),
        timezone.override(zoneinfo.ZoneInfo(profile.timezone)),
    ):
        context = {
            "order": order,
            "items": list(order.items.all()),
            "shipment": order.shipment,
            "order_url": settings.SITE_URL + reverse("orders:detail", args=[order.number]),
            **_details(order, status),
        }
        message = EmailMultiAlternatives(
            subject=str(subject) % {"number": order.number},
            body=render_to_string(f"emails/orders/{template}.txt", context),
            to=[order.user.email],
        )
        message.attach_alternative(
            render_to_string(f"emails/orders/{template}.html", context), "text/html"
        )
    return message


def _details(order: Order, status: str) -> dict:
    """What only some of the emails need."""
    if status == Status.PENDING_PAYMENT:
        # Every line of a checkout's reservation has the same expiry time.
        pay_by = Reservation.objects.filter(token=order.reservation_token).aggregate(
            Min("expires_at")
        )["expires_at__min"]
        return {"pay_by": pay_by}
    if status == Status.CANCELLED:
        cancellation = order.history.filter(to_status=Status.CANCELLED).latest("created_at")
        # A succeeded payment is refunded right after the cancellation is saved (outside the
        # transaction, so possibly after this email); a refunded one already is.
        payment = order.payments.filter(
            status__in=[Payment.Status.SUCCEEDED, Payment.Status.REFUNDED]
        ).first()
        return {"reason": cancellation.reason, "payment": payment}
    return {}
