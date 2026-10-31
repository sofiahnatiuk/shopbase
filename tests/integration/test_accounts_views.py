import pytest
from django.contrib.auth import get_user_model
from django.test import Client
from django.urls import reverse

User = get_user_model()
PASSWORD = "Tr1cky-passw0rd-xyz"

pytestmark = pytest.mark.django_db

REGISTER = "accounts:register"
LOGIN = "accounts:login"
LOGOUT = "accounts:logout"
ACCOUNT = "accounts:account"


def registration_data(**overrides):
    data = {
        "email": "jane@example.com",
        "first_name": "Jane",
        "last_name": "Doe",
        "password1": PASSWORD,
        "password2": PASSWORD,
    }
    data.update(overrides)
    return data


def is_logged_in(client):
    return "_auth_user_id" in client.session


@pytest.fixture
def customer():
    return User.objects.create_user("jane@example.com", PASSWORD, first_name="Jane")


# --- registration -------------------------------------------------------------------


def test_register_page_renders_the_form(client):
    response = client.get(reverse(REGISTER))

    assert response.status_code == 200
    content = response.content.decode()
    for field in ("email", "first_name", "last_name", "password1", "password2"):
        assert f'name="{field}"' in content


def test_successful_registration_creates_the_user_and_logs_them_in(client):
    response = client.post(reverse(REGISTER), registration_data())

    assert response.status_code == 302
    assert response.url == reverse(ACCOUNT)
    user = User.objects.get(email="jane@example.com")
    assert (user.first_name, user.last_name) == ("Jane", "Doe")
    assert client.session["_auth_user_id"] == str(user.pk)


def test_registration_shows_a_welcome_message_on_the_next_page(client):
    response = client.post(reverse(REGISTER), registration_data(), follow=True)

    assert "Your account has been created" in response.content.decode()


def test_registration_stores_email_in_lowercase(client):
    client.post(reverse(REGISTER), registration_data(email="Jane.Doe@Example.COM"))

    assert User.objects.filter(email="jane.doe@example.com").exists()


def test_registration_with_taken_email_is_rejected_case_insensitively(client, customer):
    response = client.post(reverse(REGISTER), registration_data(email="JANE@example.com"))

    assert response.status_code == 200
    assert "already exists" in response.content.decode()
    assert User.objects.count() == 1
    assert not is_logged_in(client)


def test_registration_with_mismatching_passwords_creates_nothing(client):
    response = client.post(reverse(REGISTER), registration_data(password2="Other-passw0rd-abc"))

    assert response.status_code == 200
    assert not User.objects.exists()
    assert not is_logged_in(client)


@pytest.mark.parametrize("password", ["password", "12345678901", "short1A"])
def test_registration_with_weak_password_creates_nothing(client, password):
    response = client.post(
        reverse(REGISTER), registration_data(password1=password, password2=password)
    )

    assert response.status_code == 200
    assert not User.objects.exists()


def test_registration_with_invalid_email_creates_nothing(client):
    response = client.post(reverse(REGISTER), registration_data(email="nope"))

    assert response.status_code == 200
    assert not User.objects.exists()


def test_password_is_not_echoed_back_when_the_form_is_redisplayed(client):
    response = client.post(reverse(REGISTER), registration_data(password2="mismatch"))

    assert PASSWORD not in response.content.decode()


def test_logged_in_visitors_are_sent_away_from_the_register_page(client, customer):
    client.force_login(customer)

    response = client.get(reverse(REGISTER))

    assert response.status_code == 302
    assert response.url == reverse(ACCOUNT)


def test_registration_form_requires_a_csrf_token():
    strict_client = Client(enforce_csrf_checks=True)

    response = strict_client.post(reverse(REGISTER), registration_data())

    assert response.status_code == 403
    assert not User.objects.exists()


# --- login --------------------------------------------------------------------------


def test_login_page_renders(client):
    response = client.get(reverse(LOGIN))

    assert response.status_code == 200
    assert 'name="username"' in response.content.decode()


def test_login_with_correct_credentials(client, customer):
    response = client.post(reverse(LOGIN), {"username": "jane@example.com", "password": PASSWORD})

    assert response.status_code == 302
    assert response.url == reverse(ACCOUNT)
    assert client.session["_auth_user_id"] == str(customer.pk)


def test_login_ignores_email_case(client, customer):
    client.post(reverse(LOGIN), {"username": "JANE@Example.com", "password": PASSWORD})

    assert client.session["_auth_user_id"] == str(customer.pk)


@pytest.mark.parametrize(
    ("email", "password"),
    [
        ("jane@example.com", "wrong-password"),
        ("nobody@example.com", PASSWORD),
    ],
    ids=["wrong-password", "unknown-email"],
)
def test_failed_login_gives_the_same_message_for_both_causes(client, customer, email, password):
    response = client.post(reverse(LOGIN), {"username": email, "password": password})

    assert response.status_code == 200
    assert "Please enter a correct" in response.content.decode()
    assert not is_logged_in(client)


def test_inactive_user_cannot_log_in(client, customer):
    customer.is_active = False
    customer.save()

    client.post(reverse(LOGIN), {"username": "jane@example.com", "password": PASSWORD})

    assert not is_logged_in(client)


def test_login_follows_a_safe_next_parameter(client, customer):
    response = client.post(
        reverse(LOGIN), {"username": "jane@example.com", "password": PASSWORD, "next": "/health/"}
    )

    assert response.url == "/health/"


def test_login_ignores_an_external_next_parameter(client, customer):
    """Otherwise a crafted link could send customers to a look-alike site after login."""
    response = client.post(
        reverse(LOGIN),
        {"username": "jane@example.com", "password": PASSWORD, "next": "https://evil.example/"},
    )

    assert response.url == reverse(ACCOUNT)


def test_logged_in_visitors_are_sent_away_from_the_login_page(client, customer):
    client.force_login(customer)

    response = client.get(reverse(LOGIN))

    assert response.status_code == 302
    assert response.url == reverse(ACCOUNT)


# --- logout -------------------------------------------------------------------------


def test_logout_ends_the_session_and_redirects_to_login(client, customer):
    client.force_login(customer)

    response = client.post(reverse(LOGOUT))

    assert response.status_code == 302
    assert response.url == reverse(LOGIN)
    assert not is_logged_in(client)


def test_logout_by_get_request_is_not_allowed(client, customer):
    client.force_login(customer)

    response = client.get(reverse(LOGOUT))

    assert response.status_code == 405
    assert is_logged_in(client)


# --- account page -------------------------------------------------------------------


def test_account_page_requires_login(client):
    response = client.get(reverse(ACCOUNT))

    assert response.status_code == 302
    assert response.url == f"{reverse(LOGIN)}?next={reverse(ACCOUNT)}"


def test_account_page_shows_the_customers_details(client, customer):
    client.force_login(customer)

    response = client.get(reverse(ACCOUNT))

    content = response.content.decode()
    assert response.status_code == 200
    assert "jane@example.com" in content
    assert "Jane" in content


def test_email_in_page_header_is_html_escaped(client):
    hostile = User.objects.create_user("<script>x</script>@example.com", PASSWORD)
    client.force_login(hostile)

    response = client.get(reverse(ACCOUNT))

    assert "<script>x</script>" not in response.content.decode()
