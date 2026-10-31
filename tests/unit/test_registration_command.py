import pytest
from pydantic import ValidationError

from apps.accounts.schemas import RegistrationCommand

PASSWORD = "Tr1cky-passw0rd-xyz"


def make(**overrides):
    data = {"email": "jane@example.com", "password": PASSWORD}
    data.update(overrides)
    return RegistrationCommand(**data)


def test_valid_command_keeps_the_given_values():
    command = make(first_name="Jane", last_name="Doe")

    assert command.email == "jane@example.com"
    assert command.first_name == "Jane"
    assert command.last_name == "Doe"
    assert command.password.get_secret_value() == PASSWORD


def test_names_default_to_empty_strings():
    command = make()

    assert (command.first_name, command.last_name) == ("", "")


def test_email_is_trimmed_and_lowercased():
    assert make(email="  Jane.Doe@Example.COM ").email == "jane.doe@example.com"


def test_names_are_trimmed():
    command = make(first_name="  Jane ", last_name=" Doe  ")

    assert (command.first_name, command.last_name) == ("Jane", "Doe")


def test_password_whitespace_is_preserved():
    assert make(password="  spaced out  ").password.get_secret_value() == "  spaced out  "


def test_password_is_hidden_from_repr_and_str():
    command = make()

    assert PASSWORD not in repr(command)
    assert PASSWORD not in str(command)


def test_command_is_immutable():
    command = make()

    with pytest.raises(ValidationError):
        command.email = "other@example.com"


@pytest.mark.parametrize(
    "overrides",
    [
        {"email": ""},
        {"email": "  "},
        {"email": "a" * 255},
        {"password": ""},
        {"first_name": "x" * 151},
        {"last_name": "x" * 151},
    ],
    ids=["empty-email", "blank-email", "long-email", "empty-password", "long-first", "long-last"],
)
def test_invalid_values_are_rejected(overrides):
    with pytest.raises(ValidationError):
        make(**overrides)


@pytest.mark.parametrize("missing", ["email", "password"])
def test_required_fields_must_be_present(missing):
    data = {"email": "jane@example.com", "password": PASSWORD}
    del data[missing]

    with pytest.raises(ValidationError):
        RegistrationCommand(**data)


def test_validation_error_does_not_echo_the_password():
    with pytest.raises(ValidationError) as error:
        make(email="", password=PASSWORD)

    assert PASSWORD not in str(error.value)
