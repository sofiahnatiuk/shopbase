from django import forms
from django.contrib import admin
from django.contrib.auth.admin import UserAdmin as DjangoUserAdmin
from django.utils.translation import gettext_lazy as _

from apps.common.admin import SingleFlagInlineFormSet
from apps.common.fields import EncryptedTextField

from .forms import UserAdminChangeForm, UserAdminCreationForm
from .models import Address, CustomerProfile, User


class CustomerProfileInline(admin.StackedInline):
    model = CustomerProfile
    can_delete = False
    # A one-line input instead of the textarea Django uses for text columns.
    formfield_overrides = {EncryptedTextField: {"widget": forms.TextInput}}


class AddressFormSet(SingleFlagInlineFormSet):
    flag_field = "is_default"


class AddressInline(admin.StackedInline):
    model = Address
    formset = AddressFormSet
    extra = 0
    formfield_overrides = {EncryptedTextField: {"widget": forms.TextInput}}
    # Staff edits here bypass the address services. AddressFormSet reports a second
    # default as a form error and moves the flag safely; the partial unique index is the
    # backstop. Unticking the only default is allowed here (staff may need it).


@admin.register(User)
class UserAdmin(DjangoUserAdmin):
    form = UserAdminChangeForm
    add_form = UserAdminCreationForm
    inlines = [CustomerProfileInline, AddressInline]

    ordering = ("email",)
    list_display = ("email", "first_name", "last_name", "is_staff", "is_active")
    search_fields = ("email", "first_name", "last_name")

    fieldsets = (
        (None, {"fields": ("email", "password")}),
        (_("Personal info"), {"fields": ("first_name", "last_name")}),
        (
            _("Permissions"),
            {"fields": ("is_active", "is_staff", "is_superuser", "groups", "user_permissions")},
        ),
        (_("Important dates"), {"fields": ("last_login", "date_joined")}),
    )
    add_fieldsets = (
        (
            None,
            {
                "classes": ("wide",),
                "fields": ("email", "usable_password", "password1", "password2"),
            },
        ),
    )

    readonly_fields = ("last_login", "date_joined")

    # Only superusers grant or change rights. Without this, a staff member allowed to edit
    # users (to fix a customer's name, say) could tick "superuser" on their own account.
    PRIVILEGE_FIELDS = ("is_staff", "is_superuser", "groups", "user_permissions")

    def get_readonly_fields(self, request, obj=None):
        fields = tuple(super().get_readonly_fields(request, obj))
        if not request.user.is_superuser:
            fields += self.PRIVILEGE_FIELDS
        return fields

    def has_change_permission(self, request, obj=None):
        # A superuser's account, including its password form, is changed by superusers only;
        # otherwise setting a superuser's password would be a way to take the account over.
        if obj is not None and obj.is_superuser and not request.user.is_superuser:
            return False
        return super().has_change_permission(request, obj)

    def has_delete_permission(self, request, obj=None):
        if obj is not None and obj.is_superuser and not request.user.is_superuser:
            return False
        return super().has_delete_permission(request, obj)

    def get_inlines(self, request, obj):
        # The "add user" page stays email + password only; the profile is created on
        # first use (services.ensure_profile) or edited here afterwards.
        return self.inlines if obj is not None else []
