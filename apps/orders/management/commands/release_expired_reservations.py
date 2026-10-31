from django.core.management.base import BaseCommand

from apps.orders.services import cancel_expired_orders


class Command(BaseCommand):
    help = (
        "Cancel orders that were not paid in time and put their reserved stock back on sale "
        "(decision D11). Meant to run every few minutes from a scheduler (cron)."
    )

    def handle(self, *args, **options):
        cancelled = cancel_expired_orders()
        for number in cancelled:
            self.stdout.write(f"Cancelled {number}")
        self.stdout.write(self.style.SUCCESS(f"{len(cancelled)} expired order(s) cancelled."))
