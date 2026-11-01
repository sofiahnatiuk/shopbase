"""Product imports: the catalog upsert, stock levels, run_import, the command and the admin."""

from decimal import Decimal
from unittest import mock

import pytest
from django.contrib.auth.models import Permission
from django.core.files.base import ContentFile
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from apps.catalog.exceptions import ProductDataError
from apps.catalog.models import Product
from apps.catalog.schemas import ProductUpsertCommand
from apps.catalog.services import upsert_product
from apps.imports import services as import_services
from apps.imports.models import ImportJob
from apps.imports.services import run_import
from apps.inventory.exceptions import StockAdjustmentError
from apps.inventory.models import StockItem, StockMovement
from apps.inventory.selectors import stock_mismatches
from apps.inventory.services import receive_stock, reserve, set_on_hand

pytestmark = pytest.mark.django_db

D = Decimal


@pytest.fixture
def tea_category(make_category):
    return make_category("Tea", slug="tea")


@pytest.fixture(autouse=True)
def stock_stays_consistent():
    yield
    assert stock_mismatches() == []


def job_for(text, *, file_format="csv", dry_run=False, user=None):
    job = ImportJob(
        original_name=f"products.{file_format}",
        format=file_format,
        dry_run=dry_run,
        created_by=user,
    )
    job.file.save(f"products.{file_format}", ContentFile(text.encode("utf-8")), save=False)
    job.save()
    return job


def on_hand(sku):
    return StockItem.objects.get(product__sku=sku).on_hand


# --- catalog upsert ----------------------------------------------------------------


def test_upsert_creates_a_product(tea_category):
    result = upsert_product(
        ProductUpsertCommand(sku=" tea-1 ", name="Green tea", price=D("12.50"), category_slug="tea")
    )

    assert result.outcome == "created"
    assert (result.product.sku, result.product.slug, result.product.is_active) == (
        "TEA-1",
        "green-tea",
        True,
    )


@pytest.mark.parametrize("missing", ["name", "price", "category_slug"])
def test_a_new_product_needs_name_price_and_category(tea_category, missing):
    fields = {"sku": "NEW", "name": "New", "price": D("1.00"), "category_slug": "tea"}
    fields[missing] = None

    with pytest.raises(ProductDataError, match="required for a new product"):
        upsert_product(ProductUpsertCommand(**fields))


def test_unknown_category_is_refused_not_created(tea_category):
    with pytest.raises(ProductDataError, match="no category with slug 'coffe'"):
        upsert_product(ProductUpsertCommand(sku="X", name="X", price=D("1"), category_slug="coffe"))


def test_upsert_changes_only_the_given_fields(make_product, tea_category):
    product = make_product(sku="TEA-1", name="Green tea", price="12.50", description="Fresh")

    result = upsert_product(ProductUpsertCommand(sku="tea-1", price=D("13.00")))

    product.refresh_from_db()
    assert result.outcome == "updated"
    assert (product.name, product.price, product.description) == ("Green tea", D("13.00"), "Fresh")


def test_same_values_mean_unchanged(make_product):
    make_product(sku="TEA-1", name="Green tea", price="12.50")

    assert (
        upsert_product(ProductUpsertCommand(sku="TEA-1", price=D("12.50"))).outcome == "unchanged"
    )


# --- set_on_hand -------------------------------------------------------------------


def test_set_on_hand_records_the_difference(make_product):
    product = make_product()
    receive_stock(product, 10)

    assert set_on_hand(product, 7, note="stocktake") == -3
    assert set_on_hand(product, 7) == 0  # no change, nothing recorded
    movements = list(
        StockMovement.objects.filter(stock_item__product=product)
        .order_by("id")
        .values_list("kind", "on_hand_delta")
    )
    assert movements == [("restock", 10), ("adjustment", -3)]


def test_set_on_hand_cannot_go_below_reserved(make_product):
    product = make_product()
    receive_stock(product, 10)
    reserve({product.pk: 6})

    with pytest.raises(StockAdjustmentError, match="6 units are reserved"):
        set_on_hand(product, 5)


# --- run_import --------------------------------------------------------------------

MIXED_FILE = """sku,name,price,category,on_hand,is_active
NEW-1,Sencha,12.50,tea,20,yes
OLD-1,,15.00,,,
OLD-2,,,,,
BAD-1,Broken,12,50,tea,5,yes
BAD-2,Too cheap,0,tea,,
BAD-3,No category,5.00,coffee,,
NEW-2,Matcha,30.00,tea,,no
"""


def test_a_mixed_file_imports_the_good_rows_and_reports_the_bad_ones(
    make_product, tea_category, django_user_model
):
    staff = django_user_model.objects.create_user("staff@example.com", "x", is_staff=True)
    make_product(sku="OLD-1", price="14.00")
    make_product(sku="OLD-2", price="14.00")

    job = run_import(job_for(MIXED_FILE, user=staff))

    assert job.status == ImportJob.Status.DONE
    assert (
        job.rows_total,
        job.rows_created,
        job.rows_updated,
        job.rows_unchanged,
        job.rows_failed,
    ) == (7, 2, 1, 1, 3)
    assert [(e["line"], e["field"]) for e in job.errors] == [(5, ""), (6, "price"), (7, "category")]
    assert Product.objects.get(sku="OLD-1").price == D("15.00")
    assert Product.objects.get(sku="NEW-2").is_active is False
    assert on_hand("NEW-1") == 20
    movement = StockMovement.objects.get(stock_item__product__sku="NEW-1")
    assert (movement.kind, movement.note, movement.actor) == (
        "adjustment",
        f"import #{job.pk}",
        staff,
    )


def test_dry_run_reports_the_same_and_saves_nothing(make_product, tea_category):
    make_product(sku="OLD-1", price="14.00")
    make_product(sku="OLD-2", price="14.00")

    job = run_import(job_for(MIXED_FILE, dry_run=True))

    assert (job.rows_created, job.rows_updated, job.rows_unchanged, job.rows_failed) == (2, 1, 1, 3)
    assert not Product.objects.filter(sku__in=["NEW-1", "NEW-2"]).exists()
    assert Product.objects.get(sku="OLD-1").price == D("14.00")
    assert not StockItem.objects.filter(product__sku="NEW-1").exists()


def test_stock_below_reserved_fails_only_that_row(make_product, tea_category):
    product = make_product(sku="OLD-1")
    receive_stock(product, 10)
    reserve({product.pk: 6})

    job = run_import(job_for("sku,on_hand\nOLD-1,5\n"))

    assert job.rows_failed == 1
    assert job.errors[0]["field"] == "on_hand"
    assert on_hand("OLD-1") == 10


def test_jsonl_files_import_too(tea_category):
    text = (
        '{"sku": "J-1", "name": "Pu-erh", "price": 22.40, "category": "tea", "on_hand": 3}\n'
        '{"sku": "J-2", "price": "1,5"}\n'
    )

    job = run_import(job_for(text, file_format="jsonl"))

    assert (job.rows_created, job.rows_failed) == (1, 1)
    assert Product.objects.get(sku="J-1").price == D("22.40")


def test_a_bad_header_fails_the_job_without_touching_anything(tea_category):
    job = run_import(job_for("name,price\nTea,1.00\n"))

    assert job.status == ImportJob.Status.FAILED
    assert "'sku' column" in job.file_error
    assert job.rows_total == 0


def test_too_many_rows_stops_the_job(tea_category):
    text = "sku,name,price,category\n" + "".join(f"S-{n},P{n},1.00,tea\n" for n in range(5))

    job = run_import(job_for(text), max_rows=3)

    assert job.status == ImportJob.Status.FAILED
    assert "More than 3 rows" in job.file_error
    assert job.rows_created == 3  # rows before the limit were imported


def test_the_error_report_is_capped_but_every_failure_is_counted(tea_category, monkeypatch):
    monkeypatch.setattr("apps.imports.services.MAX_REPORTED_ERRORS", 2)
    text = "sku,price\n" + "".join(f"X-{n},0\n" for n in range(5))

    job = run_import(job_for(text))

    assert (job.rows_failed, len(job.errors)) == (5, 2)


def test_query_cost_per_row_stays_the_same_as_the_file_grows(tea_category):
    """No N+1: each row costs the same fixed number of queries (savepoints, product lock,
    category lookup, stock row, ledger insert), whether the file has 10 rows or 30."""

    def queries_for(count, offset):
        text = "sku,name,price,category,on_hand\n" + "".join(
            # Unique names: a repeated name costs one extra slug lookup per collision
            # ("p1", "p1-2"...), which would make later batches look more expensive.
            f"Q-{offset + n},P{offset + n},1.00,tea,5\n"
            for n in range(count)
        )
        job = job_for(text)
        with CaptureQueriesContext(connection) as context:
            run_import(job)
        return len(context)

    ten, twenty, thirty = queries_for(10, 0), queries_for(20, 100), queries_for(30, 300)

    assert twenty - ten == thirty - twenty, (ten, twenty, thirty)


def test_an_unexpected_error_ends_the_job_as_failed_not_running(tea_category, caplog):
    job = job_for("sku,name,price,category\nA-1,Tea,1.00,tea\nA-2,Mug,2.00,tea\n")
    real_apply = import_services._apply

    def apply_with_a_bug_on_the_second_row(job, row, note):
        if row.sku == "A-2":
            raise RuntimeError("a bug")
        return real_apply(job, row, note)

    with mock.patch.object(import_services, "_apply", apply_with_a_bug_on_the_second_row):
        run_import(job)

    job.refresh_from_db()
    assert job.status == ImportJob.Status.FAILED
    assert job.finished_at is not None
    assert "stopped unexpectedly after 2 rows" in job.file_error
    assert f"Import {job.pk} stopped by an unexpected error" in caplog.text
    assert Product.objects.filter(sku="A-1").exists()  # the row before the error was kept


# --- management command ------------------------------------------------------------


def test_command_imports_a_file(tmp_path, tea_category, capsys):
    path = tmp_path / "products.csv"
    path.write_text("sku,name,price,category\nC-1,Oolong,9.00,tea\n", encoding="utf-8")

    call_command("import_products", str(path))

    assert "1 created" in capsys.readouterr().out
    assert Product.objects.filter(sku="C-1").exists()
    assert ImportJob.objects.get().created_by is None


def test_command_dry_run_and_failures(tmp_path, tea_category, capsys):
    good = tmp_path / "good.csv"
    good.write_text("sku,name,price,category\nC-1,Oolong,9.00,tea\n", encoding="utf-8")
    call_command("import_products", str(good), "--dry-run")
    assert "dry run, nothing saved" in capsys.readouterr().out
    assert not Product.objects.exists()

    bad = tmp_path / "bad.csv"
    bad.write_text("name\nOolong\n", encoding="utf-8")
    with pytest.raises(CommandError, match="'sku' column"):
        call_command("import_products", str(bad))
    with pytest.raises(CommandError, match="No staff user"):
        call_command("import_products", str(good), "--user", "nobody@example.com")
    spreadsheet = tmp_path / "products.xlsx"
    spreadsheet.write_bytes(b"not a csv")
    with pytest.raises(CommandError, match=r"\.csv or \.jsonl"):
        call_command("import_products", str(spreadsheet))


# --- admin -------------------------------------------------------------------------


def staff_client(client, django_user_model, *permissions):
    user = django_user_model.objects.create_user("staff@example.com", "x", is_staff=True)
    user.user_permissions.add(
        *Permission.objects.filter(codename__in=["view_importjob", *permissions])
    )
    client.force_login(user)
    return user


def upload(client, text, name="products.csv", **data):
    return client.post(
        reverse("admin:imports_importjob_add"),
        {"file": SimpleUploadedFile(name, text.encode("utf-8")), "dry_run": "", **data},
        follow=True,
    )


def test_uploading_runs_the_import_and_shows_the_errors(client, django_user_model, tea_category):
    staff = staff_client(client, django_user_model, "run_import")

    response = upload(client, "sku,name,price,category\nA-1,Assam,8.00,tea\nA-2,Bad,12,50,tea\n")

    content = response.content.decode()
    job = ImportJob.objects.get()
    assert response.redirect_chain[-1][0] == reverse(
        "admin:imports_importjob_change", args=[job.pk]
    )
    assert "1 created, 0 updated, 1 failed" in content
    assert "expected 4 cells, found 5" in content
    assert (job.created_by, job.original_name, job.format) == (staff, "products.csv", "csv")


def test_error_report_downloads_as_csv(client, django_user_model, tea_category):
    staff_client(client, django_user_model, "run_import")
    upload(client, "sku,price\nA-1,0\n")
    job = ImportJob.objects.get()

    response = client.get(reverse("admin:imports_importjob_errors", args=[job.pk]))

    body = response.content.decode("utf-8")
    assert response["Content-Type"].startswith("text/csv")
    assert body.startswith("\ufeffline,field,message")
    assert "2,price," in body


@pytest.mark.parametrize(
    ("name", "size", "message"),
    [
        ("products.xlsx", 10, ".csv or .jsonl"),
        ("products.csv", 6 * 1024 * 1024, "larger than 5 MB"),
    ],
)
def test_wrong_or_oversized_files_are_refused(client, django_user_model, name, size, message):
    staff_client(client, django_user_model, "run_import")

    response = upload(client, "sku\n" + "x" * size, name=name)

    assert message in response.content.decode()
    assert not ImportJob.objects.exists()


def test_imports_need_the_run_import_permission(client, django_user_model):
    staff_client(client, django_user_model)

    assert client.get(reverse("admin:imports_importjob_add")).status_code == 403


def test_dry_run_sees_earlier_rows_of_the_same_file(tea_category):
    """Found by dry-running docs/imports/products-example.csv: a product created on one line
    and updated on a later line failed only in the dry run, because each row used to be
    rolled back on its own."""
    text = "sku,name,price,category\nNEW-1,Sencha,12.50,tea\nNEW-1,,13.00,\n"

    dry = run_import(job_for(text, dry_run=True))
    real = run_import(job_for(text))

    assert (dry.rows_created, dry.rows_updated, dry.rows_failed) == (1, 1, 0)
    assert (real.rows_created, real.rows_updated, real.rows_failed) == (1, 1, 0)
    assert Product.objects.get(sku="NEW-1").price == D("13.00")  # only the real run saved


def test_the_example_files_in_docs_import_cleanly(make_category):
    make_category("Tea", slug="tea")
    for path, file_format in [
        ("docs/imports/products-example.csv", "csv"),
        ("docs/imports/products-example.jsonl", "jsonl"),
    ]:
        with open(path, encoding="utf-8") as handle:
            job = run_import(job_for(handle.read(), file_format=file_format))
        assert (job.status, job.rows_failed) == (ImportJob.Status.DONE, 0), job.errors
