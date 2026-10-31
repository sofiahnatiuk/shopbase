"""Business operations for accounts. Views call these; they never touch ``request``."""

import logging

from django.db import IntegrityError, transaction

from .exceptions import EmailAlreadyRegisteredError
from .models import CustomerProfile, User
from .schemas import ProfileUpdateCommand, RegistrationCommand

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
            # Same transaction: there is never an account without a profile.
            CustomerProfile.objects.create(user=user)
    except IntegrityError as error:
        # Only translate the error we expect. Any other integrity problem is a bug
        # and must not be reported to the visitor as "email already registered".
        if User.objects.filter(email=command.email).exists():
            raise EmailAlreadyRegisteredError(command.email) from error
        raise

    # Log the id, not the email address: logs are not a place for personal data.
    logger.info("User registered: id=%s", user.pk)
    return user


def ensure_profile(user: User) -> CustomerProfile:
    """Return the user's profile, creating an empty one if it does not exist yet.

    Customers get a profile at registration. This covers users created another way
    (the admin, ``createsuperuser``), so callers never have to handle a missing profile.
    """
    profile, created = CustomerProfile.objects.get_or_create(user=user)
    if created:
        logger.info("Customer profile created on first use: user id=%s", user.pk)
    return profile


def update_profile(user: User, command: ProfileUpdateCommand) -> CustomerProfile:
    """Save new profile values. The command has already been validated."""
    profile = ensure_profile(user)
    profile.phone = command.phone
    profile.language = command.language
    profile.timezone = command.timezone
    profile.save(update_fields=["phone", "language", "timezone"])
    # No field values in the log: the phone number is personal data.
    logger.info("Customer profile updated: user id=%s", user.pk)
    return profile
