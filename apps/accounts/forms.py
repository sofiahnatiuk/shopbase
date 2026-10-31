"""Forms for accounts.

The admin needs email-based versions of Django's user forms (the built-in ones assume
a ``username`` field). The storefront forms validate browser input; the registration
form hands a typed command to the service layer (decision D17).
"""

from django import forms
from django.contrib.auth import password_validation
from django.contrib.auth.forms import AdminUserCreationForm, AuthenticationForm, UserChangeForm
from django.core.exceptions import ValidationError
from django.utils.translation import gettext_lazy as _

from .models import User
from .schemas import RegistrationCommand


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
        cleaned_data = super().clean()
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

    def to_command(self) -> RegistrationCommand:
        """Build the service input. Only valid after ``is_valid()`` returned True."""
        data = self.cleaned_data
        return RegistrationCommand(
            email=data["email"],
            password=data["password1"],
            first_name=data["first_name"],
            last_name=data["last_name"],
        )


class EmailAuthenticationForm(AuthenticationForm):
    """Login form whose first field is an email address instead of a username."""

    username = forms.EmailField(
        label=_("Email address"),
        widget=forms.EmailInput(attrs={"autocomplete": "email", "autofocus": True}),
    )
