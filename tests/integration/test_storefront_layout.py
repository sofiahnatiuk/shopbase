"""The stylesheet and the page structure it relies on. Visual checks are manual (see the log)."""

from pathlib import Path

import pytest
from django.conf import settings
from django.contrib.staticfiles import finders
from django.urls import reverse

pytestmark = pytest.mark.django_db

PASSWORD = "Tr1cky-passw0rd-xyz"


def test_stylesheet_is_found_by_the_static_files_finders():
    assert finders.find("css/main.css")


def test_every_page_links_the_stylesheet_and_has_a_skip_link(client):
    for url in (reverse("catalog:product_list"), reverse("accounts:login")):
        content = client.get(url).content.decode()

        assert 'rel="stylesheet" href="/static/css/main.css"' in content
        assert 'href="#content"' in content
        assert '<main id="content"' in content


def test_home_page_redirects_to_the_product_list(client):
    response = client.get("/")

    assert response.status_code == 302
    assert response.url == reverse("catalog:product_list")


def test_product_card_keeps_the_full_name_as_link_text(client, make_product):
    """The two-line cut is CSS only: the HTML still carries the whole name."""
    long_name = "Extraordinarily long product name " * 5  # 170 of the 200 allowed characters
    product = make_product(name=long_name.strip())

    content = client.get(reverse("catalog:product_list")).content.decode()

    assert 'class="card product-card"' in content
    assert f">{product.name}</a>" in content


def test_messages_carry_a_written_label_as_well_as_a_colour(client):
    response = client.post(
        reverse("accounts:register"),
        {"email": "jane@example.com", "password1": PASSWORD, "password2": PASSWORD},
        follow=True,
    )

    content = response.content.decode()
    assert 'class="message message--success"' in content
    assert "<strong>Done:</strong>" in content


def test_long_email_in_the_header_has_the_full_address_as_title(client, django_user_model):
    email = "a.very.long.email.address.for.testing.overflow@example.com"
    client.force_login(django_user_model.objects.create_user(email, PASSWORD))

    content = client.get(reverse("catalog:product_list")).content.decode()

    assert f'class="site-nav__account" href="/accounts/" title="{email}"' in content


# --- collapsible filters on the product list ---------------------------------------


def filters_panel(client, params=None):
    content = client.get(reverse("catalog:product_list"), params or {}).content.decode()
    start = content.index('<details class="filters"')
    return content[start : content.index(">", start) + 1]


def test_filter_panel_starts_closed_without_filters(client):
    assert filters_panel(client) == '<details class="filters">'


def test_a_text_search_alone_keeps_the_panel_closed(client):
    """The search box sits outside the panel, so it is visible anyway."""
    assert filters_panel(client, {"q": "tea"}) == '<details class="filters">'


@pytest.mark.parametrize(
    "params",
    [{"sort": "price"}, {"max_price": "20"}, {"min_price": "abc"}],
    ids=["active-sort", "active-price", "error"],
)
def test_filter_panel_opens_when_a_filter_in_it_is_used_or_invalid(client, params):
    assert filters_panel(client, params) == '<details class="filters" open>'


def test_product_list_loads_the_filters_script(client):
    content = client.get(reverse("catalog:product_list")).content.decode()

    assert 'src="/static/js/filters.js" defer' in content
    assert finders.find("js/filters.js")


def test_template_comments_are_closed_on_the_same_line():
    """Django's {# ... #} comments cannot span lines: an unclosed one is printed as page text
    (it happened once in the cart table). Multi-line comments need {% comment %}."""
    templates = Path(settings.BASE_DIR, "templates")
    offenders = [
        f"{path.relative_to(templates)}:{number}"
        for path in templates.rglob("*.html")
        for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1)
        if "{#" in line and "#}" not in line
    ]

    assert offenders == []
