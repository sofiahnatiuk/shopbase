"""Admin helpers shared by several apps."""

from typing import cast

from django.contrib import admin
from django.core.exceptions import ValidationError
from django.db import models
from django.forms.models import BaseInlineFormSet
from django.utils.translation import gettext_lazy as _


class SingleFlagInlineFormSet(BaseInlineFormSet):
    """Inline formset for rows where at most one per parent may have ``flag_field`` set,
    such as a customer's default address or a product's main image.

    Two things Django does not do for us:
    - It does not check conditional unique constraints across the forms of an inline, so
      ticking the flag on two rows would reach the database and fail with a server error.
      ``clean()`` reports it as a normal form error instead.
    - It saves rows in form order. Moving the flag from row A to row B fails if B is saved
      while A still has it, because the partial unique index is checked per statement.
      Today the flagged row is listed first (model ordering), but correctness should not
      hang on display order, so ``save()`` clears the old flag in the database first.
    """

    flag_field: str  # set by subclasses, e.g. "is_default"
    model: type[models.Model]  # always set for an inline formset

    def _flagged_forms(self):
        # Unused extra forms have empty cleaned_data; rows marked for deletion do not count.
        return [
            form
            for form in self.forms
            if form.cleaned_data
            and not form.cleaned_data.get("DELETE")
            and form.cleaned_data.get(self.flag_field)
        ]

    def clean(self):
        super().clean()
        if any(self.errors):
            return
        if len(self._flagged_forms()) > 1:
            field = cast(models.Field, self.model._meta.get_field(self.flag_field))
            label = field.verbose_name
            raise ValidationError(
                _("Only one row can have “%(label)s” ticked.") % {"label": label},
                code="single_flag",
            )

    def save(self, commit=True):
        if commit:
            flagged = self._flagged_forms()
            keep_pk = flagged[0].instance.pk if flagged else None
            # Runs inside the admin's transaction, so it is undone if a later save fails.
            current = self.model._default_manager.filter(
                **{self.fk.name: self.instance, self.flag_field: True}
            )
            if keep_pk:
                current = current.exclude(pk=keep_pk)
            current.update(**{self.flag_field: False})
        return super().save(commit=commit)


class ReadOnlyModelAdmin(admin.ModelAdmin):
    """For data that changes only through the services (ledger, payments, orders, carts):
    staff with the "view" permission see it; nobody adds, edits or deletes it in the admin.

    A subclass may still open one door, e.g. ``ImportJobAdmin`` allows adding (uploading).
    """

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


class ReadOnlyInlineMixin:
    """For inlines: rows shown on the parent's page, never added, changed or deleted there."""

    extra = 0
    can_delete = False

    def has_add_permission(self, request, obj=None):
        return False

    def has_change_permission(self, request, obj=None):
        return False


class ReadOnlyTabularInline(ReadOnlyInlineMixin, admin.TabularInline):
    """A read-only inline shown as a table (one row per object)."""


class ReadOnlyStackedInline(ReadOnlyInlineMixin, admin.StackedInline):
    """A read-only inline shown as a form (one block per object)."""
