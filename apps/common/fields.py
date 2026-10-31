"""Model fields shared by several apps."""

import functools

from cryptography.fernet import Fernet, InvalidToken, MultiFernet
from django.conf import settings
from django.core.exceptions import FieldError, ImproperlyConfigured
from django.db import models


@functools.cache
def _fernet(keys: tuple[str, ...]) -> MultiFernet:
    # Cached per key tuple, so a settings override in tests gets its own instance.
    return MultiFernet([Fernet(key) for key in keys])


def get_fernet() -> MultiFernet:
    """The cipher for the configured keys: the first key encrypts, all keys decrypt."""
    return _fernet(tuple(settings.FIELD_ENCRYPTION_KEYS))


class EncryptedTextField(models.TextField):
    """Text stored encrypted with Fernet (decision D18): AES encryption plus a signature.

    Python code sees plain text; the database column only holds Fernet tokens, so a
    database dump or backup does not expose the values without the keys.

    Trade-offs:
    - The same text encrypts to a different token every time (random IV), so the
      database cannot compare, search, sort or index these values. Only ``isnull``
      lookups are allowed; any other lookup would silently match nothing, so it raises.
    - An empty string is stored as it is, without encryption. It reveals only that the
      value is missing, which keeps ``blank=True`` simple.
    - Rows are re-encrypted with the newest key whenever they are saved. Rows that are
      never saved again keep the older key, so remove an old key only after all of its
      rows have been re-saved.
    """

    def get_prep_value(self, value):
        value = super().get_prep_value(value)
        if value is None or value == "":
            return value
        return get_fernet().encrypt(value.encode()).decode()

    def from_db_value(self, value, expression, connection):
        if value is None or value == "":
            return value
        try:
            return get_fernet().decrypt(value.encode()).decode()
        except InvalidToken:
            # Wrong or missing key, or a tampered value. This is a deployment problem,
            # not something a user can fix. The message never includes the stored value.
            raise ImproperlyConfigured(
                f"{self.model.__name__}.{self.name} could not be decrypted with any key in "
                "FIELD_ENCRYPTION_KEYS."
            ) from None

    def get_lookup(self, lookup_name):
        if lookup_name != "isnull":
            raise FieldError(
                f"{self.model.__name__}.{self.name} is encrypted and cannot be filtered with "
                f"'{lookup_name}'; only 'isnull' is supported."
            )
        return super().get_lookup(lookup_name)
