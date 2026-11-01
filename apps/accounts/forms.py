"""Forms for accounts.

The admin needs email-based versions of Django's user forms (the built-in ones assume
a ``username`` field). The storefront forms validate browser input; the registration
form hands a typed command to the service layer (decision D17).
"""

from typing import cast

from django import forms
from django.conf import settings
from django.contrib.auth import password_validation
from django.contrib.auth.forms import AdminUserCreationForm, AuthenticationForm, UserChangeForm
from django.core.exceptions import ValidationError
from django.utils.translation import gettext_lazy as _

from .models import Address, CustomerProfile, User
from .schemas import AddressCommand, ProfileUpdateCommand, RegistrationCommand
from .throttle import login_is_locked
from .validators import normalize_phone_number, timezone_names, validate_phone_number


class UserAdminCreationForm(AdminUserCreationForm):
    class Meta:
        model = User
        fields = ("email",)


class UserAdminChangeForm(UserChangeForm):
    class Meta:
        model = User
        fields = "__all__"


class RegistrationForm(forms.Form):
    """Customer sign-up. Checks the input only; creating the user is the service's job."""

    email = forms.EmailField(
        label=_("Email address"),
        max_length=254,
        widget=forms.EmailInput(attrs={"autocomplete": "email", "autofocus": True}),
    )
    first_name = forms.CharField(
        label=_("First name"),
        max_length=150,
        required=False,
        widget=forms.TextInput(attrs={"autocomplete": "given-name"}),
    )
    last_name = forms.CharField(
        label=_("Last name"),
        max_length=150,
        required=False,
        widget=forms.TextInput(attrs={"autocomplete": "family-name"}),
    )
    password1 = forms.CharField(
        label=_("Password"),
        strip=False,  # spaces can be part of a password
        widget=forms.PasswordInput(attrs={"autocomplete": "new-password"}),
        help_text=password_validation.password_validators_help_text_html(),
    )
    password2 = forms.CharField(
        label=_("Password confirmation"),
        strip=False,
        widget=forms.PasswordInput(attrs={"autocomplete": "new-password"}),
        help_text=_("Enter the same password as before, for verification."),
    )

    def clean(self):
        super().clean()
        cleaned_data = self.cleaned_data
        password1 = cleaned_data.get("password1")
        password2 = cleaned_data.get("password2")

        # Only compare and validate when both fields passed their own checks.
        if password1 and password2:
            if password1 != password2:
                self.add_error(
                    "password2",
                    ValidationError(
                        _("The two password fields didn't match."), code="password_mismatch"
                    ),
                )
            else:
                # An unsaved User lets the "too similar to your details" validator
                # compare the password with what the visitor just typed.
                candidate = User(
                    email=cleaned_data.get("email", ""),
                    first_name=cleaned_data.get("first_name", ""),
                    last_name=cleaned_data.get("last_name", ""),
                )
                try:
                    password_validation.validate_password(password1, candidate)
                except ValidationError as error:
                    self.add_error("password1", error)
        return cleaned_data

    def to_command(self, *, language: str = settings.LANGUAGE_CODE) -> RegistrationCommand:
        """Build the service input. Only valid after ``is_valid()`` returned True.

        ``language`` is the request's active language, which the form cannot know.
        """
        data = self.cleaned_data
        return RegistrationCommand(
            email=data["email"],
            password=data["password1"],
            first_name=data["first_name"],
            last_name=data["last_name"],
            language=language,
        )


class EmailAuthenticationForm(AuthenticationForm):
    """Login form whose first field is an email address instead of a username."""

    username = forms.EmailField(
        label=_("Email address"),
        widget=forms.EmailInput(attrs={"autocomplete": "email", "autofocus": True}),
    )

    def clean(self):
        # Say why the login is refused while the throttle is on, instead of the usual
        # "wrong email or password", which would only make the customer try again. It
        # reveals nothing: any typed email is locked the same way, account or not.
        email = self.cleaned_data.get("username")
        if email and login_is_locked(email):
            raise ValidationError(
                _("Too many failed attempts. Try again in %(minutes)d minutes."),
                code="login_locked",
                params={"minutes": settings.LOGIN_LOCKOUT_MINUTES},
            )
        return super().clean()


def _timezone_choices():
    # Called when the form is created, not at import time (see ``ProfileForm.__init__``).
    return [(name, name.replace("_", " ")) for name in sorted(timezone_names())]


class LanguageForm(forms.Form):
    """The language switcher: one of settings.LANGUAGES and where to go back to."""

    language = forms.ChoiceField(choices=settings.LANGUAGES)
    next = forms.CharField(required=False)


class ProfileForm(forms.Form):
    """Edit the customer's phone number, language and timezone."""

    phone = forms.CharField(
        label=_("Phone number"),
        # Room for separators such as "+380 (67) 123-45-67"; they are removed in clean_phone.
        max_length=32,
        required=False,
        widget=forms.TextInput(attrs={"autocomplete": "tel", "inputmode": "tel"}),
        help_text=_("International format with the country code, for example +380 67 123 4567."),
    )
    language = forms.ChoiceField(label=_("Preferred language"), choices=settings.LANGUAGES)
    timezone = forms.ChoiceField(
        label=_("Timezone"),
        help_text=_("Dates and times on the site are shown in this timezone."),
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        cast(forms.ChoiceField, self.fields["timezone"]).choices = _timezone_choices()

    @classmethod
    def initial_from(cls, profile: CustomerProfile) -> dict:
        return {"phone": profile.phone, "language": profile.language, "timezone": profile.timezone}

    def clean_phone(self):
        phone = normalize_phone_number(self.cleaned_data["phone"])
        if phone:
            validate_phone_number(phone)
        return phone

    def to_command(self) -> ProfileUpdateCommand:
        """Build the service input. Only valid after ``is_valid()`` returned True."""
        return ProfileUpdateCommand(**self.cleaned_data)


class AddressForm(forms.Form):
    """Add or edit a delivery address."""

    recipient_name = forms.CharField(
        label=_("Recipient name"),
        max_length=150,
        widget=forms.TextInput(attrs={"autocomplete": "name"}),
    )
    line1 = forms.CharField(
        label=_("Address line 1"),
        max_length=200,
        help_text=_("Street, house number"),
        widget=forms.TextInput(attrs={"autocomplete": "address-line1"}),
    )
    line2 = forms.CharField(
        label=_("Address line 2"),
        max_length=200,
        required=False,
        help_text=_("Apartment, floor, entrance (optional)"),
        widget=forms.TextInput(attrs={"autocomplete": "address-line2"}),
    )
    city = forms.CharField(
        label=_("City"),
        max_length=100,
        widget=forms.TextInput(attrs={"autocomplete": "address-level2"}),
    )
    postal_code = forms.CharField(
        label=_("Postal code"),
        max_length=20,
        widget=forms.TextInput(attrs={"autocomplete": "postal-code"}),
    )
    country = forms.ChoiceField(label=_("Country"), choices=settings.SHOP_SHIPPING_COUNTRIES)
    is_default = forms.BooleanField(label=_("Use as my default address"), required=False)

    def __init__(self, *args, address: Address | None = None, **kwargs):
        if address is not None:
            # Merged rather than setdefault: FormView always passes an "initial" dict.
            from_address = {name: getattr(address, name) for name in self.base_fields}
            kwargs["initial"] = {**from_address, **(kwargs.get("initial") or {})}
        super().__init__(*args, **kwargs)
        if address is not None and address.is_default:
            # The default can only move to another address, never be switched off, so the
            # box is shown ticked and locked. Disabled fields ignore submitted values.
            self.fields["is_default"].disabled = True
            self.fields["is_default"].help_text = _(
                "To change your default address, make another address the default."
            )

    def to_command(self) -> AddressCommand:
        """Build the service input. Only valid after ``is_valid()`` returned True."""
        return AddressCommand(**self.cleaned_data)
