# Technical evaluation checklist

Status of each of the 25 competencies. An item is marked **Done** only when it is implemented
in real application functionality and covered by passing tests. **Partial** means groundwork
exists. Update this file whenever a feature step finishes.

| # | Competency | Planned location | Status | Notes |
|---|---|---|---|---|
| 1 | Docker, pinned deps | Dockerfile, compose, `requirements/` | Done | Dockerfile stages `base`, `dev`, `docs`, `prod` (gunicorn, non-root, collected static); `docker-compose.yml` for development (plus the `docs` profile); `compose.prod.yml` for a production-like stack: nginx 1.30.6 (TLS, HTTP redirect, product images from the media volume read-only) in front of gunicorn and PostgreSQL, own volumes, settings from the git-ignored `.env.prod`, migrations as a one-off command. `.dockerignore` keeps `.env`, `.env.prod` and certificates out of images (checked in the built image). Hashed `--universal` lock files for base, dev and docs. All verified 2026-11-01 by running the stack. |
| 2 | Raw SQL objects | `RunSQL` migrations: CHECKs, partial unique index, GIN index, reporting view | Done | Reversible `RunSQL` migrations: `inventory/0002` (append-only ledger: PL/pgSQL function + trigger, tested against ORM and raw SQL writes) and `reports/0002` (three reporting views: `reporting_sales_orders`, `reporting_sales_lines`, `reporting_stock_levels`; dropped on reverse). Per D19 the CHECKs, partial unique indexes and the GIN index are native Django constraints/indexes, so they are not raw SQL. |
| 3 | Raw SQL ordering/grouping | `reports` `text()` queries; recursive CTE for category tree | Done | `apps/reports/queries.py`: `text()` SQL with `GROUP BY`, `ORDER BY` (revenue, units, sku as tiebreakers), `LIMIT`, a CTE with `generate_series` and `LEFT JOIN` so days without sales appear, `ARRAY_AGG(... ORDER BY paid_at DESC)[1]` for the latest name a product was sold under. Recursive CTEs for the category tree (`apps/catalog/selectors.py`). Stock consistency check with `GROUP BY`/`HAVING`. All parameterised. |
| 4 | Iterators (`iter`, `next`, `enumerate`, `zip`, `reversed`) | import streaming, status timeline, cart-vs-stock | Done | Import streaming (`apps/imports/readers.py`): both readers are generators yielding one `RawRow` per line, so a file is never fully in memory (a test pulls rows one by one with `next()`); `next(reader, None)` takes the CSV header; `enumerate(..., start=2)` gives real line numbers for the error report; `zip(columns, cells, strict=True)` builds each row; `yield from` turns decoding errors into file errors. Elsewhere: `itertools.pairwise` over the order status history (timeline), `next(generator, None)` for the default address, generator expressions feeding `bulk_create` and `sum(..., Decimal(0))`. |
| 5 | Structure changes + migrations | reversible `RunSQL` migrations | Partial | `inventory/0002` adds a trigger and function with raw SQL and drops them on reverse; `migrate inventory zero` and back verified. More structure changes come with orders and reports. Step 3.8 adds a data migration (`shipping/0003`, `RunPython` on the historical models) that brings old data in line with a new rule (shipments of already-cancelled orders become cancelled), plus choice and permission changes; all reversed and re-applied. Step 3.10: `reports/0002` creates and drops three views; a table without data or table (`managed = False`) exists only to carry the `reports.view_reports` permission. |
| 6 | Sensitive data | Argon2, Fernet-encrypted fields, log redaction, secure cookies | Done | Argon2 hashing, secret masking in settings, secure cookie/HSTS settings in `prod`. Logs carry ids, never emails, phone numbers or streets (tested). Phone numbers and address street lines are encrypted at rest by `EncryptedTextField` (Fernet, key rotation via `MultiFernet`); tests read the raw columns to prove they hold tokens, check rotation and that errors never echo stored values or keys. Customers can only reach their own addresses (other ids give 404, tested). Uploaded images are re-encoded, which strips EXIF metadata such as GPS location (tested), and stored under random names, never the uploaded name. Log redaction (`apps/common/log.py` `RedactingFilter` on the log handler): passwords, secrets, cookies, session and CSRF values, phone and street fields are masked in messages and tracebacks, emails shortened to `j***@example.com` (also inside PostgreSQL error details); a failed redaction withholds the message instead of printing it. `sensitive_post_parameters` on the register, profile and address views and `sensitive_variables` on the services keep these values out of error reports (tested, incl. checks that fail without the decorators). Payments store no card data and the pay form has no card fields (tested); only test gateways exist. Step 3.11c: customer emails never contain street lines (only recipient name and city; tested); SMTP password from the environment as `SecretStr`. Step 3.11e: TLS ends at nginx (TLS 1.2/1.3), plain HTTP redirects; over HTTPS every cookie is `Secure` (session also `HttpOnly`) and HSTS is sent (checked on the running stack). Only `/media/products/<32 hex>.webp` is public: uploaded import files and any other media path give 404, path tricks included (checked). |
| 7 | CSS styling | `static/css/` | Done | `static/css/main.css`: plain CSS, no framework or build step. Design tokens (colours, spacing, type) as custom properties; mobile-first layout with flex and grid; styled header, forms (Django `as_div` output, errors, help text, checkboxes via `:has()`), buttons, messages, product cards and gallery, account and address cards, pagination. Colour pairs checked against WCAG AA (lowest 5.74:1). Tests: stylesheet found by the finders and linked on every page; visual check at 375 px and 1280 px (log below). |
| 8 | Overflow handling | admin order tables, long names, sticky headers | Done | Storefront: long words break, card names cut to two lines with the full name as link text, header email ellipsis, prices `nowrap`, breadcrumbs wrap, images cropped into a 4:3 box, cart/checkout/order tables in `.table-scroll` with a sticky first column (checked at 375 px). Admin (`static/css/admin.css`, loaded by `OrderAdmin.Media`): the order list scrolls inside its own box with a sticky header row (`position: sticky` needs a scrolling ancestor, so `.results` gets a `max-height`); checked in the browser with 27 orders: after scrolling 400 px the header is still at the top. Order numbers and totals `nowrap`. |
| 9 | Box model | layout system documented in `docs/` | Done | `docs/layout.md`: box model diagram, `box-sizing: border-box` and why, the spacing scale, the rule that components have no outer margin and parents space children with `gap` (no margin collapsing), layout primitives (`.container`, `.stack`, `.cluster`, `auto-fill` grid, `minmax(0, 1fr)`), overflow rules and accessibility basics. |
| 10 | Validation | forms + Pydantic + domain rules + tests | Partial | Environment validated with Pydantic, including Fernet key format. Registration, profile, addresses and cart quantities are checked at form level (HTTP input), in Pydantic commands (`RegistrationCommand`, `ProfileUpdateCommand`, `AddressCommand`, `CartLineCommand`) and in the database (unique email, CHECK on profile language, one default address per user, positive prices, one main image per product, cart quantity 1-99, one cart line per product). Domain rules in services: stock and active product when adding to the cart, reducing always allowed. Image uploads are checked by content. Checkout and import validation pending. Coupons: database rules for value > 0, percent <= 100, end after start, minimum >= 0, and a case-insensitive unique code; usability checks (inactive, not started, expired, below minimum) return a reason instead of failing. Checkout: `CheckoutForm` (own addresses only, coupon, hidden checkout key) builds `CheckoutCommand`; `place_order` refuses an empty cart, a cart with problems, someone else's address, an unusable coupon (instead of silently charging more) and a reused checkout key from another customer. Orders: CHECK `total = subtotal - discount_total`, non-negative amounts, and per line `line_total = unit_price * quantity`. Payment: `PayForm` (configured gateways only, known test scenarios) builds `PayCommand`; database rules: amount > 0, at most one PENDING and one SUCCEEDED payment per order (partial unique indexes). Fulfilment: CHECK that a shipped or delivered parcel has a tracking number; a separate shipment transition table (`InvalidShipmentTransition`); ship form requires a tracking number, staff cancel requires a reason. Imports: every row validated by `ProductRow` and applied by services in its own savepoint; refusals (unknown category, new product without price, stock below reserved) recorded with line and field; a dry run reports exactly what a real run would. |
| 11 | Middleware | `RequestIdMiddleware`, `TimezoneMiddleware` | Done | `TimezoneMiddleware` (`apps/common/middleware.py`) activates the customer's timezone from the session: no query per request (`django_assert_num_queries(0)`), unknown names fall back to UTC. `RequestIdMiddleware` (first in the list): reuses a safe incoming `X-Request-ID` (1-64 of `[A-Za-z0-9._-]`, so it cannot inject text into logs) or makes a UUID, returns it in the response header and puts it on every log line through a `ContextVar` and `RequestIdFilter` (`-` outside requests); the context is reset even when the view raises (tested). Step 3.11e: behind nginx, `RequestIdMiddleware` reuses nginx's `$request_id` (which replaces any client-sent ID), so one request has the same ID in nginx's access log and Django's log lines (checked). |
| 12 | Django forms | registration, address, checkout, product forms | Partial | Registration form with custom `clean()`, email login form, profile form, address form (default checkbox locked once default), product filter form (GET, collapsible extra filters), add-to-cart and cart quantity forms (rendered by a `cart` inclusion tag on the product page), admin user forms with profile and address inlines, stock admin form whose "change" field goes through the services. Checkout and product import forms pending. Checkout form with a custom `ModelChoiceField.label_from_instance` (readable address labels; `Address.__str__` stays free of street details for logs) and a radio list styled from Django's fieldset markup. Admin action forms `ShipForm` and `CancelOrderForm` rendered on custom admin pages. Admin `ImportUploadForm` (extension and size checks, dry-run option). |
| 13 | Custom exceptions | `apps/common/exceptions.py` | Partial | `ShopBaseError` base; accounts `EmailAlreadyRegisteredError`; storage `InvalidImageError`; inventory `InsufficientStockError` (every short product and what is left), `ReservationNotFoundError`, `ReservationNotActiveError`, `StockAdjustmentError`; cart `ProductUnavailableError`, `CartItemNotFoundError`, `NotEnoughStockError` (with units left), `CartLimitError`. Raised by services and tested; views turn them into form errors or messages. Payment and order status errors pending. Orders: `InvalidStatusTransition`, `CheckoutError` with `EmptyCartError`, `CartNotReadyError`, `AddressNotFoundError`, `CouponNotUsableError` (carries the rejection reason), and `OrderNotCancellableError`; views map them to form errors or messages. Payments: `GatewayError` (no usable answer), `UnknownGatewayError` (factory), `OrderNotPayableError`. Shipping: `InvalidShipmentTransition`; orders: `OrderNotFulfillableError`; staff see them as admin messages, never as server errors (tested). Imports: `ImportFileError` (the whole file), catalog `ProductDataError` (field + message for the report). |
| 14 | File management | `infrastructure/storage` | Done | `infrastructure/storage/images.py`: product image uploads are size-limited, opened by content, pixel-checked, rotated, scaled, re-encoded as WebP and stored under random names; old files are deleted only after commit. Import files (`ImportJob.file`) are stored through the same storage API under `imports/<uuid>.<ext>` (original name kept for display only), size-checked (5 MB in the admin), read as streams, and kept as a record of what was imported. Tests use `InMemoryStorage`. Step 3.11e: in production nginx serves product images straight from the media volume (read-only mount) with a one-year immutable cache, since names are random and files never change. |
| 15 | Date/time, timezones | `Clock`, reservation expiry, report ranges, user tz | Done | `USE_TZ=True`, UTC storage; per-customer timezone via `TimezoneMiddleware`; `Clock` injected for reservation expiry, coupon validity and order/payment times (FakeClock in tests). Reports: a day is a day in the viewer's timezone (`ReportRange.utc_bounds()` builds exact UTC instants with `zoneinfo`; the SQL groups by `paid_at AT TIME ZONE :tz`). Tested: two orders paid on the same UTC day land on different Kyiv days; summer/winter offsets. |
| 16 | Math / Decimal | `apps/common/money.py` | Partial | `apps/common/money.py`: `to_money()` rounds to cents with `ROUND_HALF_UP` and refuses floats; `format_money()` and the `money` template filter. Prices are `numeric(12,2)` with a CHECK `price > 0`. Cart: line totals and the subtotal are Decimal (`sum(..., Decimal(0))`, then `to_money`), tested with values floats get wrong (3 x 0.10 = 0.30). Order pricing and discounts pending. Discounts (`apps/orders/pricing.py`): percentages are rounded once on the order total with `ROUND_HALF_UP` (15% of 0.10 = 0.02; 12.5% of 19.99 = 2.50), fixed amounts are capped at the subtotal so totals never go negative. Order totals are copied from the Decimal quote and checked by the database (`total = subtotal - discount_total`, `line_total = unit_price * quantity`). Imported prices: JSON numbers parsed as `Decimal`, floats and comma decimals refused with a clear message. |
| 17 | SQL aggregation | `reports` | Done | `apps/reports/queries.py`: `COUNT`, `SUM`, `COUNT(DISTINCT ...)` grouped by local day and by product, through the reporting views; totals and average order in Decimal (`summarize`). Also `SUM`/`GROUP BY`/`HAVING` in the stock ledger check. Tested against committed data (`transaction=True`) including cancelled, unpaid and discounted orders. |
| 18 | N+1 prevention | selectors + `assertNumQueries` tests | Partial | Account page: addresses in one query. Product search: one query with `select_related("category", "stock")` plus one images prefetch; list page within 4 queries (visitors pay nothing for the cart). Cart summary: two queries however many lines (lines with product, category and stock; images). Cart page within 5 queries; the header count is one lazy aggregate. `available_quantities()` is one query. `TimezoneMiddleware` makes no queries. Order selectors pending. Order detail: order + shipment in one query, items and history prefetched (page within 6 queries, tested); order list uses `.only()` for the columns shown. |
| 19 | Strategy + Factory | discount rules, payment gateways, `get_gateway()` | Done | Discounts (`apps/orders/pricing.py`): `DiscountStrategy` with `NoDiscount`, `PercentageDiscount`, `FixedAmountDiscount`, chosen by the factory `discount_strategy_for(coupon)`. Payments (`infrastructure/payments/`): the `PaymentGateway` protocol with `TestCardGateway` (outcome from the test scenario) and `TestWalletGateway` (also declines above its balance), built by `get_gateway(code)` from `settings.PAYMENT_GATEWAYS` (code -> class path + options, `import_string`), so gateways are added in settings. Tests cover every strategy, the factory (configured options, unknown code, broken class path) and that every coupon kind has a strategy. |
| 20 | API/tech docs | Zensical (MkDocs-compatible) + mkdocstrings | Done | Documentation site built with Zensical (the successor of Material for MkDocs, which is in maintenance mode) from `mkdocs.yml`: home (README from "Status" on), architecture (included from `shopbase-context/docs/`, one copy), layout, this checklist, and an API reference of 11 pages generated by mkdocstrings from the docstrings of every app's services, selectors, schemas and exceptions, `common` and `infrastructure` (read statically: no database or Django needed). Its own `docs` Docker stage and hashed `requirements/docs.txt`; Compose service behind the `docs` profile at http://localhost:8001. `zensical build --strict` passes with no griffe warnings; `tests/unit/test_docs_reference.py` fails when a referenced module disappears or a new services/selectors/schemas module is not documented. The optional Django Ninja API is not built (D31). |
| 21 | SQLAlchemy engine | `infrastructure/database/engine.py` | Done | `infrastructure/database/engine.py`: `get_engine()` builds one SQLAlchemy Core `create_engine()` per database from Django's own settings (psycopg driver, small pool, `pool_pre_ping`). Every connection is switched to `READ ONLY` transactions on connect, so PostgreSQL refuses writes through it (tested). Tests close the pool before the test database is dropped. |
| 22 | Modular structure | `apps/` namespace, dependency graph, service interfaces | Partial | `apps/` namespace with `common`, `accounts`, `catalog`, `inventory`, `cart`. Dependencies follow `common <- accounts, catalog <- inventory <- cart`; inventory never imports orders (D8). Catalog templates reach inventory and cart only through their template tags (`stock_badge`, `add_to_cart`); one documented exception: catalog queries join inventory's `stock` relation by name. Reads in `selectors.py`, writes in `services.py`. `orders` orchestrates checkout through other apps' services (`cart.lock_cart`, `inventory.reserve/release`, `shipping.create_shipment`); `shipping` is a leaf app that references the order by label only and takes plain `DeliveryAddress` values, so it imports neither orders nor accounts. `payments` is a leaf app (order by label, never changes order status; returns `PaymentResult`); gateways live in `infrastructure/payments`; `orders.pay_order` orchestrates payments, inventory and cart. `shipping` services take an order id and plain values and never import orders; `orders` coordinates both status machines in one transaction (`ship_order`, `deliver_order`, `staff_cancel_order`); inventory gained `return_sold_units()` with a free-text reference. `imports` writes only through `catalog.services.upsert_product` (new in 3.9) and `inventory.services.set_on_hand`, as the dependency rules say. |
| 23 | Test isolation | fakes: gateway, clock, storage; dependency injection | Done | Fakes in `tests/fakes/`: `FakeClock` (injected via `clock=`, D23), `FakeGateway` (injected via `gateway=`; records calls and can run code "while the gateway is busy", used to run the expiry job or a cancel mid-payment without threads), in-memory image uploads; Django's `InMemoryStorage` in test settings; per-run encryption keys. Real-concurrency tests (`transaction=True`) for stock, cart, checkout and double-clicked payments, each checked to fail when the protection is removed. |
| 24 | Structured data | Pydantic import schemas, JSON/CSV, report DTOs | Done | Imports: `ProductRow`, `ProductUpsertCommand`, CSV and JSON Lines readers, JSON/CSV error reports. Reports: Pydantic DTOs `ReportRange` (validated period and timezone), `DailySales`, `SalesSummary`, `ProductSales`, `StockLevel`, built from SQL rows with `model_validate`, rendered as pages and as CSV downloads (UTF-8 with BOM). |
| 25 | i18n | gettext, LocaleMiddleware, `locale/uk` | Done | `LocaleMiddleware` picks the language from Django's language cookie, then `Accept-Language`, then English. The cookie is set from the profile at login and on profile save, and by the footer switcher (POST, known codes only, safe `next`; saves the profile for customers); registration stores the language the visitor browsed in. `locale/uk/LC_MESSAGES/django.po` (447 messages, Django's Ukrainian `Plural-Forms`: 1 товар / 3 товари / 5 товарів / 21 товар) and the compiled `.mo` are committed; tests fail on untranslated, fuzzy or invalid entries and on a stale `.mo`. Error messages shown via `str(error)` are lazy translations; stored status reasons stay English (`gettext_noop`) and are translated on the order page; dates and money follow the language (`1 612,65 USD`). Admin pseudo-plurals ("order(s)") replaced by `ngettext_lazy`. Step 3.11c: customer emails (subject, text and HTML) are rendered in the customer's profile language and timezone, whoever triggers them (tested with a staff action while English is active). |

## Verification log

Step 2 (foundation) was written in an environment that could not install dependencies, then
verified by the developer on their own machine on 2026-10-31 (reported as working).

| Check | Result |
|---|---|
| Lock files compiled (`base.txt`, `dev.txt`) | Pass |
| `docker compose up --build` starts; `GET /health/` returns 200 | Pass |
| `pytest` passes | Pass |
| `ruff check . && ruff format --check .` clean | Pass |
| `docker build --target prod .` succeeds | Pass (confirmed 2026-10-31 during Step 3.2a, by Claude) |

Step 3.1 (accounts: registration, login, logout) was written without Django available. Only the
Pydantic command tests were run (16 passed).

| Check | Result |
|---|---|
| `python manage.py makemigrations --check --dry-run` reports no changes (hand-written migration `0002` matches the model) | Pass ("No changes detected") |
| `python manage.py migrate` applies `0002_user_email_ci_unique` | Pass. Fresh database, all migrations applied; `0002` also reversed (`migrate accounts 0001`) and re-applied cleanly. SQL: `CREATE UNIQUE INDEX accounts_user_email_ci_unique ON accounts_user ((LOWER(email)))` |
| `pytest` passes (new files: `test_registration_command`, `test_registration_form`, `test_accounts_services`, `test_accounts_email_normalization`, `test_accounts_views`) | Pass after fix: 120 passed. First run: 27 failed in `test_accounts_views` (`'accounts' is not a registered namespace`) |
| `ruff check .` clean | Pass |
| `ruff format --check .` clean | Pass after fix (48 files formatted). First run: 4 files failed, all in the unused `shopbase/` package (see below) |
| Manual: register, log out, log in with a different email case, open `/accounts/` | Not run. The same flows are covered by `test_accounts_views` |

Run on 2026-10-31 by Claude inside the dev image (`docker compose run --rm web ...`, Python 3.12,
ruff 0.17.3) against the Compose `db` service (PostgreSQL 16). The local `venv/` is Python 3.9 with
Django 4.2, so it cannot run this project. A host PostgreSQL service already uses port 5432, so the
`db` container was started without its host port mapping for this run.

Fix applied: the accounts URLs were never included and the login redirects were not configured.
Added `path("accounts/", include("apps.accounts.urls"))` to `config/urls.py` and `LOGIN_URL`,
`LOGIN_REDIRECT_URL`, `LOGOUT_REDIRECT_URL` (URL names) to `config/settings/base.py`.

Second fix: deleted `shopbase/`, a leftover `django-admin startproject` package (Django 4.2) that
nothing used (`manage.py` and pytest use `config.settings`). It failed `ruff format` and contained
a hardcoded `SECRET_KEY`. After the deletion, `ruff check`, `ruff format --check`,
`makemigrations --check` and `pytest` (120 passed) were all re-run and pass.

Known test warning: WhiteNoise reports `No directory at: /app/staticfiles/`. It is harmless in
tests because `collectstatic` is not run there.

Step 3.2a (customer profile, field encryption, `TimezoneMiddleware`), run on 2026-10-31 by Claude
in the dev image against the Compose `db` service, as for Step 3.1.

| Check | Result |
|---|---|
| `python manage.py makemigrations --check --dry-run` | Pass ("No changes detected") |
| `python manage.py migrate` applies `0003_customer_profile` | Pass. Also reversed (`migrate accounts 0002`) and re-applied cleanly |
| `python manage.py check` | Pass (no issues) |
| `pytest` | Pass: 182 passed (62 new: `test_encrypted_field`, `test_accounts_profile`, `test_profile_validation`, `test_timezone_middleware`, new cases in `test_env_settings`) |
| `ruff check .` | Pass (after `ruff format` wrapped three lines over 100 characters) |
| `ruff format --check .` | Pass (57 files) |
| `docker build --target prod .` (Dockerfile changed: build-time encryption key) | Pass; `collectstatic` ran |
| Manual: edit profile in the browser, check the time on the account page | Not run. Covered by `test_accounts_profile` |

Notes:
- Lock files were recompiled with `--universal` (section 9 of `CLAUDE.md`); before this they were
  not. Only `cryptography` (with `cffi`, `pycparser`) is new. With `--universal`, `tzdata` installs
  on Windows only; the Linux image uses the system timezone database, which the tests above exercise.
- A local `FIELD_ENCRYPTION_KEYS` value was generated into the developer's `.env` (not committed).

Step 3.2b (address book), run on 2026-10-31 by Claude in the dev image against the Compose `db`
service, as above.

| Check | Result |
|---|---|
| `python manage.py makemigrations --check --dry-run` | Pass ("No changes detected") |
| `python manage.py migrate` applies `0004_address` | Pass. Also reversed (`migrate accounts 0003`) and re-applied cleanly. SQL includes `CREATE UNIQUE INDEX accounts_address_one_default_per_user ON accounts_address (user_id) WHERE is_default` |
| `python manage.py check` | Pass (no issues) |
| `pytest` | Pass: 226 passed (44 new: `test_accounts_addresses`, `test_address_validation`) |
| `ruff check .` / `ruff format --check .` | Pass (59 files) |
| Manual: add, edit, delete addresses and change the default in the browser | Not run. Covered by `test_accounts_addresses` |

Fixed while testing: `AddressForm` did not prefill the edit page, because `FormView` always passes
an `initial` dict and the form used `setdefault`. It now merges the two.

Not covered by an automated test: two simultaneous "make default" requests. The services lock the
customer's user row (`select_for_update`) to serialise them, and the partial unique index is the
backstop. A threaded test can be added together with the inventory locking tests (D7).

Step 3.3a (catalog: categories, products, search, storefront), run on 2026-10-31 by Claude in the
dev image against the Compose `db` service, as above.

| Check | Result |
|---|---|
| `python manage.py makemigrations --check --dry-run` | Pass ("No changes detected") |
| `python manage.py migrate` applies `catalog.0001_initial` | Pass. Also reversed (`migrate catalog zero`) and re-applied. PostgreSQL accepted the generated `search_vector` column (`tsvector GENERATED ALWAYS AS (...) STORED`) and its GIN index, so the raw-SQL fallback was not needed |
| `python manage.py check` | Pass (no issues) |
| `pytest` | Pass: 301 passed (75 new: `test_catalog_models`, `test_catalog_selectors`, `test_catalog_views`, `test_money`, `test_product_query`) |
| `ruff check .` / `ruff format --check .` | Pass (78 files), after moving `save()` above `clean()` in the catalog models (rule DJ012) |
| Manual: browse, search and filter products in the browser | Not run. Covered by `test_catalog_views` |

Found while testing: PostgreSQL's text parser splits a SKU such as `TEA-1` into `tea` and `-1`.
Search input is split the same way, so SKU searches still find the product (tested); a SKU
search can also match products that merely contain both parts.

Step 3.3b (storage and product images), run on 2026-10-31 by Claude in the dev image against the
Compose `db` service, as above.

| Check | Result |
|---|---|
| `python manage.py makemigrations --check --dry-run` | Pass ("No changes detected") |
| `python manage.py migrate` applies `catalog.0002_product_image` | Pass. Also reversed (`migrate catalog 0001`) and re-applied. SQL includes `CREATE UNIQUE INDEX catalog_productimage_one_primary ON catalog_productimage (product_id) WHERE is_primary` |
| `python manage.py check` | Pass (no issues) |
| `pytest` | Pass: 335 passed (34 new: `test_prepare_image`, `test_catalog_images`, admin inline tests in `test_accounts_addresses`) |
| `ruff check .` / `ruff format --check .` | Pass (86 files) |
| `docker build --target prod .` (Pillow added) | Pass; `collectstatic` ran |
| Manual: upload images in the admin, view them on the product pages | Not run. Covered by `test_catalog_images` |

Lock files: only `pillow==13.0.0` was added.

**Bug found in Step 3.2b and fixed here:** ticking two default addresses in the admin's address
inline gave a 500 error (`IntegrityError`). Django does not check conditional unique constraints
across the forms of an inline formset, so the earlier admin comment (and the 3.2b test, which
called `validate_constraints()` directly) were wrong. Fixed by `apps/common/admin.py`
`SingleFlagInlineFormSet`, used for both the address and the product-image inlines: it reports a
second flag as a form error and clears the old flag before saving. The new tests were checked to
fail with the fix disabled (4 of 5 fail; the fifth covers a case that already worked).

Open item: in production nothing serves `/media/` yet. Django serves media only with `DEBUG=True`;
production needs a web server (or object storage) in front of the media volume. To be settled
with the deployment/polish step.

Step 3.3c (storefront styling), run on 2026-10-31 by Claude in the dev image against the Compose
`db` service, as above.

| Check | Result |
|---|---|
| `python manage.py makemigrations --check --dry-run` / `migrate` / `check` | Pass (no model changes) |
| `pytest` | Pass: 341 passed (6 new: `test_storefront_layout`); 347 after the filters follow-up |
| `ruff check .` / `ruff format --check .` | Pass (88 files) |
| `docker build --target prod .` | Pass; `collectstatic` writes the hashed, compressed `main.<hash>.css` |
| Visual check in the in-app browser, dev server with demo data | Pass after one fix, details below |

Visual check: dev server (`DEBUG=True`) with demo data in the dev database only (6 products
including a 170-character name, a Cyrillic name, a 50-character SKU, a 4-level category tree, a
product without an image; a user with a 62-character email and two addresses). Measured in the
browser with JavaScript as well as screenshots:

- 375 px (phone): no horizontal scrolling on the product list, product page or account page;
  every card image box 4:3; long name clamped to two lines; breadcrumbs, SKU and URL wrap; header
  email truncated with an ellipsis.
- 1280 px: 256 px filter sidebar plus three product columns; product page in two columns with the
  main image full width above the thumbnails; header on one line.

Found and fixed during the check:
- Card image boxes grew to fit square and portrait photos. An `aspect-ratio` box's automatic
  minimum height is its content's height unless overflow is clipped; added `overflow: hidden`.
- Dev image: the `media_data` volume was owned by root while the container runs as `app`, so
  uploading a product image in development failed with "Permission denied". The dev stage now
  creates `/app/media` owned by `app` (as the prod stage already did). An existing empty dev volume
  must be recreated once (`docker volume rm shopbase_media_data`); this was done here.

Follow-up, same day: on phones the filter panel filled the first screen, so products started
below the fold. Category, price and sort now sit in a native `<details>` "More filters" panel; the
search box stays visible. The panel starts open when one of its filters is set or has an error,
and `static/js/filters.js` opens it on screens at least 60rem wide (without JavaScript it simply
stays collapsible). Checked in the browser: at 375 px the panel is closed and the first product
card starts at 477 px of an 812 px screen; at 1280 px the panel is open, the script loads and the
console shows no errors. `pytest`: 347 passed (6 new); `ruff` clean.

Step 3.4 (inventory), run on 2026-10-31 by Claude in the dev image against the Compose `db`
service, as above.

| Check | Result |
|---|---|
| `python manage.py makemigrations --check --dry-run` | Pass ("No changes detected") |
| `python manage.py migrate` applies `inventory.0001_initial` and `0002_stockmovement_append_only` | Pass. Also reversed to zero (trigger and function dropped) and re-applied |
| `python manage.py check` | Pass (no issues) |
| `python manage.py check_stock_ledger` on the dev database | Pass ("Stock matches the ledger and the reservations.") |
| `pytest` | Pass: 398 passed (51 new: `test_inventory_models`, `test_inventory_services`, `test_inventory_concurrency`, `test_inventory_admin`, `test_inventory_storefront`) |
| `ruff check .` / `ruff format --check .` | Pass (107 files) |
| `docker build --target prod .` | Pass |
| Manual browser check | Not run; stock badges and admin flows are covered by tests |

Concurrency (decision D7): `test_inventory_concurrency` runs real parallel transactions (8
threads for 5 units; two customers for the last unit; opposite product orders). Checked against
a copy of the services with `select_for_update()` removed: all three tests fail. Without the row
lock both customers "got" the last unit and the CHECK constraints did not stop it, because each
transaction read `reserved = 0` and wrote `reserved = 1` (a lost update that stays within the
constraints). The lock is what prevents overselling; the constraints only catch impossible values.

Every test in `test_inventory_services` ends by asserting `stock_mismatches() == []`, so each
scenario also proves the ledger and reservations still explain the stock.

Step 3.5 (cart), run on 2026-10-31 by Claude in the dev image against the Compose `db` service,
as above.

| Check | Result |
|---|---|
| `python manage.py makemigrations --check --dry-run` / `check` | Pass |
| `python manage.py migrate` applies `cart.0001_initial` | Pass. Also reversed (`migrate cart zero`) and re-applied |
| `pytest` | Pass: 439 passed (41 new: `test_cart_services`, `test_cart_views`, `test_cart_concurrency`, a template-comment guard in `test_storefront_layout`) |
| `ruff check .` / `ruff format --check .` | Pass (124 files) |
| `check_stock_ledger` (dev database, after demo restock and adjustment) | Pass |
| `docker build --target prod .` | Pass |
| Browser check of the cart at 375 px and 1280 px (demo data in the dev database) | Pass after three fixes, below |

Cart lock: `test_cart_concurrency` adds the same product from 4 threads at once and expects one
line with quantity 4. With `select_for_update()` removed from `_lock_cart` it fails (quantity 2:
lost updates), so the test proves the lock.

Found in the browser and fixed:
- The "Subtotal" label spanned three columns. A sticky cell wider than the rest of its row
  cannot stay in place, so it scrolled away ("tal"). The footer now has one cell per column.
- A two-line `{# ... #}` comment rendered as visible text: Django's short comments must be on
  one line. Replaced by `{% comment %}`; a new test scans all templates for unclosed `{#`.
- The quantity input and its "Update" button wrapped onto two lines inside table cells; they now
  stay side by side (the table scrolls instead).

Measured after the fixes: at 375 px no page-level horizontal scrolling, the table scrolls inside
its container, the product column and "Subtotal" stay put; at 1280 px the table fits without
scrolling and each quantity form is one line. Subtotal shown 3,861.90 USD, matching
2 x 12.50 + 3 x 1234.00 + 1 x 99.90 + 4 x 8.75.

Step 3.6a (pricing and coupons), run on 2026-10-31 by Claude in the dev image against the Compose
`db` service, as above.

| Check | Result |
|---|---|
| `python manage.py makemigrations --check --dry-run` / `check` | Pass |
| `python manage.py migrate` applies `orders.0001_initial` | Pass. Also reversed (`migrate orders zero`) and re-applied. SQL includes the four CHECK constraints and `CREATE UNIQUE INDEX orders_coupon_code_ci_unique ON orders_coupon ((LOWER(code)))` |
| `pytest` | Pass: 471 passed (32 new: `test_discount_strategies`, `test_coupons`) |
| `ruff check .` / `ruff format --check .` | Pass (131 files) |
| `docker build --target prod .` | Pass |

`quote()` is not used by a page yet: it is the pricing step of placing an order (Step 3.6b).

Step 3.6b (orders and placing an order), run on 2026-10-31 by Claude in the dev image against the
Compose `db` service, as above.

| Check | Result |
|---|---|
| `python manage.py makemigrations --check --dry-run` / `check` | Pass |
| `python manage.py migrate` applies `orders.0002` and `shipping.0001` | Pass. Both reversed (`migrate shipping zero`, `migrate orders 0001`) and re-applied. SQL includes `CHECK (total = subtotal - discount_total)` and `CHECK (line_total = unit_price * quantity)` |
| `pytest` | Pass: 513 passed (42 new: `test_orders_services`, `test_orders_views`, `test_orders_concurrency`) |
| `ruff check .` / `ruff format --check .` | Pass (150 files) |
| `check_stock_ledger` on the dev database after placing and cancelling an order in the browser | Pass |
| `release_expired_reservations` | Runs (0 expired on the dev database); expiry behaviour tested with `FakeClock` |
| `docker build --target prod .` | Pass |
| Browser check: checkout, place order, order page, cancel, at 375 px and 1280 px | Pass after the fixes below |

Concurrency: `test_orders_concurrency` has two customers check out the last unit at the same
moment (real transactions): exactly one order is placed, the other gets "sold out", stock and
ledger stay consistent. Stock taken before checkout starts is caught earlier, by the cart check
(`CartNotReadyError`); `InsufficientStockError` only happens in that last-instant race.

Found in the browser and fixed:
- Address choices read "Address 1 of user 1" (`Address.__str__`, deliberately without street
  details for logs). The checkout form now labels choices from the address fields; regression test.
- The checkout summary pushed the page wider than a phone: a grid's default `auto` column grows to
  the table's minimum width. The grid now uses `minmax(0, 1fr)` (as `docs/layout.md` advises).
- The address radio group showed the browser's fieldset border; fieldset/legend/radio styles added.
- Messages touched the screen edge on phones: a 3.3c bug (the `padding` shorthand on `.messages`
  removed `.container`'s side padding). Now only `padding-top` is set.
- SKUs broke at their hyphen in table cells; `nowrap` utility.
- The timeline said "0 minutes later" for steps within a minute; now "less than a minute later".

Step 3.7 (payments), run on 2026-10-31 by Claude in the dev image against the Compose `db`
service, as above. (Docker Desktop had stopped and was restarted first.)

| Check | Result |
|---|---|
| `python manage.py makemigrations --check --dry-run` / `check` | Pass |
| `python manage.py migrate` applies `payments.0001_initial` | Pass. Also reversed (`migrate payments zero`) and re-applied. SQL includes `CHECK (amount > 0)` and the partial unique indexes `payments_one_pending_per_order` / `payments_one_success_per_order` |
| `pytest` | Pass: 551 passed (38 new: `test_payment_gateways`, `test_payments`, `test_payments_concurrency`, `test_payments_views`) |
| `ruff check .` / `ruff format --check .` | Pass (163 files) |
| `check_stock_ledger` on the dev database after a real paid order | Pass; one SALE movement per product with on hand and reserved both lowered |
| `docker build --target prod .` | Pass |
| Browser check at 375 px and 1280 px: place order, pay declined (card), declined (wallet, over its 500.00 balance), approved (card) | Pass after one fix, below |

Proofs that the protections matter: with `start_payment` changed to always create a new attempt,
`test_double_click_charges_once_with_one_key` and the resume test fail on the
`payments_one_pending_per_order` index, so both the resume logic and the database backstop are
exercised. Mid-payment events (expiry job, cancel in another tab) are tested with `FakeGateway`
hooks: the money is refunded and the order cancelled; a failed refund keeps the payment SUCCEEDED,
logs an error for staff and reports `refund_failed`.

Found in the browser and fixed: `.form input:not([type="checkbox"])` gave radio buttons
`width: 100%`, squeezing their labels into one-letter columns (it also affected the checkout
address radios, which 3.6b had only measured, not looked at). Radios are now excluded.

Step 3.8 (shipping + admin), run on 2026-10-31 by Claude in the dev image against the Compose
`db` service, as above.

| Check | Result |
|---|---|
| `python manage.py makemigrations --check --dry-run` / `check` | Pass |
| `python manage.py migrate` applies `inventory.0003`, `orders.0003`, `shipping.0002`, `shipping.0003` | Pass. All four reversed and re-applied. On the dev database the data migration set the shipment of the earlier cancelled order to cancelled and left the paid one pending |
| `pytest` | Pass: 578 passed (27 new: `test_fulfilment`, `test_fulfilment_admin`) |
| `ruff check .` / `ruff format --check .` | Pass (166 files) |
| `check_stock_ledger` on the dev database (incl. 25 paid demo orders) | Pass |
| `docker build --target prod .` | Pass |
| Browser check: admin order list (27 orders), order page buttons, mark packed, ship form, customer order page at 375 px | Pass after two fixes, below |

Staff cancel of a paid order is tested end to end: order and shipment cancelled, RETURN movements put
the units back on hand (`check_stock_ledger` stays clean), the payment is refunded; a failed refund
still restocks (the goods never left) and is reported. Permissions are tested with real
`Permission` rows: view-only staff see no buttons and get 403; `fulfil_order` can pack but not
cancel; customers are sent to the admin login.

Found in the browser and fixed:
- Both list filters read "By status" (Django titles a filter after the field). The shipment filter
  is now "By shipment status"; regression test.
- The payment list on the customer order page showed list bullets next to the badges (from 3.7).

Step 3.9 (product imports), run on 2026-10-31 by Claude in the dev image against the Compose `db`
service, as above.

| Check | Result |
|---|---|
| `python manage.py makemigrations --check --dry-run` / `check` | Pass |
| `python manage.py migrate` applies `imports.0001_initial` | Pass. Also reversed (`migrate imports zero`) and re-applied |
| `pytest` | Pass: 632 passed (54 new: `test_import_readers`, `test_imports`) |
| `ruff check .` / `ruff format --check .` | Pass (181 files) |
| `check_stock_ledger` on the dev database after a real import | Pass; stock set by the import appears as ADJUSTMENT movements noted "import #1" |
| `docker build --target prod .` | Pass |
| Browser check: upload a 7-row CSV with 3 deliberate mistakes in the admin, read the job page, download the error CSV, find the imported product in the shop | Pass after two fixes, below |

Query cost: a row costs the same fixed number of queries whether the file has 10, 20 or 30 rows
(tested). A first version of that test used repeated product names, and each slug collision
("p1", "p1-2", ...) costs one extra lookup; that is expected behaviour for duplicate names, so the
test now uses unique names.

Found and fixed:
- Dry-running `docs/imports/products-example.csv` reported a failure that a real run would not
  have: each row was rolled back on its own, so a product created on one line was missing when a
  later line updated it. A dry run is now one transaction rolled back at the end (with a savepoint
  per row); regression test, plus a test that both example files import cleanly.
- The job page showed two fields labelled "Created" (rows created and the upload time). Labels are
  now "products created", "uploaded" and so on.
- (While writing tests) an empty SKU was reported as "Input should be a valid string"; the
  empty-cell rule no longer applies to `sku`, so the message is "at least 1 character".

Step 3.10 (reports), run on 2026-10-31 by Claude in the dev image against the Compose `db`
service, as above.

| Check | Result |
|---|---|
| Lock files | Recompiled with `--universal`; only `sqlalchemy==2.1.6` added |
| `python manage.py makemigrations --check --dry-run` / `check` | Pass |
| `python manage.py migrate` applies `reports.0001`, `reports.0002_reporting_views` | Pass. Reversed (`migrate reports zero`, views dropped) and re-applied |
| `pytest` | Pass: 662 passed (30 new: `test_report_schemas`, `test_reports`, `test_report_pages`, `test_source_files`) |
| `ruff check .` / `ruff format --check .` | Pass (195 files) |
| `check_stock_ledger` | Pass |
| `docker build --target prod .` | Pass |
| Browser check of the three report pages and a CSV download over the dev demo orders | Pass after one fix, below. 26 sales orders, revenue 1,612.65 USD (25 x 8.75 + 1,393.90): matches the data; the shipped order is included, cancelled ones are not |

Report query tests commit their data (`transaction=True`), because the SQLAlchemy engine uses its
own connection and cannot see a Django test's uncommitted transaction. A session fixture closes the
engine's pool before pytest-django drops the test database.

Found and fixed:
- An unknown timezone raised `ZoneInfoNotFoundError` (a `KeyError`, which Pydantic does not turn
  into a validation error) instead of a form error; now a `ValueError`.
- Five Python files (incl. 3.9's import admin and tests) contained a literal, invisible U+FEFF
  character where the escape `\ufeff` was meant; replaced, and `tests/unit/test_source_files.py`
  now fails if one appears again.
- The report tabs showed square bullets (the admin styles every `ul li`).

Step 3.11a (request IDs and log redaction), run on 2026-10-31 by Claude in the dev image against
the Compose `db` service, as above.

| Check | Result |
|---|---|
| `python manage.py makemigrations --check --dry-run` / `check` | Pass (no model changes) |
| `python manage.py migrate` | Pass (nothing to apply) |
| `pytest` | Pass: 694 passed (32 new: `test_log_filters`, `test_request_id_middleware`, `test_sensitive_logging`) |
| `ruff check .` / `ruff format --check .` | Pass (199 files) |
| `docker build --target prod .` | Pass |
| Live log lines against the dev database | Pass: Django's own `DisallowedHost` line carried the received `X-Request-ID`; a real PostgreSQL unique-violation traceback printed `Key (email)=(l***@example.com)` |

Mutation checks: without the `sensitive_post_parameters` decorators three tests fail; without
`sensitive_variables` the service test fails.

Found and fixed:
- `@sensitive_variables` cannot hide a value that also passes through another decorator's wrapper:
  `@transaction.atomic`'s wrapper frame kept the address command (with the street lines) in its
  `args`, visible in error reports. `add_address` and `update_address` now open the transaction
  with `with transaction.atomic():` inside the function.
- The first version of the service test read the plain-text report, which has no local variables,
  and so passed even without the decorator; it now checks the frame variables.

Step 3.11b (i18n), run on 2026-10-31 and 2026-11-01 by Claude in the dev image (now with GNU
gettext) against the Compose `db` service, as above.

| Check | Result |
|---|---|
| `python manage.py makemigrations --check --dry-run` / `check` | Pass (no model changes) |
| `python manage.py migrate` | Pass (nothing to apply) |
| `makemessages -l uk --no-location` | Pass: the committed `.po` and `.mo` are unchanged by it |
| `msgfmt --check --statistics` | 447 translated messages, no warnings |
| `pytest` | Pass: 718 passed (24 new: `test_i18n`, `test_translation_catalog`) |
| `ruff check .` / `ruff format --check .` | Pass (202 files) |
| `check_stock_ledger` | Pass |
| `docker build --target prod .` | Pass; the image contains `locale/uk/LC_MESSAGES/django.mo` |
| Browser check (product list, orders, order page, cart, profile; switcher both ways) at 1280 px and 375 px | Pass after two fixes, below. No horizontal scroll at 375 px |

Mutation checks: without `use_language` in the profile view, the "message in the new language"
test fails; changing the `.po` without recompiling fails the staleness test.

Found and fixed:
- The switcher showed "Англійська" for English: `get_available_languages` translates the names.
  Each language is now named in itself (`get_language_info_list`, `name_local`), and tested.
- "через 1 хвилина" on the order timeline: Django's `timesince` gives the nominative, which
  "через" cannot take. Now "минуло: 1 хвилина".
- Tests: requests through the test client left their language active on the thread, so a later
  test ran in Ukrainian. `tests/conftest.py` resets the language after every test.
- `compilemessages` without `--ignore venv` also recompiled Django's catalogs in the local,
  git-ignored `venv/` visible through the bind mount (same sources, no effect); the documented
  command now passes `--ignore venv`.

Step 3.11c (customer emails), run on 2026-11-01 by Claude in the dev image against the Compose
`db` service, as above.

| Check | Result |
|---|---|
| `python manage.py makemigrations --check --dry-run` / `check` | Pass (no model changes) |
| `python manage.py migrate` | Pass (nothing to apply) |
| `makemessages -l uk --no-location` / `msgfmt --check` | Pass: 469 translated messages (22 new), catalog unchanged by a second run |
| `pytest` | Pass: 734 passed (16 new: `test_order_emails`, `test_prod_settings`) |
| `ruff check .` / `ruff format --check .` | Pass (205 files) |
| `check_stock_ledger` | Pass |
| `docker build --target prod .` | Pass (the build step now passes a placeholder `SITE_URL`) |
| The four emails rendered for demo orders (text), and the HTML "placed" email in English and Ukrainian at 1280 px and 375 px | Pass; no horizontal scroll at 375 px |

Mutation checks: sending at once instead of `transaction.on_commit` fails the rollback test (and
the refund wording test, because the email then goes out before the refund); rendering without the
customer's language fails both language tests.

Found and fixed:
- `docker-compose.yml` began with a stray `it ` (committed in "Fixes"), which made every
  `docker compose` command fail with "Top-level object must be a mapping"; removed.

Step 3.11d (documentation site), run on 2026-11-01 by Claude in the dev and docs images against
the Compose `db` service, as above.

| Check | Result |
|---|---|
| Lock file | `requirements/docs.txt` compiled with `--universal --generate-hashes` (zensical 0.0.74, mkdocstrings-python 2.0.10) |
| `zensical build --strict --clean` (docs image) | Pass, no warnings (griffe included) |
| Built site: internal links | Pass after one fix, below |
| `python manage.py makemigrations --check --dry-run` / `check` / `migrate` | Pass (no model changes) |
| `pytest` | Pass: 776 passed (42 new: `test_docs_reference`) |
| `ruff check .` / `ruff format --check .` | Pass |
| `check_stock_ledger` | Pass |
| `makemessages` | Catalog unchanged |
| `docker build --target prod .` | Pass |
| Browser check of the site (home, API pages, search for `place_order`) at 1280 px and 375 px | Pass; no horizontal scroll at 375 px |

Mutation check: removing a module from its reference page fails `test_docs_reference`.

Found and fixed:
- `place_order`'s "Raises" section was not in Google style, so the docs tool could not read it
  (griffe warnings, which `--strict` does not count); rewritten, and verification now also checks
  the build output for `griffe:` lines.
- About 60 public classes and functions shown in the reference had no docstring; added (short,
  existing ones unchanged).
- The README's opening links (`CLAUDE.md`, `docs/evaluation-checklist.md`) are repository paths and
  were broken on the site; the home page now has its own introduction and includes the README from
  "Status" on (marked with invisible `--8<--` section comments).
- The Dockerfile's gettext `RUN` line had lost its line continuations in Step 3.11b (it still
  worked); restored.

Step 3.11e (production media and the production-like stack), run on 2026-11-01 by Claude:
`compose.prod.yml` built and started locally with a generated `.env.prod` and a self-signed
certificate for `shop.localhost`.

| Check | Result |
|---|---|
| `nginx -t` (nginx 1.30.6) / `docker compose -f compose.prod.yml config` | Pass |
| Stack start: `migrate` as a one-off, then `up -d` | Pass; app health check healthy over plain HTTP (redirect exemption) |
| `http://shop.localhost:8080/products/?q=tea` | 301 to `https://shop.localhost:8443/products/?q=tea` |
| A product image through nginx | 200 `image/webp`, `Cache-Control: public, max-age=31536000, immutable`, `nosniff` |
| `/media/imports/<file>` (the file exists), `/media/`, `/media/products/`, `../` and wrong-name variants | All 404 |
| Static CSS (hashed name from the manifest) | 200 |
| Login over HTTPS | 302 to the account page; `sessionid` `Secure; HttpOnly`, `csrftoken` and `django_language` `Secure`; HSTS header |
| Request ID | The login's ID appears in nginx's access log and on Django's log line; a client-sent `X-Request-ID` is replaced |
| Built prod image | Contains no `.env`, `.env.prod` or certificates |
| `pytest` | Pass: 777 passed (1 new: only `/health/` is exempt from the HTTPS redirect) |
| `makemigrations --check`, `migrate`, `ruff check`, `ruff format --check`, `check_stock_ledger`, `docker build --target prod` | Pass |
| Browser check through the proxy | Not run: the in-app browser rightly refuses the self-signed certificate. The pages are the app's own (browser-checked in earlier steps); the proxy behaviour is covered by the checks above |

Mutation check: without `SECURE_REDIRECT_EXEMPT` the new test fails (and the container's health
check would fail on the redirect).

Found and fixed:
- Uploaded import files live under `media/imports/`; serving all of `/media/` would have made them
  public. nginx serves only the exact product image name pattern.
- `.dockerignore` did not list `.env.prod` or the certificates folder, which `COPY . .` in the
  prod stage would have baked into the image; added before the first build.
