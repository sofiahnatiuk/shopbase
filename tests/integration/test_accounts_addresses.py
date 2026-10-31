"""Address book: default-address rules, encryption, ownership and the address pages."""

import logging

import pytest
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.db import IntegrityError, connection, transaction
from django.forms import inlineformset_factory
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from apps.accounts.admin import AddressFormSet
from apps.accounts.models import Address
from apps.accounts.schemas import AddressCommand
from apps.accounts.services import (
    add_address,
    delete_address,
    set_default_address,
    update_address,
)

User = get_user_model()
PASSWORD = "Tr1cky-passw0rd-xyz"
STREET = "vul. Khreshchatyk 22"

pytestmark = pytest.mark.django_db

ACCOUNT = "accounts:account"


def command(**overrides):
    data = {
        "recipient_name": "Jane Doe",
        "line1": STREET,
        "line2": "apt. 5",
        "city": "Kyiv",
        "postal_code": "01001",
        "country": "UA",
    }
    data.update(overrides)
    return AddressCommand(**data)


def form_data(**overrides):
    """POST data for the address form. A plain dict, so invalid values can be sent too."""
    data = {
        "recipient_name": "Jane Doe",
        "line1": STREET,
        "line2": "apt. 5",
        "city": "Kyiv",
        "postal_code": "01001",
        "country": "UA",
    }
    data.update(overrides)
    return data


@pytest.fixture
def customer():
    return User.objects.create_user("jane@example.com", PASSWORD)


@pytest.fixture
def other_customer():
    return User.objects.create_user("bob@example.com", PASSWORD)


def defaults(user):
    return list(Address.objects.filter(user=user, is_default=True).values_list("pk", flat=True))


# --- services: the one-default rule ------------------------------------------------


def test_first_address_becomes_the_default_even_if_not_asked(customer):
    address = add_address(customer, command(is_default=False))

    assert defaults(customer) == [address.pk]


def test_later_addresses_are_not_default_unless_asked(customer):
    first = add_address(customer, command())
    add_address(customer, command(city="Lviv"))

    assert defaults(customer) == [first.pk]


def test_adding_a_default_address_moves_the_default(customer):
    add_address(customer, command())
    second = add_address(customer, command(city="Lviv", is_default=True))

    assert defaults(customer) == [second.pk]


def test_update_can_make_an_address_the_default(customer):
    add_address(customer, command())
    second = add_address(customer, command(city="Lviv"))

    update_address(second, command(city="Odesa", is_default=True))

    assert defaults(customer) == [second.pk]
    assert Address.objects.get(pk=second.pk).city == "Odesa"


def test_update_never_switches_the_default_off(customer):
    first = add_address(customer, command())

    update_address(first, command(is_default=False))

    assert defaults(customer) == [first.pk]


def test_set_default_moves_the_flag(customer):
    add_address(customer, command())
    second = add_address(customer, command(city="Lviv"))

    set_default_address(second)

    assert defaults(customer) == [second.pk]


def test_service_uses_the_current_default_not_a_stale_copy(customer):
    """The instance was loaded before another request moved the default."""
    first = add_address(customer, command())
    second = add_address(customer, command(city="Lviv"))
    stale_first = Address.objects.get(pk=first.pk)  # is_default=True in memory
    set_default_address(second)

    set_default_address(stale_first)  # must not skip the work because of the stale flag

    assert defaults(customer) == [first.pk]


def test_deleting_the_default_promotes_the_oldest_remaining_address(customer):
    first = add_address(customer, command())
    second = add_address(customer, command(city="Lviv"))
    add_address(customer, command(city="Odesa"))

    delete_address(first)

    assert defaults(customer) == [second.pk]


def test_deleting_the_last_address_leaves_no_default(customer):
    only = add_address(customer, command())

    delete_address(only)

    assert not Address.objects.filter(user=customer).exists()


def test_defaults_of_different_customers_are_independent(customer, other_customer):
    mine = add_address(customer, command())
    theirs = add_address(other_customer, command())

    assert (defaults(customer), defaults(other_customer)) == ([mine.pk], [theirs.pk])


def test_database_rejects_a_second_default_for_the_same_customer(customer):
    """The partial unique index is the backstop for code that skips the services."""
    add_address(customer, command())

    with pytest.raises(IntegrityError), transaction.atomic():
        Address.objects.create(
            user=customer, is_default=True, **command().model_dump(exclude={"is_default"})
        )


def test_street_lines_are_encrypted_in_the_database(customer):
    address = add_address(customer, command())

    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT line1, line2, city FROM accounts_address WHERE id = %s", [address.pk]
        )
        line1, line2, city = cursor.fetchone()

    assert STREET not in line1
    assert "apt. 5" not in line2
    assert city == "Kyiv"  # stays readable for delivery zones and reports


def test_logs_carry_ids_but_not_the_street(customer, caplog):
    with caplog.at_level(logging.INFO, logger="apps.accounts"):
        address = add_address(customer, command())
        address_id = address.pk  # delete() sets pk to None
        delete_address(address)

    assert f"Address deleted: id={address_id}" in caplog.text
    assert STREET not in caplog.text


# --- views -----------------------------------------------------------------------


@pytest.mark.parametrize(
    ("name", "method"),
    [
        ("accounts:address_add", "get"),
        ("accounts:address_edit", "get"),
        ("accounts:address_delete", "get"),
        ("accounts:address_set_default", "post"),
    ],
)
def test_address_pages_require_login(client, name, method):
    url = reverse(name) if name.endswith("add") else reverse(name, args=[1])

    response = getattr(client, method)(url)

    assert response.status_code == 302
    assert response.url.startswith(reverse("accounts:login"))


def test_adding_an_address_through_the_page(client, customer):
    client.force_login(customer)

    response = client.post(reverse("accounts:address_add"), form_data(city="  Kyiv "))

    assert response.status_code == 302
    address = Address.objects.get(user=customer)
    assert (address.line1, address.city, address.is_default) == (STREET, "Kyiv", True)


def test_invalid_address_is_reported(client, customer):
    client.force_login(customer)

    response = client.post(reverse("accounts:address_add"), form_data(country="FR", city=""))

    assert response.status_code == 200
    assert set(response.context["form"].errors) == {"country", "city"}
    assert not Address.objects.exists()


def test_editing_an_address_through_the_page(client, customer):
    address = add_address(customer, command())
    client.force_login(customer)
    url = reverse("accounts:address_edit", args=[address.pk])

    assert client.get(url).context["form"].initial["line1"] == STREET
    client.post(url, form_data(line1="vul. Sahaidachnoho 1"))

    assert Address.objects.get(pk=address.pk).line1 == "vul. Sahaidachnoho 1"


def test_default_checkbox_is_locked_for_the_default_address(client, customer):
    address = add_address(customer, command())
    client.force_login(customer)

    form = client.get(reverse("accounts:address_edit", args=[address.pk])).context["form"]

    assert form.fields["is_default"].disabled
    assert form.initial["is_default"] is True


def test_deleting_asks_first_then_deletes_on_post(client, customer):
    address = add_address(customer, command())
    client.force_login(customer)
    url = reverse("accounts:address_delete", args=[address.pk])

    assert client.get(url).status_code == 200
    assert Address.objects.filter(pk=address.pk).exists()

    client.post(url)
    assert not Address.objects.filter(pk=address.pk).exists()


def test_set_default_through_the_page(client, customer):
    add_address(customer, command())
    second = add_address(customer, command(city="Lviv"))
    client.force_login(customer)

    response = client.post(reverse("accounts:address_set_default", args=[second.pk]))

    assert response.status_code == 302
    assert defaults(customer) == [second.pk]


def test_set_default_refuses_get(client, customer):
    address = add_address(customer, command())
    client.force_login(customer)

    response = client.get(reverse("accounts:address_set_default", args=[address.pk]))

    assert response.status_code == 405


@pytest.mark.parametrize(
    ("name", "method"),
    [
        ("accounts:address_edit", "get"),
        ("accounts:address_edit", "post"),
        ("accounts:address_delete", "get"),
        ("accounts:address_delete", "post"),
        ("accounts:address_set_default", "post"),
    ],
)
def test_other_customers_addresses_are_not_found(client, customer, other_customer, name, method):
    theirs = add_address(other_customer, command())
    client.force_login(customer)

    response = getattr(client, method)(reverse(name, args=[theirs.pk]), form_data())

    assert response.status_code == 404
    assert Address.objects.get(pk=theirs.pk).line1 == STREET


def test_account_page_lists_addresses_default_first(client, customer):
    add_address(customer, command(city="Kyiv"))
    add_address(customer, command(city="Lviv", is_default=True))
    client.force_login(customer)

    addresses = list(client.get(reverse(ACCOUNT)).context["addresses"])

    assert [a.city for a in addresses] == ["Lviv", "Kyiv"]


def test_account_page_query_count_does_not_grow_with_addresses(client, customer):
    """No N+1: one query loads every address, however many there are."""
    add_address(customer, command())
    client.force_login(customer)
    client.get(reverse(ACCOUNT))  # warm-up: creates the profile on first visit

    with CaptureQueriesContext(connection) as one_address:
        client.get(reverse(ACCOUNT))
    for city in ("Lviv", "Odesa", "Dnipro", "Kharkiv"):
        add_address(customer, command(city=city))
    with CaptureQueriesContext(connection) as five_addresses:
        client.get(reverse(ACCOUNT))

    assert len(five_addresses) == len(one_address)


def test_model_validation_reports_a_second_default_as_a_form_error(customer):
    """What admin forms run before saving, so staff see a message instead of a crash."""
    add_address(customer, command())
    second = Address(user=customer, is_default=True, **command().model_dump(exclude={"is_default"}))

    with pytest.raises(ValidationError, match="already has a default address"):
        second.validate_constraints()


def test_admin_change_page_shows_decrypted_addresses(client, customer):
    add_address(customer, command())
    client.force_login(User.objects.create_superuser("root@example.com", PASSWORD))

    response = client.get(reverse("admin:accounts_user_change", args=[customer.pk]))

    assert response.status_code == 200
    assert STREET in response.content.decode()


def address_formset(user, rows):
    AddressFormSetClass = inlineformset_factory(
        User, Address, formset=AddressFormSet, fields="__all__", extra=0
    )
    data = {"addresses-TOTAL_FORMS": str(len(rows)), "addresses-INITIAL_FORMS": str(len(rows))}
    for index, row in enumerate(rows):
        data.update({f"addresses-{index}-{name}": value for name, value in row.items()})
    return AddressFormSetClass(data, instance=user)


def address_row(address, **overrides):
    row = {"id": address.pk, **command().model_dump(exclude={"is_default"})}
    row.update(overrides)
    return row


def test_admin_inline_reports_a_second_default_instead_of_crashing(customer):
    """Regression: two ticked defaults used to reach the database and give a 500 error."""
    first = add_address(customer, command())
    second = add_address(customer, command(city="Lviv"))

    formset = address_formset(
        customer, [address_row(first, is_default="on"), address_row(second, is_default="on")]
    )

    assert not formset.is_valid()
    assert "Only one row can have" in str(formset.non_form_errors())
    assert defaults(customer) == [first.pk]


def test_admin_inline_can_move_the_default(customer):
    first = add_address(customer, command())
    second = add_address(customer, command(city="Lviv"))

    formset = address_formset(customer, [address_row(second, is_default="on"), address_row(first)])
    assert formset.is_valid(), formset.errors
    formset.save()

    assert defaults(customer) == [second.pk]
