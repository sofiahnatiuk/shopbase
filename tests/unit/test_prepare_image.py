"""infrastructure.storage.images.prepare_image: checks and re-encoding of uploads."""

import io

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from PIL import ExifTags, Image

from infrastructure.storage import images
from infrastructure.storage.images import InvalidImageError, prepare_image
from tests.fakes.images import image_upload


def open_result(content_file):
    return Image.open(io.BytesIO(content_file.read()))


@pytest.mark.parametrize(
    ("image_format", "mode"), [("JPEG", "RGB"), ("PNG", "RGB"), ("WEBP", "RGB")]
)
def test_accepted_formats_are_stored_as_webp(image_format, mode):
    result = prepare_image(image_upload(image_format=image_format, mode=mode))

    assert result.name.endswith(".webp")
    assert open_result(result).format == "WEBP"


def test_file_name_is_random_not_the_uploaded_name():
    first = prepare_image(image_upload("jane-doe-passport.jpg"))
    second = prepare_image(image_upload("jane-doe-passport.jpg"))

    assert "jane" not in first.name
    assert first.name != second.name


def test_metadata_such_as_gps_location_is_removed():
    exif = Image.Exif()
    exif[ExifTags.Base.Artist] = "Jane Doe"
    exif.get_ifd(ExifTags.IFD.GPSInfo)[ExifTags.GPS.GPSLatitude] = (50.0, 27.0, 0.0)
    upload = image_upload(exif=exif)
    assert Image.open(upload).getexif()  # the test image really carries metadata
    upload.seek(0)

    result = open_result(prepare_image(upload))

    assert not result.getexif()
    assert "exif" not in result.info


def test_phone_orientation_is_applied_before_the_tag_is_removed():
    exif = Image.Exif()
    exif[ExifTags.Base.Orientation] = 6  # "rotate 90 degrees to display"

    result = open_result(prepare_image(image_upload(size=(400, 300), exif=exif)))

    assert result.size == (300, 400)


def test_large_images_are_scaled_down_keeping_proportions():
    result = open_result(prepare_image(image_upload(size=(4000, 1000))))

    assert result.size == (images.MAX_SIDE, 500)


def test_transparency_is_kept():
    # Half-transparent pixels: a fully opaque alpha channel would rightly be dropped.
    upload = image_upload(
        "logo.png",
        image_format="PNG",
        mode="RGBA",
        color=(255, 0, 0, 128),
        content_type="image/png",
    )

    assert open_result(prepare_image(upload)).mode == "RGBA"


def test_formats_other_than_jpeg_png_webp_are_rejected():
    upload = image_upload("anim.gif", image_format="GIF", mode="P", content_type="image/gif")

    with pytest.raises(InvalidImageError, match="JPEG, PNG or WebP"):
        prepare_image(upload)


@pytest.mark.parametrize(
    "content",
    [b"this is not an image", b"\xff\xd8\xff\xe0 truncated jpeg"],
    ids=["text", "truncated"],
)
def test_files_that_are_not_images_are_rejected(content):
    upload = SimpleUploadedFile("photo.jpg", content, content_type="image/jpeg")

    with pytest.raises(InvalidImageError, match="not a valid image"):
        prepare_image(upload)


def test_a_misleading_extension_does_not_matter():
    """The format is read from the content, so a PNG called .jpg is still accepted as PNG."""
    upload = image_upload("photo.jpg", image_format="PNG")

    assert prepare_image(upload).name.endswith(".webp")


def test_files_over_the_size_limit_are_rejected_before_decoding(monkeypatch):
    monkeypatch.setattr(images, "MAX_UPLOAD_BYTES", 100)

    with pytest.raises(InvalidImageError, match="larger than"):
        prepare_image(image_upload())


def test_images_with_too_many_pixels_are_rejected(monkeypatch):
    """A decompression bomb: small file, huge canvas. Rejected from the header alone."""
    monkeypatch.setattr(images, "MAX_PIXELS", 10_000)

    with pytest.raises(InvalidImageError, match="too many pixels"):
        prepare_image(image_upload(size=(200, 200)))
