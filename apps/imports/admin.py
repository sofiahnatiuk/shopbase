import csv

from django.conf import settings
from django.contrib import admin, messages
from django.core.exceptions import PermissionDenied
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect
from django.urls import path, reverse
from django.utils.html import format_html, format_html_join
from django.utils.translation import gettext_lazy as _

from .forms import ImportUploadForm
from .models import ImportJob
from .services import run_import


@admin.register(ImportJob)
class ImportJobAdmin(admin.ModelAdmin):
    """Upload a file to start an import (it runs straight away); afterwards the job is a
    read-only record with its counters, errors and an error report download."""

    list_display = (
        "id",
        "original_name",
        "status",
        "dry_run",
        "rows_total",
        "rows_created",
        "rows_updated",
        "rows_failed",
        "created_by",
        "created_at",
    )
    list_filter = ("status", "dry_run", "format")
    list_select_related = ("created_by",)
    readonly_fields = (
        "original_name",
        "format",
        "dry_run",
        "status",
        "file_error",
        "rows_total",
        "rows_created",
        "rows_updated",
        "rows_unchanged",
        "rows_failed",
        "error_table",
        "created_by",
        "created_at",
        "started_at",
        "finished_at",
    )

    def has_add_permission(self, request):
        return request.user.has_perm("imports.run_import")

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False

    def get_form(self, request, obj=None, change=False, **kwargs):
        if obj is None:
            kwargs["form"] = ImportUploadForm
            kwargs["fields"] = ("file", "dry_run")
        return super().get_form(request, obj, change, **kwargs)

    def get_fields(self, request, obj=None):
        return ("file", "dry_run") if obj is None else self.readonly_fields

    def get_readonly_fields(self, request, obj=None):
        return () if obj is None else self.readonly_fields

    def save_model(self, request, obj, form, change):
        obj.created_by = request.user
        obj.original_name = form.cleaned_data["file"].name
        obj.format = form.file_format
        super().save_model(request, obj, form, change)
        run_import(obj, max_rows=settings.IMPORT_MAX_ROWS)
        level = messages.ERROR if obj.status == ImportJob.Status.FAILED else messages.INFO
        self.message_user(
            request,
            _("Import finished: %(created)d created, %(updated)d updated, %(failed)d failed.")
            % {"created": obj.rows_created, "updated": obj.rows_updated, "failed": obj.rows_failed},
            level,
        )

    def response_add(self, request, obj, post_url_continue=None):
        # Straight to the job's page with its results, not back to the empty form.
        return redirect("admin:imports_importjob_change", obj.pk)

    @admin.display(description=_("errors"))
    def error_table(self, job):
        if not job.errors:
            return "-"
        rows = format_html_join(
            "",
            "<tr><td>{}</td><td>{}</td><td>{}</td></tr>",
            ((error["line"], error["field"], error["message"]) for error in job.errors),
        )
        download = reverse("admin:imports_importjob_errors", args=[job.pk])
        return format_html(
            '<p><a href="{}">{}</a></p><table><thead><tr><th>{}</th><th>{}</th><th>{}</th>'
            "</tr></thead><tbody>{}</tbody></table>",
            download,
            _("Download as CSV"),
            _("Line"),
            _("Field"),
            _("Message"),
            rows,
        )

    def get_urls(self):
        return [
            path(
                "<int:pk>/errors.csv",
                self.admin_site.admin_view(self.errors_csv),
                name="imports_importjob_errors",
            ),
            *super().get_urls(),
        ]

    def errors_csv(self, request, pk):
        """The error report as a CSV, to fix the original file and upload it again."""
        job = get_object_or_404(ImportJob, pk=pk)
        if not self.has_view_permission(request, job):
            raise PermissionDenied
        response = HttpResponse(content_type="text/csv; charset=utf-8")
        response["Content-Disposition"] = f'attachment; filename="import-{job.pk}-errors.csv"'
        response.write("\ufeff")  # byte-order mark, so Excel opens it as UTF-8
        writer = csv.writer(response)
        writer.writerow(["line", "field", "message"])
        writer.writerows((error["line"], error["field"], error["message"]) for error in job.errors)
        return response
