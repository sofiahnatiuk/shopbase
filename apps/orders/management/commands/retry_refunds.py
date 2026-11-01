from django.core.management.base import BaseCommand, CommandError

from apps.orders.selectors import orders_awaiting_refund
from apps.orders.services import retry_refund
from apps.payments.models import Payment


class Command(BaseCommand):
    help = (
        "Refund again every cancelled order whose payment is still not refunded (the gateway "
        "was down when it was cancelled). Safe to repeat; meant to run from a scheduler. Exits "
        "with an error while a refund keeps failing, so the failure is noticed."
    )

    def handle(self, *args, **options):
        still_failing = []
        for order in orders_awaiting_refund():
            result = retry_refund(order)
            if result is not None and result.status != Payment.Status.REFUNDED:
                still_failing.append(order.number)
            else:
                self.stdout.write(f"Refunded {order.number}")
        if still_failing:
            raise CommandError(f"Refund still failing for: {', '.join(still_failing)}")
        self.stdout.write(self.style.SUCCESS("No refunds left to retry."))
