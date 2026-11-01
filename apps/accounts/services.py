"""Business operations for accounts. Views call these; they never touch ``request``."""

import logging

from django.db import IntegrityError, transaction
from django.views.decorators.debug import sensitive_variables

from .exceptions import EmailAlreadyRegisteredError
from .models import Address, CustomerProfile, User
from .schemas import AddressCommand, ProfileUpdateCommand, RegistrationCommand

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
            CustomerProfile.objects.create(user=user, language=command.language)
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


# The command holds the plain phone number; keep it out of error reports.
@sensitive_variables("command")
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


def change_language(user: User, language: str) -> CustomerProfile:
    """Save the language chosen with the language switcher as the preferred language.

    ``language`` must already be one of settings.LANGUAGES (the database CHECK
    constraint rejects anything else).
    """
    profile = ensure_profile(user)
    if profile.language != language:
        profile.language = language
        profile.save(update_fields=["language"])
        logger.info("Preferred language changed: user id=%s language=%s", user.pk, language)
    return profile


# --- address book ----------------------------------------------------------------
#
# Rule: a customer with addresses always has exactly one default; one without has none.
# Every change locks the customer's user row first, so two requests for the same customer
# (for example "make default" clicked in two tabs) run one after the other instead of
# racing each other into the one-default-per-user unique index.

_ADDRESS_FIELDS = ("recipient_name", "line1", "line2", "city", "postal_code", "country")


def _lock_address_book(user_id: int) -> None:
    # SELECT ... FOR UPDATE on the user row; held until the surrounding transaction ends.
    User.objects.select_for_update().only("pk").get(pk=user_id)


def _lock_for(address: Address) -> None:
    """Lock the owner's address book, then re-read the default flag.

    The caller loaded ``address`` before the lock; another request may have moved the
    default in between, and decisions below depend on the current value.
    """
    _lock_address_book(address.user_id)
    address.refresh_from_db(fields=["is_default"])


def _clear_default(user_id: int) -> None:
    # Must run before another address is marked default: the unique index is checked
    # per statement, so two defaults may not exist even for a moment.
    Address.objects.filter(user_id=user_id, is_default=True).update(is_default=False)


# The command holds the plain street lines. ``with transaction.atomic()`` rather than the
# decorator: a decorator's wrapper frame would hold the command in its ``args``, where
# ``sensitive_variables`` cannot hide it.
@sensitive_variables("command")
def add_address(user: User, command: AddressCommand) -> Address:
    """Add an address. The first address always becomes the default."""
    with transaction.atomic():
        _lock_address_book(user.pk)
        make_default = command.is_default or not Address.objects.filter(user_id=user.pk).exists()
        if make_default:
            _clear_default(user.pk)
        address = Address.objects.create(
            user=user,
            is_default=make_default,
            **{field: getattr(command, field) for field in _ADDRESS_FIELDS},
        )
    logger.info("Address added: id=%s user id=%s", address.pk, user.pk)
    return address


@sensitive_variables("command")
def update_address(address: Address, command: AddressCommand) -> Address:
    """Change an address. ``is_default=False`` never removes the default flag: the
    default only moves when another address is made the default."""
    with transaction.atomic():
        _lock_for(address)
        if command.is_default and not address.is_default:
            _clear_default(address.user_id)
            address.is_default = True
        for field in _ADDRESS_FIELDS:
            setattr(address, field, getattr(command, field))
        address.save()
    logger.info("Address updated: id=%s user id=%s", address.pk, address.user_id)
    return address


@transaction.atomic
def set_default_address(address: Address) -> Address:
    """Make ``address`` the customer's default; the previous default loses the flag."""
    _lock_for(address)
    if not address.is_default:
        _clear_default(address.user_id)
        address.is_default = True
        address.save(update_fields=["is_default"])
    return address


@transaction.atomic
def delete_address(address: Address) -> None:
    """Delete an address. If it was the default, the oldest remaining one takes over."""
    user_id = address.user_id
    _lock_for(address)
    was_default = address.is_default
    address_id = address.pk
    address.delete()
    if was_default:
        successor = Address.objects.filter(user_id=user_id).order_by("id").first()
        if successor is not None:
            successor.is_default = True
            successor.save(update_fields=["is_default"])
    logger.info("Address deleted: id=%s user id=%s", address_id, user_id)
