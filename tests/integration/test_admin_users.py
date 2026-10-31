import pytest
from django.urls import reverse

PASSWORD = "Tr1cky-passw0rd-xyz"

pytestmark = pytest.mark.django_db


@pytest.fixture
def admin_user(django_user_model):
    return django_user_model.objects.create_superuser("root@example.com", PASSWORD)


@pytest.fixture
def staff_client(client, admin_user):
    client.force_login(admin_user)
    return client


def test_user_changelist_is_available_to_staff(staff_client):
    response = staff_client.get(reverse("admin:accounts_user_changelist"))

    assert response.status_code == 200


def test_add_user_form_asks_for_email_not_username(staff_client):
    response = staff_client.get(reverse("admin:accounts_user_add"))

    content = response.content.decode()
    assert response.status_code == 200
    assert 'name="email"' in content
    assert 'name="username"' not in content


def test_admin_can_create_a_user(staff_client, django_user_model):
    response = staff_client.post(
        reverse("admin:accounts_user_add"),
        {
            "email": "New.Customer@Example.com",
            "usable_password": "true",
            "password1": PASSWORD,
            "password2": PASSWORD,
            "_save": "Save",
        },
    )

    assert response.status_code == 302
    created = django_user_model.objects.get(email="new.customer@example.com")
    assert created.check_password(PASSWORD)


def test_change_user_page_renders(staff_client, admin_user):
    response = staff_client.get(reverse("admin:accounts_user_change", args=[admin_user.pk]))

    assert response.status_code == 200


def test_anonymous_visitors_are_redirected_to_admin_login(client):
    response = client.get(reverse("admin:accounts_user_changelist"))

    assert response.status_code == 302
    assert reverse("admin:login") in response["Location"]
