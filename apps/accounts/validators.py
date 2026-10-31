"""Validation rules for customer profile data, shared by the model, forms and schemas."""

import functools
import re
import zoneinfo

from django.core.exceptions import ValidationError
from django.core.validators import RegexValidator
from django.utils.translation import gettext_lazy as _

# E.164: a plus sign, a country code that does not start with 0, at most 15 digits in all.
# The minimum of 8 digits rejects obvious typos; real numbers are rarely shorter.
PHONE_PATTERN = r"^\+[1-9]\d{7,14}$"
PHONE_OR_EMPTY_PATTERN = r"^(\+[1-9]\d{7,14})?$"
# Separators people commonly type. They are removed before the format check.
_PHONE_SEPARATORS = re.compile(r"[\s\-().]")

validate_phone_number = RegexValidator(
    PHONE_PATTERN,
    message=_("Enter the phone number in international format, for example +380 67 123 4567."),
    code="invalid_phone",
)


def normalize_phone_number(value: str) -> str:
    """Remove spaces, dashes, dots and brackets: "+380 (67) 123-45-67" -> "+380671234567"."""
    return _PHONE_SEPARATORS.sub("", value or "")


@functools.cache
def timezone_names() -> frozenset[str]:
    """IANA timezone names known to this machine. Cached: the lookup scans the disk."""
    return frozenset(zoneinfo.available_timezones())


def validate_timezone_name(value: str) -> None:
    if value not in timezone_names():
        raise ValidationError(
            _("%(value)s is not a known timezone."),
            code="invalid_timezone",
            params={"value": value},
        )
