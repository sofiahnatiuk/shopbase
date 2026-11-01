from pathlib import Path

from django.contrib.auth import get_user_model
from django.core.files import File
from django.core.management.base import BaseCommand, CommandError

from apps.imports.exceptions import ImportFileError
from apps.imports.models import ImportJob
from apps.imports.services import format_for, run_import


class Command(BaseCommand):
    help = (
        "Import products from a .csv or .jsonl file (no size or row limit, unlike the admin "
        "upload). The job and its error report appear in the admin under Product imports."
    )

    def add_arguments(self, parser):
        parser.add_argument("path", help="The file to import.")
        parser.add_argument("--dry-run", action="store_true", help="Check only; save nothing.")
        parser.add_argument("--user", help="Email of the staff member to record as the importer.")

    def handle(self, *args, path, dry_run, user, **options):
        source = Path(path)
        if not source.is_file():
            raise CommandError(f"No such file: {source}")
        try:
            file_format = format_for(source.name)
        except ImportFileError as error:
            raise CommandError(str(error)) from None
        importer = None
        if user:
            importer = get_user_model().objects.filter(email__iexact=user, is_staff=True).first()
            if importer is None:
                raise CommandError(f"No staff user with email {user}")

        with source.open("rb") as handle:
            job = ImportJob(
                original_name=source.name,
                format=file_format,
                dry_run=dry_run,
                created_by=importer,
            )
            job.file.save(source.name, File(handle), save=False)
            job.save()
        job = run_import(job)

        for problem in job.errors:
            self.stdout.write(f"line {problem['line']} {problem['field']}: {problem['message']}")
        summary = (
            f"Import #{job.pk} {job.status}: {job.rows_total} rows, {job.rows_created} created, "
            f"{job.rows_updated} updated, {job.rows_unchanged} unchanged, {job.rows_failed} failed"
            + (" (dry run, nothing saved)" if job.dry_run else "")
        )
        if job.status == ImportJob.Status.FAILED:
            raise CommandError(f"{summary}. {job.file_error}")
        self.stdout.write(self.style.SUCCESS(summary))
