"""Data that changes only through the services is read-only in the admin, even for a superuser."""

import pytest
from django.contrib import admin
from django.test import RequestFactory

from apps.cart.models import Cart
from apps.common.admin import ReadOnlyModelAdmin
from apps.imports.models import ImportJob
from apps.inventory.models import Reservation, StockMovement
from apps.orders.models import Order
from apps.payments.models import Payment

pytestmark = pytest.mark.django_db

READ_ONLY = {Cart, StockMovement, Reservation, Payment, Order, ImportJob}


def superuser_request(admin_user):
    request = RequestFactory().get("/")
    request.user = admin_user
    return request


def test_these_and_only_these_admins_are_read_only():
    read_only = {
        model
        for model, model_admin in admin.site._registry.items()
        if isinstance(model_admin, ReadOnlyModelAdmin)
    }

    assert read_only == READ_ONLY


@pytest.mark.parametrize("model", sorted(READ_ONLY, key=lambda model: model.__name__))
def test_nobody_changes_or_deletes_them_in_the_admin(admin_user, model):
    model_admin = admin.site._registry[model]
    request = superuser_request(admin_user)

    assert not model_admin.has_change_permission(request)
    assert not model_admin.has_delete_permission(request)
    # The one exception: uploading a file is how an import starts.
    assert model_admin.has_add_permission(request) is (model is ImportJob)
