from django.core.management.base import BaseCommand, CommandError

from apps.inventory.selectors import stock_mismatches


class Command(BaseCommand):
    help = (
        "Check that every stock item matches its movement ledger and its active reservations. "
        "Exits with an error if anything disagrees (suitable for a scheduled job)."
    )

    def handle(self, *args, **options):
        mismatches = stock_mismatches()
        for mismatch in mismatches:
            self.stdout.write(
                f"product {mismatch.product_id}: {mismatch.field} is {mismatch.stored}, "
                f"expected {mismatch.expected}"
            )
        if mismatches:
            raise CommandError(f"{len(mismatches)} stock mismatch(es) found.")
        self.stdout.write(self.style.SUCCESS("Stock matches the ledger and the reservations."))
