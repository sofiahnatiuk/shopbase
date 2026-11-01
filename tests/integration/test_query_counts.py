"""N+1 checks: a page's number of queries must not grow with the number of rows it shows.

Each test measures a page with a few rows, adds more rows, and measures again. Comparing the two
counts catches an N+1 problem (one extra query per row) without hard-coding a number that would
break on every harmless change.
"""

from decimal import Decimal

import pytest
from django.contrib import admin
from django.core.files.base import ContentFile
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from apps.catalog.models import ProductImage
from apps.imports.models import ImportJob
from apps.orders.models import Coupon
from apps.orders.schemas import PayCommand
from apps.orders.services import pay_order, place_order
from infrastructure.storage.images import prepare_image
from tests.fakes.images import image_upload
from tests.fakes.payments import FakeGateway

from .orders_helpers import checkout, fill_cart, give_address, stock

pytestmark = pytest.mark.django_db

# Every list page of the admin, so a list added later is checked too.
ADMIN_LISTS = sorted(
    f"admin:{model._meta.app_label}_{model._meta.model_name}_changelist"
    for model in admin.site._registry
)


def queries_for(client, url):
    with CaptureQueriesContext(connection) as context:
        response = client.get(url)
    assert response.status_code == 200, url
    return len(context.captured_queries)


@pytest.fixture
def add_rows(django_user_model, make_product, make_category):
    """``add_rows(n)``: n more customers, each with an address, a product (stock and image),
    a paid order (reservation, ledger movements, payment, shipment, history), a cart line, a
    coupon and an import job, so every admin list gets n more rows."""
    category = make_category("Tea")
    staff = django_user_model.objects.create_user("importer@example.com", "x", is_staff=True)
    count = 0

    def add(n):
        nonlocal count
        for _ in range(n):
            count += 1
            customer = django_user_model.objects.create_user(f"c{count}@example.com", "x")
            product = stock(make_product(name=f"Tea {count}", category=category), 10)
            ProductImage.objects.create(
                product=product, image=prepare_image(image_upload()), is_primary=True
            )
            fill_cart(customer, (product, 1))
            order = place_order(customer, checkout(give_address(customer)))
            pay_order(order, PayCommand(gateway="test_card"), gateway=FakeGateway())
            fill_cart(customer, (product, 2))
            Coupon.objects.create(code=f"SAVE{count}", kind="percent", value=Decimal("10"))
            ImportJob.objects.create(
                file=ContentFile(b"sku\n", name="products.csv"),
                original_name="products.csv",
                format=ImportJob.Format.CSV,
                created_by=staff,
            )

    return add


@pytest.mark.parametrize("url_name", ADMIN_LISTS)
def test_admin_lists_do_not_query_per_row(client, admin_user, add_rows, url_name):
    client.force_login(admin_user)
    url = reverse(url_name)
    add_rows(2)
    with_two = queries_for(client, url)

    add_rows(3)

    assert queries_for(client, url) == with_two


def test_account_page_does_not_query_per_address(client, django_user_model):
    customer = django_user_model.objects.create_user("jane@example.com", "x")
    client.force_login(customer)
    url = reverse("accounts:account")
    give_address(customer)
    with_one = queries_for(client, url)

    for number in range(3):
        give_address(customer, recipient_name=f"Recipient {number}")

    assert queries_for(client, url) == with_one
