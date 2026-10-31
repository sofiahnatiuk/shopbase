import pytest
from django.contrib.auth import get_user_model

User = get_user_model()
PASSWORD = "Tr1cky-passw0rd-xyz"


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("Jane.Doe@Example.COM", "jane.doe@example.com"),
        ("  jane@example.com  ", "jane@example.com"),
        ("JANE@EXAMPLE.COM", "jane@example.com"),
        ("", ""),
        (None, ""),
    ],
)
def test_normalize_email(raw, expected):
    assert User.objects.normalize_email(raw) == expected


@pytest.mark.django_db
def test_whitespace_only_email_is_rejected():
    with pytest.raises(ValueError, match="email"):
        User.objects.create_user("   ", PASSWORD)


@pytest.mark.django_db
@pytest.mark.parametrize("lookup", ["jane@example.com", "JANE@Example.com", "  jane@example.com "])
def test_get_by_natural_key_ignores_case_and_surrounding_spaces(lookup):
    user = User.objects.create_user("jane@example.com", PASSWORD)

    assert User.objects.get_by_natural_key(lookup) == user


@pytest.mark.django_db
def test_get_by_natural_key_raises_for_unknown_email():
    with pytest.raises(User.DoesNotExist):
        User.objects.get_by_natural_key("nobody@example.com")
