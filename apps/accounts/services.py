"""Business operations for accounts. Views call these; they never touch ``request``."""

import logging

from django.db import IntegrityError, transaction

from .exceptions import EmailAlreadyRegisteredError
from .models import User
from .schemas import RegistrationCommand

logger = logging.getLogger(__name__)


def register_user(command: RegistrationCommand) -> User:
    """Create a customer account.

    Raises:
        EmailAlreadyRegisteredError: the email is taken (compared case-insensitively).

    Duplicates are detected by the database's unique constraint rather than by a
    "does it exist?" query first. A check-then-insert would let two simultaneous
    sign-ups for the same address both pass the check; the constraint cannot be raced.
    """
    try:
        # The inner atomic block makes the failed INSERT roll back to a savepoint,
        # so the surrounding transaction (if any) stays usable for the lookup below.
        with transaction.atomic():
            user = User.objects.create_user(
                command.email,
                command.password.get_secret_value(),
                first_name=command.first_name,
                last_name=command.last_name,
            )
    except IntegrityError as error:
        # Only translate the error we expect. Any other integrity problem is a bug
        # and must not be reported to the visitor as "email already registered".
        if User.objects.filter(email=command.email).exists():
            raise EmailAlreadyRegisteredError(command.email) from error
        raise

    # Log the id, not the email address: logs are not a place for personal data.
    logger.info("User registered: id=%s", user.pk)
    return user
