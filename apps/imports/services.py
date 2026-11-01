"""Running a product import: read rows, validate each, apply each through catalog/inventory.

One bad row never stops the import: every row runs in its own savepoint, and a failure is
recorded with its line number, field and message.

A dry run does the real work inside one transaction that is rolled back at the end, so it
reports exactly what a real run would: missing categories, stock below what is reserved, and
also rows that depend on earlier rows of the same file (a product created on line 3 and
updated on line 7). There is no separate set of "dry run" checks to keep in step.
"""

import logging
from pathlib import Path

from django.db import transaction
from pydantic import ValidationError

from apps.catalog.exceptions import ProductDataError
from apps.catalog.services import upsert_product
from apps.common.clock import Clock, system_clock
from apps.inventory.exceptions import StockAdjustmentError
from apps.inventory.services import set_on_hand

from .exceptions import ImportFileError
from .models import ImportJob
from .readers import READERS
from .schemas import ProductRow

logger = logging.getLogger(__name__)

# Keeps the stored report readable; the counters still count every failed row.
MAX_REPORTED_ERRORS = 1000

FORMATS_BY_EXTENSION = {".csv": ImportJob.Format.CSV, ".jsonl": ImportJob.Format.JSONL}


class _DryRunFinished(Exception):
    """Raised at the end of a dry run to roll its whole transaction back."""


def format_for(filename: str) -> str:
    """The import format for a file name, by its extension (``.csv`` or ``.jsonl``).

    Raises:
        ImportFileError: any other extension.
    """
    try:
        return FORMATS_BY_EXTENSION[Path(filename).suffix.lower()]
    except KeyError:
        raise ImportFileError("Upload a .csv or .jsonl file.") from None


def run_import(
    job: ImportJob, *, max_rows: int | None = None, clock: Clock = system_clock
) -> ImportJob:
    """Process the job's file. Never raises: the job records what happened.

    Bad data is reported per row or, for the whole file, as ``file_error``. An unexpected
    error (a bug, the database going away) also ends the job as FAILED instead of leaving it
    "running" for ever; the traceback goes to the log. Rows before it are kept, as in any
    real run (each row is its own savepoint), and the message says so.
    """
    job.status = ImportJob.Status.RUNNING
    job.started_at = clock.now()
    job.save(update_fields=["status", "started_at"])
    note = f"import #{job.pk}"

    try:
        with job.file.open("rb") as binary:
            if job.dry_run:
                try:
                    with transaction.atomic():
                        _process_rows(job, binary, note, max_rows)
                        raise _DryRunFinished
                except _DryRunFinished:
                    pass
            else:
                _process_rows(job, binary, note, max_rows)
    except ImportFileError as error:
        job.status = ImportJob.Status.FAILED
        job.file_error = str(error)
    except Exception:
        logger.exception("Import %s stopped by an unexpected error", job.pk)
        job.status = ImportJob.Status.FAILED
        job.file_error = (
            f"The import stopped unexpectedly after {job.rows_total} rows; rows before that "
            "were applied (none in a dry run). The details are in the server log."
        )
    else:
        job.status = ImportJob.Status.DONE

    job.finished_at = clock.now()
    job.save()
    logger.info(
        "Import %s %s: rows=%s created=%s updated=%s unchanged=%s failed=%s dry_run=%s",
        job.pk,
        job.status,
        job.rows_total,
        job.rows_created,
        job.rows_updated,
        job.rows_unchanged,
        job.rows_failed,
        job.dry_run,
    )
    return job


def _process_rows(job: ImportJob, binary, note: str, max_rows: int | None) -> None:
    for raw in READERS[job.format](binary):
        if max_rows is not None and job.rows_total >= max_rows:
            raise ImportFileError(
                f"More than {max_rows} rows; use the import_products command for big files."
            )
        job.rows_total += 1
        outcome = _process(job, raw, note)
        if outcome is not None:
            setattr(job, f"rows_{outcome}", getattr(job, f"rows_{outcome}") + 1)


def _process(job: ImportJob, raw, note: str) -> str | None:
    """Apply one row. Returns "created", "updated" or "unchanged"; None if it failed."""
    if raw.problem:
        _fail(job, raw.line, "", raw.problem)
        return None
    try:
        row = ProductRow(**raw.data)
    except ValidationError as error:
        for issue in error.errors(include_url=False, include_input=False):
            field = str(issue["loc"][0]) if issue["loc"] else ""
            _fail(job, raw.line, field, issue["msg"], count=False)
        job.rows_failed += 1
        return None

    try:
        with transaction.atomic():  # a savepoint: a failing row undoes only itself
            return _apply(job, row, note)
    except ProductDataError as error:
        _fail(job, raw.line, error.field, error.message)
    except StockAdjustmentError as error:
        _fail(job, raw.line, "on_hand", str(error))
    return None


def _apply(job: ImportJob, row: ProductRow, note: str) -> str:
    result = upsert_product(row.to_command())
    outcome = result.outcome
    if row.on_hand is not None:
        changed = set_on_hand(result.product, row.on_hand, actor=job.created_by, note=note)
        if changed and outcome == "unchanged":
            outcome = "updated"
    return outcome


def _fail(job: ImportJob, line: int, field: str, message: str, *, count=True) -> None:
    if len(job.errors) < MAX_REPORTED_ERRORS:
        job.errors.append({"line": line, "field": field, "message": message})
    if count:
        job.rows_failed += 1
