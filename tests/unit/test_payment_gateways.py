"""Test gateways (strategies) and the get_gateway() factory. No database."""

import uuid
from decimal import Decimal

import pytest
from django.core.exceptions import ImproperlyConfigured
from django.test import override_settings

from infrastructure.payments.factory import (
    UnknownGatewayError,
    gateway_choices,
    gateway_class,
    get_gateway,
)
from infrastructure.payments.gateways import (
    ChargeRequest,
    GatewayError,
    TestCardGateway,
    TestWalletGateway,
)

D = Decimal


def request(scenario="approve", amount="10.00", key=None):
    return ChargeRequest(D(amount), "USD", key or uuid.uuid4(), scenario)


@pytest.mark.parametrize("gateway", [TestCardGateway(), TestWalletGateway()])
def test_scenarios(gateway):
    assert gateway.charge(request("approve")).approved
    declined = gateway.charge(request("decline"))
    assert not declined.approved
    assert declined.failure_code
    with pytest.raises(GatewayError):
        gateway.charge(request("error"))


@pytest.mark.parametrize("gateway", [TestCardGateway(), TestWalletGateway()])
def test_same_idempotency_key_gives_the_same_reference(gateway):
    """How a provider recognises a repeated request instead of charging twice."""
    key = uuid.uuid4()

    assert gateway.charge(request(key=key)).reference == gateway.charge(request(key=key)).reference
    assert gateway.charge(request()).reference != gateway.charge(request()).reference


def test_wallet_declines_above_its_balance_even_when_approving():
    wallet = TestWalletGateway(balance=D("50.00"))

    assert wallet.charge(request(amount="50.00")).approved
    response = wallet.charge(request(amount="50.01"))
    assert (response.approved, response.failure_code) == (False, "insufficient_balance")


def test_factory_builds_the_configured_gateways_with_their_options():
    assert isinstance(get_gateway("test_card"), TestCardGateway)
    wallet = get_gateway("test_wallet")
    assert isinstance(wallet, TestWalletGateway)
    assert wallet.balance == D("500.00")  # from settings.PAYMENT_GATEWAYS options


def test_factory_rejects_unknown_codes():
    with pytest.raises(UnknownGatewayError):
        get_gateway("real_bank")


@override_settings(PAYMENT_GATEWAYS={"broken": {"class": "infrastructure.payments.nope.Gateway"}})
def test_a_misconfigured_class_path_is_reported_clearly():
    with pytest.raises(ImproperlyConfigured, match="broken"):
        get_gateway("broken")


def test_gateway_choices_follow_settings():
    assert [code for code, _label in gateway_choices()] == ["test_card", "test_wallet"]


class NeedsCredentials:
    """Stands in for a real provider whose constructor needs credentials or a network."""

    code = "bank"
    label = "Bank"

    def __init__(self):
        raise RuntimeError("no credentials in this environment")


@override_settings(
    PAYMENT_GATEWAYS={"bank": {"class": "tests.unit.test_payment_gateways.NeedsCredentials"}}
)
def test_listing_the_choices_does_not_build_any_gateway():
    assert gateway_class("bank") is NeedsCredentials
    assert gateway_choices() == [("bank", "Bank")]


def test_gateway_class_rejects_unknown_codes():
    with pytest.raises(UnknownGatewayError):
        gateway_class("real_bank")
