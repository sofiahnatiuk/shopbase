from django.db import models
from django.utils.translation import gettext_lazy as _


class Report(models.Model):  # noqa: DJ008 - never instantiated, so no __str__
    """No table and no data: Django permissions belong to a model, and this one exists only to
    carry ``reports.view_reports``. Reports read the database through SQLAlchemy (D5), not
    through Django models."""

    class Meta:
        managed = False  # Django never creates, changes or drops a table for this model
        default_permissions = ()  # no add/change/delete/view
        permissions = [("view_reports", _("Can view sales and stock reports"))]
