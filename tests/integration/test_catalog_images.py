"""ProductImage: storage, the one-main-image rule, file clean-up and the pages."""

import pytest
from django.contrib.auth import get_user_model
from django.core.files.storage import default_storage
from django.db import IntegrityError, transaction
from django.forms import inlineformset_factory
from django.urls import reverse

from apps.catalog.admin import ProductImageFormSet
from apps.catalog.forms import ProductImageForm
from apps.catalog.models import Product, ProductImage
from infrastructure.storage.images import prepare_image
from tests.fakes.images import image_upload

pytestmark = pytest.mark.django_db


@pytest.fixture
def make_image(make_product):
    def make(product=None, *, size=(400, 300), **fields):
        product = product or make_product()
        return ProductImage.objects.create(
            product=product, image=prepare_image(image_upload(size=size)), **fields
        )

    return make


# --- model -----------------------------------------------------------------------


def test_image_is_stored_under_products_with_its_size(make_image):
    image = make_image(size=(640, 480))

    assert image.image.name.startswith("products/")
    assert image.image.name.endswith(".webp")
    assert default_storage.exists(image.image.name)
    assert (image.width, image.height) == (640, 480)


def test_database_allows_only_one_main_image_per_product(make_product, make_image):
    product = make_product()
    make_image(product, is_primary=True)

    with pytest.raises(IntegrityError), transaction.atomic():
        make_image(product, is_primary=True)


def test_main_images_of_different_products_are_independent(make_product, make_image):
    make_image(make_product(), is_primary=True)
    make_image(make_product(), is_primary=True)

    assert ProductImage.objects.filter(is_primary=True).count() == 2


def test_main_image_is_the_primary_one_else_the_first_by_position(make_product, make_image):
    product = make_product()
    assert product.main_image is None

    second = make_image(product, position=2)
    first = make_image(product, position=1)
    assert product.main_image == first

    primary = make_image(product, position=3, is_primary=True)
    assert product.main_image == primary
    assert second != product.main_image


# --- file clean-up ---------------------------------------------------------------


def test_file_is_deleted_after_the_row_is_deleted_and_committed(
    make_image, django_capture_on_commit_callbacks
):
    image = make_image()
    name = image.image.name

    with django_capture_on_commit_callbacks(execute=True):
        image.delete()

    assert not default_storage.exists(name)


def test_file_survives_when_the_deletion_is_rolled_back(make_image):
    image = make_image()
    name = image.image.name

    class Abort(Exception):
        pass

    def delete_then_roll_back():
        with transaction.atomic():
            ProductImage.objects.filter(pk=image.pk).delete()
            raise Abort

    with pytest.raises(Abort):
        delete_then_roll_back()

    # The on-commit callback was discarded with the rollback.
    assert default_storage.exists(name)
    assert ProductImage.objects.filter(pk=image.pk).exists()


def test_replacing_the_file_deletes_the_old_one_after_commit(
    make_image, django_capture_on_commit_callbacks
):
    image = make_image()
    old_name = image.image.name

    with django_capture_on_commit_callbacks(execute=True):
        image.image = prepare_image(image_upload())
        image.save()

    assert not default_storage.exists(old_name)
    assert default_storage.exists(image.image.name)


def test_saving_without_a_new_file_keeps_it(make_image, django_capture_on_commit_callbacks):
    image = make_image()

    with django_capture_on_commit_callbacks(execute=True) as callbacks:
        image.alt_text = "Green tea leaves"
        image.save()

    assert callbacks == []
    assert default_storage.exists(image.image.name)


# --- admin form ------------------------------------------------------------------


def form_for(product, upload, **data):
    return ProductImageForm(
        data={"alt_text": "", "position": "0", **data},
        files={"image": upload},
        instance=ProductImage(product=product),
    )


def test_admin_form_re_encodes_uploads(make_product):
    form = form_for(make_product(), image_upload("holiday.jpg"))

    assert form.is_valid(), form.errors
    image = form.save()
    assert image.image.name.endswith(".webp")
    assert "holiday" not in image.image.name


def test_admin_form_rejects_unsupported_files(make_product):
    upload = image_upload("anim.gif", image_format="GIF", mode="P", content_type="image/gif")

    form = form_for(make_product(), upload)

    assert not form.is_valid()
    assert "image" in form.errors


def image_formset(product, rows, files=None):
    """The admin's inline formset for ``product``; ``rows`` are per-form field dicts."""
    ImageFormSet = inlineformset_factory(
        Product, ProductImage, form=ProductImageForm, formset=ProductImageFormSet, extra=0
    )
    data = {
        "images-TOTAL_FORMS": str(len(rows)),
        "images-INITIAL_FORMS": str(sum(1 for row in rows if "id" in row)),
    }
    for index, row in enumerate(rows):
        data.update({f"images-{index}-{name}": value for name, value in row.items()})
    return ImageFormSet(data, files or {}, instance=product)


def test_admin_inline_reports_a_second_main_image(make_product, make_image):
    """Django does not check this constraint across inline forms; the formset does."""
    product = make_product()
    existing = make_image(product, is_primary=True)

    formset = image_formset(
        product,
        [
            {"id": existing.pk, "position": "0", "is_primary": "on"},
            {"position": "1", "is_primary": "on"},
        ],
        {"images-1-image": image_upload()},
    )

    assert not formset.is_valid()
    assert "Only one row can have" in str(formset.non_form_errors())


def test_admin_inline_moves_the_main_image_to_a_new_upload(make_product, make_image):
    product = make_product()
    old = make_image(product, is_primary=True)

    formset = image_formset(
        product,
        [{"id": old.pk, "position": "0"}, {"position": "1", "is_primary": "on"}],
        {"images-1-image": image_upload()},
    )
    assert formset.is_valid(), formset.errors
    formset.save()

    primary = ProductImage.objects.get(product=product, is_primary=True)
    assert primary.pk != old.pk


def test_admin_inline_moves_the_main_image_between_existing_rows(make_product, make_image):
    product = make_product()
    first = make_image(product, is_primary=True)
    second = make_image(product, position=1)

    # Listed in reverse, so the newly ticked row is saved before the old one is unticked.
    formset = image_formset(
        product,
        [
            {"id": second.pk, "position": "1", "is_primary": "on"},
            {"id": first.pk, "position": "0"},
        ],
    )
    assert formset.is_valid(), formset.errors
    formset.save()

    assert list(ProductImage.objects.filter(is_primary=True)) == [second]


def test_admin_product_page_shows_image_previews(client, make_image):
    image = make_image()
    client.force_login(
        get_user_model().objects.create_superuser("root@example.com", "Tr1cky-passw0rd-xyz")
    )

    response = client.get(reverse("admin:catalog_product_change", args=[image.product_id]))

    assert image.image.url in response.content.decode()


# --- storefront ------------------------------------------------------------------


def test_list_shows_the_main_image_with_its_size(client, make_product, make_image):
    product = make_product(name="Green tea")
    make_image(product, size=(640, 480), alt_text="Tea leaves", is_primary=True)

    content = client.get(reverse("catalog:product_list")).content.decode()

    assert 'width="640" height="480" alt="Tea leaves"' in content


def test_missing_alt_text_falls_back_to_the_product_name(client, make_product, make_image):
    make_image(make_product(name="Green tea"))

    content = client.get(reverse("catalog:product_list")).content.decode()

    assert 'alt="Green tea"' in content


def test_detail_page_shows_every_image(client, make_product, make_image):
    product = make_product()
    images = [make_image(product, position=number) for number in range(3)]

    content = client.get(reverse("catalog:product_detail", args=[product.slug])).content.decode()

    assert all(image.image.url in content for image in images)


def test_list_query_count_does_not_grow_with_images(
    client, make_product, make_image, django_assert_max_num_queries
):
    for number in range(5):
        product = make_product(name=f"Tea {number}")
        make_image(product, is_primary=True)
        make_image(product)

    with django_assert_max_num_queries(4):
        client.get(reverse("catalog:product_list"))
