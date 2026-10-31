"""Data fix: from Step 3.8 on, cancelling an order also cancels its shipment. Orders cancelled
before that still have PENDING shipments; mark those cancelled so old and new data agree.

Uses the historical models from the migration state (not the app's model classes), as data
migrations should. Reversing does nothing: the old state was the inconsistent one.
"""

from django.db import migrations


def cancel_shipments_of_cancelled_orders(apps, schema_editor):
    Shipment = apps.get_model("shipping", "Shipment")
    Shipment.objects.filter(order__status="cancelled", status="pending").update(status="cancelled")


class Migration(migrations.Migration):
    dependencies = [
        ("shipping", "0002_shipment_workflow"),
        ("orders", "0002_order_orderitem_orderstatushistory_and_more"),
    ]

    operations = [
        migrations.RunPython(cancel_shipments_of_cancelled_orders, migrations.RunPython.noop),
    ]
