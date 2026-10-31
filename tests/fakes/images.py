"""Fake image uploads, generated in memory."""

import io

from django.core.files.uploadedfile import SimpleUploadedFile
from PIL import Image


def image_upload(
    name="photo.jpg",
    *,
    image_format="JPEG",
    size=(400, 300),
    mode="RGB",
    color="red",
    exif=None,
    content_type="image/jpeg",
):
    """An uploaded file containing a real image. ``exif`` is a PIL ``Image.Exif`` or None."""
    image = Image.new(mode, size, color=color)
    buffer = io.BytesIO()
    options = {"exif": exif} if exif is not None else {}
    image.save(buffer, format=image_format, **options)
    return SimpleUploadedFile(name, buffer.getvalue(), content_type=content_type)
