import uuid
from pathlib import Path

from django.conf import settings
from django.db import models
from django.utils.translation import gettext_lazy as _


def import_file_path(job, filename):
    """Stored under a random name; the uploaded name is kept only for display."""
    return f"imports/{uuid.uuid4().hex}{Path(filename).suffix.lower()}"


class ImportJob(models.Model):
    """One product import: the uploaded file, what happened, and every row that failed."""

    class Status(models.TextChoices):
        PENDING = "pending", _("Pending")
        RUNNING = "running", _("Running")
        DONE = "done", _("Done")  # finished; individual rows may still have failed
        FAILED = "failed", _("Failed")  # the file itself could not be read

    class Format(models.TextChoices):
        CSV = "csv", _("CSV")
        JSONL = "jsonl", _("JSON Lines")

    file = models.FileField(_("file"), upload_to=import_file_path)
    original_name = models.CharField(_("file name"), max_length=255)
    format = models.CharField(_("format"), max_length=8, choices=Format.choices)
    dry_run = models.BooleanField(
        _("dry run"), default=False, help_text=_("Check every row and report, but save nothing.")
    )
    status = models.CharField(
        _("status"), max_length=8, choices=Status.choices, default=Status.PENDING
    )
    rows_total = models.PositiveIntegerField(_("rows read"), default=0)
    rows_created = models.PositiveIntegerField(_("products created"), default=0)
    rows_updated = models.PositiveIntegerField(_("products updated"), default=0)
    rows_unchanged = models.PositiveIntegerField(_("products unchanged"), default=0)
    rows_failed = models.PositiveIntegerField(_("rows failed"), default=0)
    # [{"line": 7, "field": "price", "message": "..."}], at most MAX_REPORTED_ERRORS entries.
    errors = models.JSONField(_("errors"), default=list, blank=True)
    # Why the whole file failed (wrong header, not UTF-8...); empty otherwise.
    file_error = models.TextField(_("file error"), blank=True)
    # Empty for runs of the import_products command without --user.
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="+",
        verbose_name=_("started by"),
    )
    # Labels differ from the counters above: two fields called "created" read ambiguously.
    created_at = models.DateTimeField(_("uploaded"), auto_now_add=True)
    started_at = models.DateTimeField(_("started"), null=True, blank=True)
    finished_at = models.DateTimeField(_("finished"), null=True, blank=True)

    class Meta:
        verbose_name = _("product import")
        verbose_name_plural = _("product imports")
        ordering = ["-created_at", "-id"]
        permissions = [("run_import", _("Can run product imports"))]

    def __str__(self):
        return f"Import #{self.pk} ({self.original_name})"
