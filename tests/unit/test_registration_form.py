import pytest

from apps.accounts.forms import EmailAuthenticationForm, RegistrationForm
from apps.accounts.schemas import RegistrationCommand

PASSWORD = "Tr1cky-passw0rd-xyz"


def make_form(**overrides):
    data = {
        "email": "jane@example.com",
        "first_name": "Jane",
        "last_name": "Doe",
        "password1": PASSWORD,
        "password2": PASSWORD,
    }
    data.update(overrides)
    return RegistrationForm(data)


def test_valid_data_is_accepted_and_builds_a_command():
    form = make_form()

    assert form.is_valid(), form.errors
    command = form.to_command()
    assert isinstance(command, RegistrationCommand)
    assert command.email == "jane@example.com"
    assert (command.first_name, command.last_name) == ("Jane", "Doe")
    assert command.password.get_secret_value() == PASSWORD


def test_names_are_optional():
    form = make_form(first_name="", last_name="")

    assert form.is_valid(), form.errors
    assert form.to_command().first_name == ""


@pytest.mark.parametrize("email", ["", "not-an-email", "jane@", "@example.com", "a b@example.com"])
def test_invalid_email_is_rejected(email):
    form = make_form(email=email)

    assert not form.is_valid()
    assert "email" in form.errors


def test_overlong_email_is_rejected():
    assert "email" in make_form(email="x" * 250 + "@example.com").errors


@pytest.mark.parametrize("field", ["email", "password1", "password2"])
def test_required_fields(field):
    form = make_form(**{field: ""})

    assert not form.is_valid()
    assert field in form.errors


def test_mismatching_passwords_are_rejected():
    form = make_form(password2="Different-passw0rd-abc")

    assert not form.is_valid()
    assert form.errors["password2"].as_data()[0].code == "password_mismatch"


@pytest.mark.parametrize(
    "password",
    [
        "short1A",  # too short
        "password",  # on the common-passwords list
        "1234567890123",  # entirely numeric
        "jane@example.com",  # same as the email address
    ],
)
def test_weak_passwords_are_rejected(password):
    form = make_form(password1=password, password2=password)

    assert not form.is_valid()
    assert "password1" in form.errors


def test_password_is_not_trimmed():
    form = make_form(password1=f" {PASSWORD} ", password2=f" {PASSWORD} ")

    assert form.is_valid(), form.errors
    assert form.to_command().password.get_secret_value() == f" {PASSWORD} "


def test_login_form_uses_an_email_field():
    form = EmailAuthenticationForm(data={"username": "not-an-email", "password": "x"})

    assert not form.is_valid()
    assert "username" in form.errors
