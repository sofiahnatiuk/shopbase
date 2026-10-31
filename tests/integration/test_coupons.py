"""Coupons: database rules, validity checks and quotes."""

from datetime import timedelta
from decimal import Decimal

import pytest
from django.db import IntegrityError, transaction
from django.urls import reverse
from django.utils import timezone

from apps.orders.models import Coupon
from apps.orders.pricing import CouponRejection, quote
from tests.fakes.clock import FakeClock

pytestmark = pytest.mark.django_db

D = Decimal


@pytest.fixture
def clock():
    return FakeClock()


@pytest.fixture
def make_coupon(clock):
    def make(code="SPRING", kind=Coupon.Kind.PERCENT, value="10", **fields):
        fields.setdefault("valid_from", clock.now() - timedelta(days=1))
        return Coupon.objects.create(code=code, kind=kind, value=D(value), **fields)

    return make


# --- database rules ---------------------------------------------------------------


def test_codes_are_stored_upper_case_and_unique_regardless_of_case(make_coupon):
    make_coupon(code=" spring ")

    assert Coupon.objects.get().code == "SPRING"
    with pytest.raises(IntegrityError), transaction.atomic():
        make_coupon(code="Spring")


@pytest.mark.parametrize(
    "fields",
    [
        {"value": "0"},
        {"value": "-5"},
        {"kind": Coupon.Kind.PERCENT, "value": "100.01"},
        {"min_subtotal": D("-1")},
    ],
    ids=["zero", "negative", "percent-over-100", "negative-minimum"],
)
def test_database_rejects_impossible_coupons(make_coupon, fields):
    with pytest.raises(IntegrityError), transaction.atomic():
        make_coupon(**fields)


def test_fixed_amounts_may_exceed_100(make_coupon):
    make_coupon(kind=Coupon.Kind.FIXED, value="250.00")


def test_end_must_be_after_start(make_coupon, clock):
    with pytest.raises(IntegrityError), transaction.atomic():
        make_coupon(valid_from=clock.now(), valid_until=clock.now())


# --- quotes ------------------------------------------------------------------------


def test_no_code_means_no_discount(clock):
    result = quote(D("40.00"), "", clock=clock)

    assert (result.subtotal, result.discount, result.total) == (D("40.00"), D("0.00"), D("40.00"))
    assert (result.coupon_code, result.coupon_rejection) == ("", None)


def test_a_valid_code_in_any_case_is_applied(make_coupon, clock):
    make_coupon(code="SPRING", value="15")

    result = quote(D("40.00"), "  spring ", clock=clock)

    assert (result.discount, result.total, result.coupon_code) == (D("6.00"), D("34.00"), "SPRING")


def test_fixed_coupon_larger_than_the_order_makes_it_free_not_negative(make_coupon, clock):
    make_coupon(code="TENOFF", kind=Coupon.Kind.FIXED, value="10.00")

    result = quote(D("6.50"), "TENOFF", clock=clock)

    assert (result.discount, result.total) == (D("6.50"), D("0.00"))


@pytest.mark.parametrize(
    ("setup", "rejection"),
    [
        ({"code": "OTHER"}, CouponRejection.NOT_FOUND),
        ({"is_active": False}, CouponRejection.INACTIVE),
        ({"valid_from": "future"}, CouponRejection.NOT_STARTED),
        ({"valid_until": "now"}, CouponRejection.EXPIRED),
        ({"min_subtotal": D("50.00")}, CouponRejection.BELOW_MINIMUM),
    ],
)
def test_unusable_codes_give_no_discount_and_say_why(make_coupon, clock, setup, rejection):
    now = clock.now()
    fields = dict(setup)
    if fields.get("valid_from") == "future":
        fields["valid_from"] = now + timedelta(minutes=1)
    if fields.get("valid_until") == "now":
        fields["valid_until"] = now  # the end is exclusive
    make_coupon(**{"code": "SPRING", **fields})

    result = quote(D("40.00"), "SPRING", clock=clock)

    assert result.coupon_rejection is rejection
    assert (result.discount, result.total, result.coupon_code) == (D("0.00"), D("40.00"), "")


def test_coupon_becomes_usable_and_expires_with_time(make_coupon, clock):
    make_coupon(
        valid_from=clock.now() + timedelta(days=1), valid_until=clock.now() + timedelta(days=2)
    )

    assert quote(D("40.00"), "SPRING", clock=clock).coupon_rejection is CouponRejection.NOT_STARTED
    clock.advance(days=1)
    assert quote(D("40.00"), "SPRING", clock=clock).discount == D("4.00")
    clock.advance(days=1)
    assert quote(D("40.00"), "SPRING", clock=clock).coupon_rejection is CouponRejection.EXPIRED


def test_minimum_order_is_inclusive(make_coupon, clock):
    make_coupon(min_subtotal=D("40.00"))

    assert quote(D("40.00"), "SPRING", clock=clock).discount == D("4.00")


# --- admin -----------------------------------------------------------------------


def test_usable_now_filter(client, django_user_model, make_coupon):
    now = timezone.now()
    usable = make_coupon(code="NOW", valid_from=now - timedelta(days=1))
    make_coupon(code="LATER", valid_from=now + timedelta(days=1))
    make_coupon(code="OFF", is_active=False, valid_from=now - timedelta(days=1))
    client.force_login(django_user_model.objects.create_superuser("root@example.com", "x"))

    response = client.get(reverse("admin:orders_coupon_changelist"), {"usable": "yes"})

    assert [coupon.pk for coupon in response.context["cl"].result_list] == [usable.pk]
