"""Checking and re-encoding uploaded images before they are stored.

Files are kept through Django's storage API (``STORAGES["default"]``): the local media
volume in development and production (decision D16), in-memory storage in tests. Code
never builds file system paths itself, so the backend can change in settings alone.
"""

import io
import uuid

from django.core.files.base import ContentFile
from django.utils.translation import gettext_lazy as _
from PIL import Image, ImageOps, UnidentifiedImageError

from apps.common.exceptions import ShopBaseError

MAX_UPLOAD_BYTES = 5 * 1024 * 1024
# Checked before decoding: a small file can declare a huge canvas ("decompression bomb")
# and use gigabytes of memory once decoded.
MAX_PIXELS = 40_000_000
# Larger photos are scaled down; product pages never show them bigger than this.
MAX_SIDE = 2000
ALLOWED_FORMATS = {"JPEG", "PNG", "WEBP"}
OUTPUT_FORMAT = "WEBP"
OUTPUT_EXTENSION = "webp"
WEBP_QUALITY = 85


class InvalidImageError(ShopBaseError):
    """The upload is not an image we accept. ``message`` is safe to show to the user."""

    def __init__(self, message):
        super().__init__(message)
        self.message = message


def prepare_image(upload) -> ContentFile:
    """Check an uploaded image and return a clean copy to store.

    The copy is always re-encoded as WebP, which
    - removes all metadata (EXIF may contain the GPS location where a photo was taken,
      or the camera owner's name),
    - drops anything hidden in the original file besides the picture itself,
    - keeps transparency and makes files small.

    The returned file is named with a random UUID: original names can contain personal
    data and must never decide where a file is written.

    Raises:
        InvalidImageError: too large, not an image, or not JPEG/PNG/WebP.
    """
    if upload.size > MAX_UPLOAD_BYTES:
        limit = MAX_UPLOAD_BYTES // (1024 * 1024)
        raise InvalidImageError(_("The image is larger than %(limit)d MB.") % {"limit": limit})

    upload.seek(0)
    try:
        # open() only reads the header; the format comes from the content, not the file name.
        image: Image.Image = Image.open(upload)
        if image.format not in ALLOWED_FORMATS:
            raise InvalidImageError(_("Upload a JPEG, PNG or WebP image."))
        if image.width * image.height > MAX_PIXELS:
            raise InvalidImageError(_("The image has too many pixels."))
        image.load()
    except (UnidentifiedImageError, OSError, Image.DecompressionBombError):
        raise InvalidImageError(_("The file is not a valid image.")) from None

    # Phones store photos sideways plus an "orientation" tag. The tag is about to be
    # removed, so turn the pixels the right way round first.
    image = ImageOps.exif_transpose(image)
    image.thumbnail((MAX_SIDE, MAX_SIDE))
    image = image.convert("RGBA" if image.has_transparency_data else "RGB")
    # Nothing from the original metadata may be written back out.
    image.info.clear()

    buffer = io.BytesIO()
    image.save(buffer, format=OUTPUT_FORMAT, quality=WEBP_QUALITY)
    return ContentFile(buffer.getvalue(), name=f"{uuid.uuid4().hex}.{OUTPUT_EXTENSION}")
