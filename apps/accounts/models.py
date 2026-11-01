from django.conf import settings
from django.contrib.auth.models import AbstractBaseUser, BaseUserManager, PermissionsMixin
from django.db import models
from django.db.models.functions import Lower
from django.utils import timezone
from django.utils.translation import gettext_lazy as _

from apps.common.fields import EncryptedTextField

from .validators import validate_phone_number, validate_timezone_name


class UserManager(BaseUserManager["User"]):
    """Creates users identified by email address instead of a username."""

    @classmethod
    def normalize_email(cls, email):
        """Return the one canonical form of an email: trimmed and lower-case.

        Django's default only lower-cases the domain part. Here "Jane@X.com" and
        "jane@x.com" must be the same account, so everything is lower-cased. This is
        used when creating users, when looking them up to log in and in ``User.clean``.
        """
        return super().normalize_email((email or "").strip()).lower()

    def get_by_natural_key(self, email):
        # Called by ModelBackend.authenticate(); makes login case-insensitive.
        return self.get(email=self.normalize_email(email))

    def _create_user(self, email, password, **extra_fields):
        email = self.normalize_email(email)
        if not email:
            raise ValueError("The email address must be set.")
        user = self.model(email=email, **extra_fields)
        user.set_password(password)  # password=None stores an unusable password
        user.save(using=self._db)
        return user

    def create_user(self, email, password=None, **extra_fields):
        extra_fields.setdefault("is_staff", False)
        extra_fields.setdefault("is_superuser", False)
        return self._create_user(email, password, **extra_fields)

    def create_superuser(self, email, password=None, **extra_fields):
        extra_fields.setdefault("is_staff", True)
        extra_fields.setdefault("is_superuser", True)
        if extra_fields["is_staff"] is not True:
            raise ValueError("Superuser must have is_staff=True.")
        if extra_fields["is_superuser"] is not True:
            raise ValueError("Superuser must have is_superuser=True.")
        return self._create_user(email, password, **extra_fields)


class User(AbstractBaseUser, PermissionsMixin):
    """Custom user model (decision D2): email is the login identifier.

    Customer details live in ``CustomerProfile`` (and, later, ``Address``), so this
    model stays about authentication only.
    """

    email = models.EmailField(_("email address"), unique=True)
    first_name = models.CharField(_("first name"), max_length=150, blank=True)
    last_name = models.CharField(_("last name"), max_length=150, blank=True)
    is_staff = models.BooleanField(_("staff status"), default=False)
    is_active = models.BooleanField(_("active"), default=True)
    date_joined = models.DateTimeField(_("date joined"), default=timezone.now)

    objects = UserManager()

    USERNAME_FIELD = "email"
    REQUIRED_FIELDS = []

    class Meta:
        verbose_name = _("user")
        verbose_name_plural = _("users")
        constraints = [
            # Database-level guarantee that emails differing only by case are one account,
            # even for code paths that bypass the manager (admin forms, raw SQL, imports).
            models.UniqueConstraint(
                Lower("email"),
                name="accounts_user_email_ci_unique",
                violation_error_message=_("A user with this email address already exists."),
            ),
        ]

    def __str__(self):
        return self.email

    def clean(self):
        """Normalise the email for forms (e.g. the admin) that bypass the manager."""
        super().clean()
        self.email = type(self).objects.normalize_email(self.email)


class CustomerProfile(models.Model):
    """Customer details that are not needed to log in.

    Created together with the account by ``services.register_user``. Users created in
    the admin or with ``createsuperuser`` get theirs from ``services.ensure_profile``
    the first time it is needed.
    """

    user = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="profile",
        verbose_name=_("user"),
    )
    # Personal data, so encrypted at rest (decision D18). Stored normalised, e.g. "+380671234567".
    phone = EncryptedTextField(_("phone number"), blank=True, validators=[validate_phone_number])
    language = models.CharField(
        _("preferred language"),
        max_length=8,
        choices=settings.LANGUAGES,
        default=settings.LANGUAGE_CODE,
    )
    timezone = models.CharField(
        _("timezone"), max_length=64, default="UTC", validators=[validate_timezone_name]
    )

    class Meta:
        verbose_name = _("customer profile")
        verbose_name_plural = _("customer profiles")
        constraints = [
            # The database rejects unknown languages even from code that skips validation.
            # The timezone list changes with tzdata releases, so it is checked in Python only.
            models.CheckConstraint(
                condition=models.Q(language__in=[code for code, _name in settings.LANGUAGES]),
                name="accounts_profile_language_valid",
            ),
        ]

    def __str__(self):
        return f"Profile of user {self.user_id}"


class Address(models.Model):
    """A delivery address in the customer's address book.

    Orders will copy the address they ship to (a snapshot), so editing or deleting an
    address here never changes an existing order.
    """

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="addresses",
        verbose_name=_("user"),
    )
    recipient_name = models.CharField(_("recipient name"), max_length=150)
    # The street lines pinpoint where someone lives, so they are encrypted at rest (D18).
    # City, postal code and country stay readable: they are needed for delivery zones and
    # sales reports, and on their own do not identify a home.
    line1 = EncryptedTextField(_("address line 1"))
    line2 = EncryptedTextField(_("address line 2"), blank=True)
    city = models.CharField(_("city"), max_length=100)
    postal_code = models.CharField(_("postal code"), max_length=20)
    country = models.CharField(_("country"), max_length=2, choices=settings.SHOP_SHIPPING_COUNTRIES)
    is_default = models.BooleanField(_("default address"), default=False)

    class Meta:
        verbose_name = _("address")
        verbose_name_plural = _("addresses")
        # Default address first, then in the order they were added.
        ordering = ["-is_default", "id"]
        constraints = [
            # A partial unique index: at most one row per user WHERE is_default. The service
            # keeps this true; the index makes it impossible to break even by mistake.
            models.UniqueConstraint(
                fields=["user"],
                condition=models.Q(is_default=True),
                name="accounts_address_one_default_per_user",
                violation_error_message=_("This customer already has a default address."),
            ),
        ]

    def __str__(self):
        # No street details: this string appears in logs and admin messages.
        return f"Address {self.pk} of user {self.user_id}"


class FailedLogin(models.Model):
    """One failed login attempt, kept briefly to slow down password guessing (see throttle.py).

    Only a SHA-256 hash of the email that was typed is stored: enough to count attempts per
    address, without keeping a list of the addresses people (or attackers) tried.
    """

    email_hash = models.CharField(_("email hash"), max_length=64)
    created_at = models.DateTimeField(_("time"))

    class Meta:
        verbose_name = _("failed login")
        verbose_name_plural = _("failed logins")
        indexes = [models.Index(fields=["email_hash", "created_at"])]

    def __str__(self):
        return f"Failed login at {self.created_at:%Y-%m-%d %H:%M}"
