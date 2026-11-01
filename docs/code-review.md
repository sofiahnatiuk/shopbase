# Code review (2026-11-01)

A review of the whole project after Step 3: settings and deployment files, every app's models,
services, selectors, views, forms and admin, the infrastructure adapters, the templates and the
tests. This page lists what was found, what was fixed (Step 3.15), what was checked and found
sound, and what is recommended but deliberately not changed.

## 1. Issues found and fixed

| # | Severity | Issue | Fix | Guarded by |
|---|---|---|---|---|
| 1 | High (security) | **CSV formula injection.** The report CSVs and the import error report wrote product names, SKUs and error messages as they are. These values can come from an imported file; a cell such as `=HYPERLINK(...)` runs as a formula when staff open the file in Excel or LibreOffice (OWASP "CSV injection"). The CSV code was also duplicated in two apps. | `apps/common/downloads.py`: `csv_download()` writes every cell through `safe_cell()`, which prefixes text starting with `=`, `+`, `-`, `@`, tab or carriage return with an apostrophe (plain text). Numbers and dates are kept. Both downloads use it. | `tests/unit/test_downloads.py` |
| 2 | High (security, development) | **The dev server was published on every network interface** (`"8000:8000"`) while running with `DEBUG=True`, whose error pages show settings and code to anyone on the same network (an office or café Wi-Fi). The database next to it was already bound to `127.0.0.1`. | `docker-compose.yml` publishes `127.0.0.1:8000:8000`. | Compose configuration |
| 3 | High (money) | **A failed refund could not be retried.** When a staff cancellation's refund failed, the admin said "Retry it", but a cancelled order has no cancel button, and a refund that failed after a late payment was only logged. The money stayed with the shop while the customer's email said it "will be refunded". | `orders.selectors.orders_awaiting_refund()` (cancelled orders with a succeeded payment), `orders.services.retry_refund()` (safe to repeat: same idempotency key), a "Retry refund" button on the order page (permission `cancel_paid_order`) and a `retry_refunds` command that exits with an error while a refund keeps failing. | `tests/integration/test_refund_retry.py` |
| 4 | Medium (operations) | **The production stack never expired reservations.** `release_expired_reservations` must run every few minutes (D11), but `compose.prod.yml` had nothing that ran it, so abandoned checkouts held their stock until someone ran the command by hand. | A `scheduler` service in `compose.prod.yml` (the prod image) runs `release_expired_reservations` and `retry_refunds` every 5 minutes; a failing run is logged and the loop goes on. | Run once on the local production stack |
| 5 | Medium (robustness) | **An import that crashed stayed "Running" for ever.** `run_import` only expected `ImportFileError`; anything else (a bug, the database going away) skipped the final save, showed a server error, and left rows before the crash applied without a record. It also read the time directly instead of through the injected clock (D23). | Unexpected errors end the job as FAILED with a message saying how many rows ran and that rows before were applied; the traceback is logged. `run_import` takes `clock=`. | `test_an_unexpected_error_ends_the_job_as_failed_not_running` |

All fixes keep the existing behaviour otherwise; `scripts/check.sh` passes (846 tests, 23 new).

## 2. Checked and found sound

| Area | What was checked |
|---|---|
| Access control | Every customer view requires login (`AddToCartView` redirects anonymous visitors itself); every object a customer reaches is filtered by owner (`get_object_or_404(..., user=request.user)`), so foreign ids give 404. Staff views check permissions; report pages need `reports.view_reports`. |
| Forms and templates | Every POST form has a CSRF token; no `mark_safe` or `|safe`; admin HTML is built with `format_html`. State-changing views accept POST only. The language switcher redirects only to this site. |
| SQL | All raw SQL uses bound parameters (enforced by ruff `S608`); the reporting engine is read-only at the database level. |
| Transactions and locking | Every service that writes either runs in its own transaction with row locks in the documented order, or is documented as running inside its caller's (payment and shipment steps). Gateway calls happen outside transactions. |
| Secrets | Settings from the environment, `SecretStr` for passwords and keys, `.env`, `.env.prod` and certificates kept out of git and images, log redaction, sensitive values hidden from error reports. |
| Production settings | `check --deploy` passes (a test); HTTPS redirect, HSTS, secure and HTTP-only cookies, nginx serves only product images. |
| Data integrity | Database constraints back the business rules (CHECKs, partial unique indexes, the append-only ledger trigger); `check_stock_ledger` and the whole-schema migration round trip pass. |

## 3. Recommended, not changed

These are improvements worth knowing about; each needs a decision or a new dependency, so they
were left out of this review's fixes.

| Recommendation | Why it was not changed now |
|---|---|
| Rate-limit login and registration attempts (e.g. `django-axes` or a cache-based limit at nginx) | A new dependency or proxy configuration; registration already accepts the email-enumeration trade-off knowingly (see `RegisterView`). |
| A Content-Security-Policy header | The templates have no inline scripts, so a strict policy is possible; best set in nginx together with the other production headers. |
| Password reset by email | A missing feature rather than a defect. |
| Product slug collisions under concurrent creation | Slugs are made unique by a lookup before saving; two staff creating the same name at the same moment would get a database error instead of `-2`. Rare and harmless (nothing is saved); a retry on `IntegrityError` would remove it. |
| Leave `tests/` out of the production image | Only size: the tests are not run or served in production. |
| An outbox table for emails (already noted in D33) | Emails are sent synchronously after commit; a failure is logged but not retried. |
