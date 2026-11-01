# ShopBase: project instructions for Claude

Read this file at the start of every session. It is the source of truth for scope, rules and confirmed decisions. If the code and this file disagree, stop and flag it. Do not silently pick one.

**Session start (do this before changing anything):**
1. Read this file, then `docs/architecture.md` (entities, workflows, reasoning) and `docs/evaluation-checklist.md` (what is done and what is verified).
2. Check `git status` and `git log -10 --oneline` to see what changed since the status in section 8 was written.
3. Say in two or three sentences where the project stands and what you propose to do next. Wait for a go-ahead if the next step is not already clear from section 8.

Do not rely on any earlier chat. Anything decided in conversation that is not written in these files must be added to them before the session ends, or it is lost.

## 1. Purpose

ShopBase is a small, realistic Django e-commerce app (physical products). It is a non-commercial, single-developer pet project whose goal is to demonstrate Python backend skills in a technical evaluation (Junior+ to Middle). Every technology and feature must have a practical purpose in the app. Never add code only to tick a checklist item.

## 2. Stack

Python 3.12, Django 5.2 LTS, PostgreSQL, psycopg 3, Django ORM (normal operations), raw SQL (selected operations, constraints, indexes, structure changes), SQLAlchemy Core with `create_engine()` (reporting only), Pydantic (+ pydantic-settings), HTML/CSS/Django templates, Docker + Docker Compose, pytest + pytest-django. All dependency versions pinned (`requirements/*.in` compiled to hashed `.txt`).

## 3. Working rules

- Work incrementally. Never generate large amounts of code before the design is agreed. One logical feature (or small related group) at a time.
- For each task: (1) explain what and why, (2) list affected files/modules, (3) implement, (4) add tests, (5) explain important decisions, (6) update docs and the evaluation checklist.
- Do not modify unrelated files. Avoid rewrites of finished components; if an architectural change is needed, explain the reason and impact first.
- Clean, readable PEP 8 / Django-conventional code. Prefer simple solutions; no unnecessary abstractions or patterns. Do not invent requirements or silently omit any.
- No deprecated APIs or outdated practices.
- SQL is always parameterized; never build SQL with string interpolation/f-strings.
- Never commit secrets. Configuration comes from the environment (`.env.example` is committed, `.env` is not).
- Meaningful error handling and logging. Explain non-obvious code.
- When there are several options, give a short trade-off summary and recommend one.
- Keep README and docs consistent with the actual implementation.
- Timezone-aware datetimes only; store UTC (`USE_TZ=True`, `TIME_ZONE="UTC"`).
- Money is `Decimal` everywhere (`numeric(12,2)`), never float. One currency, set in settings.
- No real payment providers; never collect or store card data.

## 4. Structure

```
config/                 Django project (settings/{base,dev,test,prod}.py, urls, wsgi, asgi)
apps/                   common, accounts, catalog, inventory, cart, orders, payments, shipping, imports, reports
infrastructure/         database/ (SQLAlchemy engine, sql/*.sql), payments/ (mock gateways, factory), storage/
templates/ static/ locale/uk/ tests/{unit,integration,functional,fakes}/ docs/ requirements/
```

Each app: `models.py`, `services.py` (writes + business rules), `selectors.py` (complex reads), `forms.py`, `schemas.py` (Pydantic), `views.py` (thin), `urls.py`, `admin.py`.

Dependency direction (no cycles):

```
common <- accounts, catalog <- inventory <- cart
payments, shipping: leaf services, do not import orders code (FK to orders by string only)
orders: orchestrates checkout (inventory + payments + shipping + cart); reads accounts for emails
reports: reads DB only via SQLAlchemy, imports no other app's code
imports: calls catalog/inventory services
exception: catalog storefront queries select_related("stock") (inventory's relation, by name only, no import)
infrastructure: imports only apps.common
```

`tests/unit/test_architecture.py` enforces these rules (and D20); update its `ALLOWED_APP_IMPORTS` together with this diagram.

## 5. Confirmed decisions (D1-D37)

- D1 Django 5.2 LTS, Python 3.12, psycopg 3 (Django 4.2 is out of support).
- D2 Custom `User` model (email login) from the very first migration.
- D3 Typed settings via `pydantic-settings`; split settings modules.
- D4 Business apps live in `apps/` (labels stay short, e.g. `catalog`); project package is `config/`.
- D5 Django migrations own the whole schema (raw SQL via reversible `RunSQL`). SQLAlchemy is read-only, used only by `reports`; it never creates tables.
- D6 Decimal money, single currency from settings.
- D7 Stock concurrency: `select_for_update()` ordered by product id + DB CHECK constraints as backstop.
- D8 Reservations are decoupled from orders via `Order.reservation_token` (UUID). `inventory` never imports `orders`.
- D9 Cart requires login (no guest cart).
- D10 Admin = customized Django admin + custom staff-only report views.
- D11 Declined payment keeps the reservation; customer may retry until expiry. A management command `release_expired_reservations` cancels unpaid orders and releases stock. Clarified 2026-10-31 (per D8): the command belongs to the orders step; it calls `inventory.services.expire_reservations()` (returns the units and the expired tokens) and cancels the orders with those tokens.
- D12 Product search: PostgreSQL full-text search (`simple` config). Revised 2026-10-31 (per D19): the search document is a generated column (`GeneratedField` of `SearchVector`, name/SKU weight A, description weight B) with a native `GinIndex`, both in a normal Django migration; no raw SQL or trigger is needed.
- D13 Docs: MkDocs Material + mkdocstrings. Optional small read-only API with Django Ninja later, only after core features are done. Revised by D34 (Zensical, no Ninja API).
- D14 Dependencies: `requirements/*.in` compiled with pip-tools (or `uv pip compile`) to pinned, hashed `.txt`.
- D15 i18n covers UI strings, validation messages and emails (English + Ukrainian, incl. Ukrainian plural forms). Product content stays single-language.
- D16 Static via WhiteNoise in the container; media on a Docker volume behind the storage abstraction.
- D17 Forms validate HTTP input, then build a Pydantic command object (e.g. `CheckoutCommand`) that services accept. No triple validation.
- D18 (confirmed 2026-10-31, built in Step 3.2a) Sensitive columns (phone, street address) are encrypted with Fernet keys from `FIELD_ENCRYPTION_KEYS` (required; comma-separated; first key encrypts, all keys decrypt, rotate by prepending a new key). Implemented as our own `apps/common/fields.py` `EncryptedTextField` on `cryptography`'s `MultiFernet` (no third-party field package). Encrypted columns allow only `isnull` lookups.
- D19 Prefer native Django constraints and indexes (`UniqueConstraint`, `CheckConstraint`, `GinIndex`) when they express the rule. Use reversible `RunSQL` only for what the ORM cannot (reporting views, triggers, special index expressions). Applied: `User` has `UniqueConstraint(Lower("email"))`; `CustomerProfile` has a `CheckConstraint` on `language`; `Address` has a partial `UniqueConstraint` (one default per user); `Category` CHECK not-own-parent; `Product` CHECK `price > 0` and `GinIndex` on `search_vector`; `ProductImage` partial `UniqueConstraint` (one main image per product). Django does not validate conditional unique constraints across inline formset forms: admin inlines use `apps.common.admin.SingleFlagInlineFormSet`.
- D20 Exceptions: base class `ShopBaseError` in `apps/common/exceptions.py`; each app keeps its specific errors in its own `exceptions.py`.
- D21 Slugs keep Cyrillic letters (`slugify(..., allow_unicode=True)`), are generated server-side from the name when empty (fallback: SKU; `-2`, `-3` on collision) and never change on rename. URL patterns use `<str:slug>` because `<slug:...>` is ASCII-only.
- D22 Storefront CSS (checklist 7-9) is its own step after product images; until then templates are plain HTML.
- D23 Time-dependent services take a `clock` argument (`apps/common/clock.py`, default `system_clock`); tests use `tests/fakes/clock.FakeClock`.
- D24 The stock ledger (`StockMovement`) is append-only, enforced by a PostgreSQL trigger in a reversible `RunSQL` migration. Every stock change goes through `apps/inventory/services.py`; `check_stock_ledger` verifies stock against ledger and reservations.
- D25 One cart per customer (`OneToOneField`), emptied after checkout; no cart history (orders snapshot their lines). `CartItem.price_when_added` is informational only: the current price is always charged. Cart changes lock the cart row.
- D26 Step 3.6 design (agreed 2026-10-31): split into 3.6a pricing and coupons and 3.6b orders and placing an order; payments stay in 3.7, so after 3.6b orders wait for payment. A minimal `shipping` app is created in 3.6b for the `Shipment` address snapshot (street lines encrypted, D18; status PENDING), full shipping workflow later. Order numbers are random (`secrets`, e.g. `SB-7K3M-9Q2X`), not sequential. A hidden `checkout_key` (unique on `Order`) makes a double submit return the existing order. Coupons: percent or fixed, active flag, validity window, optional minimum subtotal, case-insensitive codes; no usage limits for now. Order statuses for now PENDING_PAYMENT, PAID, CANCELLED in an explicit transition table (`change_status()`, `InvalidStatusTransition`, `OrderStatusHistory`); the cart is kept until payment succeeds.
- D27 Payments (agreed and built 2026-10-31): only test gateways (`TestCardGateway`, `TestWalletGateway` with a balance limit) behind the `PaymentGateway` protocol, built by `get_gateway()` from `PAYMENT_GATEWAYS`; the pay form has a labelled test-mode scenario selector and no card fields. A Payment is created when the customer presses Pay (not when the order is placed). A PENDING attempt is resumed with the same idempotency key; at most one PENDING and one SUCCEEDED payment per order (partial unique indexes). Money that arrives after the reservation was released, or for an order cancelled meanwhile, is refunded automatically (order CANCELLED, payment REFUNDED; a failed refund is logged for staff). After payment only the bought quantities leave the cart. Lock order: order -> cart -> stock -> reservation.
- D28 Shipping and staff actions (agreed and built 2026-10-31): order status shows what the customer cares about (PAID -> SHIPPED -> DELIVERED); the shipment keeps the warehouse detail (PENDING -> PACKED -> SHIPPED -> DELIVERED, or CANCELLED), each with its own transition table, moved together by orders services. Staff act in the Django admin (buttons on the order page, bulk actions on the list) through services, guarded by the permissions `orders.fulfil_order` and `orders.cancel_paid_order`. Staff may cancel a paid order until it ships: refund through the gateway and RETURN stock movements (a new ledger kind, so reports can tell undone sales from deliveries). Shipped orders cannot be cancelled (returns are out of scope). Customer emails are deferred to an emails + i18n step.
- D29 Product imports (agreed and built 2026-10-31): CSV and JSON Lines, read as generators row by row; admin upload runs immediately within 5 MB / 20,000 rows, the `import_products` command has no limit (no task queue). Rows upsert by SKU through `catalog.services.upsert_product` (empty cell = unchanged; category by existing slug only) and set stock through `inventory.services.set_on_hand` (ADJUSTMENT). Each row has its own savepoint; a dry run is one transaction rolled back at the end. Prices need a dot decimal. Errors stored on `ImportJob` (max 1000) and downloadable as CSV. No images in imports (fetching URLs would let a file make the server request arbitrary addresses).
- D30 Reports (agreed and built 2026-10-31): SQLAlchemy Core engine built from Django's database settings, read-only enforced by PostgreSQL (`SET SESSION CHARACTERISTICS AS TRANSACTION READ ONLY` on connect); report SQL reads only the reporting views from `reports/0002`. A sale is an order that is paid, shipped or delivered, dated by `paid_at`; days are days in the viewer's timezone. Staff pages at `/staff/reports/` in the admin's look, permission `reports.view_reports` (on a `managed = False` model), CSV export. Low stock threshold `SHOP_LOW_STOCK_LEVEL` shared with the storefront.
- D31 Step 3.11 split and request IDs (agreed 2026-10-31): 3.11a request IDs + log redaction, 3.11b i18n, 3.11c customer emails, 3.11d MkDocs, 3.11e production media; the optional Ninja API is not built. `RequestIdMiddleware` reuses a safe incoming `X-Request-ID` or makes a UUID; `RequestIdFilter` and `RedactingFilter` (`apps/common/log.py`) sit on the log handler. Error reports hide sensitive POST fields and service commands; a function using `sensitive_variables` opens its transaction with `with transaction.atomic()`, never as a decorator.
- D32 i18n (agreed and built 2026-10-31): the language comes from Django's language cookie (set from the profile at login and on profile save, and by the footer switcher `accounts:set_language`, which also saves a customer's choice), then `Accept-Language`; a cookie, not the session, so the choice survives logout. No URL prefixes. English is the source language; only `locale/uk` has a catalog, `.po` and `.mo` committed, checked by tests. Messages that reach users through `str(error)` are `gettext_lazy`; stored status reasons stay English (`gettext_noop`) and are translated when shown. GNU gettext is installed in the dev image only.
- D33 Customer emails (agreed and built 2026-11-01): placed, paid, shipped, cancelled (none for delivered), scheduled by `orders/status.py` with `transaction.on_commit` for every status change, built in `orders/emails.py` in the customer's language and timezone, plain text plus HTML alternative, links from `SITE_URL` (prod refuses localhost), no street lines. Sent synchronously after commit; failures are logged and never raised (an outbox table with retries is the upgrade path if mail must not be lost). SMTP settings from the environment.
- D34 Documentation site (agreed and built 2026-11-01, revises D13): Zensical instead of Material for MkDocs (in maintenance mode), configured in `mkdocs.yml` so MkDocs + Material can still build it; mkdocstrings reads the code statically (no Django setup). Own `requirements/docs.in`/`docs.txt` and `docs` Docker stage, Compose service behind the `docs` profile (port 8001). `architecture.md` stays in `shopbase-context/docs/` and is included into the site; the home page includes the README from "Status" on. Verification: `zensical build --strict --clean` with no `griffe:` lines; `test_docs_reference` keeps `docs/reference/` and the code in step. No Django Ninja API.
- D35 Production stack (agreed and built 2026-11-01): `compose.prod.yml` with nginx (pinned version) in front of the prod image and PostgreSQL. nginx ends TLS (certificate from the git-ignored `deploy/certs/`), redirects HTTP to `SITE_URL`, serves only `/media/products/<32 hex>.webp` from the read-only media volume (immutable cache) and returns 404 for any other media path (import uploads stay private), and sets `X-Request-ID` to its `$request_id`. Static files stay with WhiteNoise. `/health/` is exempt from the HTTPS redirect for the container health check. Migrations are a one-off command. Settings in the git-ignored `.env.prod`; `.dockerignore` keeps secrets and certificates out of images. Local trial at https://shop.localhost:8443 with a self-signed certificate.
- D36 Static analysis (agreed and built 2026-11-01): ruff with extended rules tied to project rules (`S`, `DTZ`, `G`/`LOG`, `T20`, `C90` max 10, plus `SIM`, `C4`, `PIE`, `RET`, `RUF`, `PT`; ignores documented in `pyproject.toml`); mypy with django-stubs and the Pydantic plugin, `check_untyped_defs`, no blanket annotation requirement, `# type: ignore[code]` only; pip-audit on the hashed lock files; Django's `check --deploy` as a test (HSTS include-subdomains W005 and preload W021 silenced in `prod.py`: a deployment decision for the domain owner). One script, `scripts/check.sh`, locally and in GitHub Actions (`.github/workflows/checks.yml`, dev image + PostgreSQL). No pre-commit hooks (tools live in Docker), no bandit/pylint (overlap with ruff).
- D37 Authentication hardening (built 2026-11-01): session-based auth from `django.contrib.auth` only; login throttle per email (`LOGIN_FAILURE_LIMIT` 5 in `LOGIN_LOCKOUT_MINUTES` 15) enforced by `apps.accounts.backends.ThrottledModelBackend` for every login incl. the admin, failures stored as SHA-256 hashes in `FailedLogin`; customer password change (`/accounts/password/`, other sessions end); in the user admin only superusers grant rights or change superuser accounts. Not built: password reset by email, 2FA, registration rate limiting. Described in `docs/authentication.md`.

## 6. Core workflows (summary)

Checkout, three phases so the gateway call never holds DB locks:
1. Atomic (`place_order`): validate cart, lock StockItems (ordered), check availability, create reservations + RESERVE movements, price order (Decimal + discount strategies), create Order/OrderItems (name, sku, price snapshots)/Shipment.
2. `pay_order` phase A (atomic): lock the order, create a PENDING Payment or resume the pending one (D27). Phase B, outside any transaction: the payment service calls the selected `PaymentGateway`.
3. Phase C (atomic): record result. Success -> Payment SUCCEEDED, reservations COMMITTED (SALE movement), Order PAID, bought quantities removed from the cart. Decline/failure -> order stays PENDING_PAYMENT (retry until expiry). Paid but no longer fulfillable -> Order CANCELLED, refund outside the transaction (phase D).

`payments` never changes order status; it returns a `PaymentResult` and `orders` decides. Order status changes go through an explicit transition table (`InvalidStatusTransition`) and are recorded in `OrderStatusHistory`. Payment calls use an idempotency key.

## 7. Evaluation checklist: where each competency lives

| # | Competency | Location |
|---|---|---|
| 1 | Docker, pinned deps | Dockerfile, compose, `requirements/` |
| 2 | Raw SQL objects | `RunSQL` migrations: CHECKs, partial unique index, GIN index, reporting view |
| 3 | Raw SQL ordering/grouping | `reports` `text()` queries; recursive CTE for category tree |
| 4 | Iterators (`iter`, `next`, `enumerate`, `zip`, `reversed`) | import streaming, status timeline, cart-vs-stock |
| 5 | Structure changes + migrations | reversible `RunSQL` migrations |
| 6 | Sensitive data | Argon2, Fernet-encrypted fields, log redaction, secure cookies |
| 7 | CSS styling | `static/css/` |
| 8 | Overflow handling | admin order tables, long names, sticky headers |
| 9 | Box model | layout system documented in `docs/` |
| 10 | Validation | forms + Pydantic + domain rules + tests |
| 11 | Middleware | `RequestIdMiddleware`, `TimezoneMiddleware` |
| 12 | Django forms | registration, address, checkout, product forms |
| 13 | Custom exceptions | `apps/common/exceptions.py` |
| 14 | File management | `infrastructure/storage` |
| 15 | Date/time, timezones | `Clock`, reservation expiry, report ranges, user tz |
| 16 | Math / Decimal | `apps/common/money.py` |
| 17 | SQL aggregation | `reports` |
| 18 | N+1 prevention | selectors + `assertNumQueries` tests |
| 19 | Strategy + Factory | discount rules, payment gateways, `get_gateway()` |
| 20 | API/tech docs | Zensical (MkDocs-compatible) + mkdocstrings, `mkdocs.yml`, `docs/reference/` |
| 21 | SQLAlchemy engine | `infrastructure/database/engine.py` |
| 22 | Modular structure | `apps/` namespace, dependency graph, service interfaces |
| 23 | Test isolation | fakes: gateway, clock, storage; dependency injection |
| 24 | Structured data | Pydantic import schemas, JSON/CSV, report DTOs |
| 25 | i18n | gettext, LocaleMiddleware, `locale/uk` |
| 26 | Static analysis | ruff, mypy + django-stubs, pip-audit, `check --deploy`, `scripts/check.sh`, CI |

Mark each item done in `docs/evaluation-checklist.md` (created in Step 2) as it is implemented and tested.

## 8. Roadmap and status

Step 1 Architecture and planning: DONE (decisions above confirmed).
Step 2 Foundation: DONE (skeleton, Docker/Compose, pinned hashed deps, env-based settings via pydantic-settings, PostgreSQL connection, custom email-login User + initial migration, /health/ endpoint, README, evaluation checklist). Verified by the developer on their machine, 2026-10-31.
Step 3.1 Accounts part 1 (registration, login, logout, account page, case-insensitive email constraint): DONE. Verified 2026-10-31 in the dev container: `makemigrations --check`, `migrate`, `pytest` (120 passed), `ruff check`, `ruff format --check` all pass. Fixed during verification: accounts URLs and login/logout redirect settings were not wired in. Manual browser check not run (covered by `test_accounts_views`).
Step 3.2a Accounts part 2a (`CustomerProfile` with encrypted phone, language, timezone; `EncryptedTextField`; `TimezoneMiddleware` fed from the session at login and on profile save; profile page; admin inline): DONE. Verified 2026-10-31 in the dev container: `makemigrations --check`, `migrate` (0003 also reversed and re-applied), `pytest` (182 passed), `ruff check`, `ruff format --check`, `docker build --target prod` all pass.
Step 3.2b Accounts part 2b (`Address` with encrypted street lines, one default per user via a partial `UniqueConstraint`, row-locked address services, add/edit/delete/make-default pages, admin inline, shipping countries in `SHOP_SHIPPING_COUNTRIES`): DONE. Verified 2026-10-31 in the dev container: `makemigrations --check`, `migrate` (0004 also reversed and re-applied), `pytest` (226 passed), `ruff check`, `ruff format --check` all pass.
Step 3.3a Catalog part a (`Category` tree with recursive-CTE selectors, `Product` with generated full-text `search_vector` + GIN index, `search_products()` with filters/sort, `/products/` list and detail pages, admin with no delete, `apps/common/money.py` + `money` filter): DONE. Verified 2026-10-31 in the dev container: `makemigrations --check`, `migrate` (catalog also reversed and re-applied), `pytest` (301 passed), `ruff check`, `ruff format --check` all pass.
Step 3.3b Catalog part b (Pillow, `infrastructure/storage/images.py` upload checks + WebP re-encoding + EXIF stripping, `ProductImage` with one main image per product, file deletion after commit, image prefetch in listings, `SingleFlagInlineFormSet` which also fixed a 500 error in the 3.2b address admin inline): DONE. Verified 2026-10-31 in the dev container: `makemigrations --check`, `migrate` (0002 also reversed and re-applied), `pytest` (335 passed), `ruff check`, `ruff format --check`, `docker build --target prod` all pass. Open item resolved in Step 3.11e: nginx serves product images in production.
Step 3.3c Storefront styling (D22: plain CSS in `static/css/main.css` with design tokens, `docs/layout.md`, overflow rules, skip link, `/` redirects to the product list; dev Dockerfile now creates `/app/media` owned by `app`): DONE. Verified 2026-10-31: `pytest` (341 passed), `ruff check`, `ruff format --check`, `makemigrations --check`, `docker build --target prod`, plus a visual check at 375 px and 1280 px in the in-app browser. Follow-up done the same day: category/price/sort filters collapse into a `<details>` panel on phones (open on wide screens via `static/js/filters.js`, and whenever a filter in it is in use); 347 tests pass.
Step 3.4 Inventory (`StockItem`, append-only `StockMovement` ledger with trigger, `Reservation` by token, locked services incl. expiry with `Clock`, `check_stock_ledger` command, read-only history admin, storefront stock badges): DONE. Verified 2026-10-31 in the dev container: `makemigrations --check`, `migrate` (inventory reversed to zero and re-applied), `pytest` (398 passed, incl. real-concurrency tests checked to fail without `select_for_update`), `ruff check`, `ruff format --check`, `docker build --target prod` all pass.
Step 3.5 Cart (one cart per customer, locked cart services with stock and 99-unit checks, `get_cart_summary` with problem flags and Decimal totals, `/cart/` table with sticky column, add-to-cart tag on product pages, header count): DONE. Verified 2026-10-31 in the dev container: `makemigrations --check`, `migrate` (cart reversed and re-applied), `pytest` (439 passed, incl. a concurrency test checked to fail without the cart lock), `ruff check`, `ruff format --check`, `docker build --target prod`, browser check at 375 px and 1280 px.
Step 3.6a Pricing and coupons (`Coupon` with case-insensitive unique code and CHECKs, `apps/orders/pricing.py` discount strategies + factory, `quote()` with refusal reasons, coupon admin): DONE. Verified 2026-10-31 in the dev container: `makemigrations --check`, `migrate` (orders reversed and re-applied), `pytest` (471 passed), `ruff check`, `ruff format --check`, `docker build --target prod`.
Step 3.6b Orders and placing an order (`Order`/`OrderItem` copies with arithmetic CHECKs, `OrderStatusHistory`, transition table, `place_order` with checkout key, cancel, `release_expired_reservations`, minimal `shipping` app, checkout and order pages, read-only order admin): DONE. Verified 2026-10-31 in the dev container: `makemigrations --check`, `migrate` (orders/shipping reversed and re-applied), `pytest` (513 passed, incl. a two-customer last-unit checkout race), `ruff check`, `ruff format --check`, `check_stock_ledger`, `docker build --target prod`, browser check at 375 px and 1280 px (6 issues found and fixed, see the checklist log).
Step 3.7 Payments (D27: `Payment` with partial unique indexes, test gateways + `get_gateway()` factory, `pay_order` phases A-D with idempotent resume and automatic refunds, pay form on the order page, read-only payment admin): DONE. Verified 2026-10-31 in the dev container: `makemigrations --check`, `migrate` (payments reversed and re-applied), `pytest` (551 passed, incl. a double-click race checked to fail without the resume logic), `ruff check`, `ruff format --check`, `check_stock_ledger`, `docker build --target prod`, browser check at 375 px and 1280 px (1 issue found and fixed).
Step 3.8 Shipping + admin (D28: shipment workflow and transition table with tracking CHECK, SHIPPED/DELIVERED order statuses, staff pack/ship/deliver/cancel-and-refund in the admin with two permissions and bulk actions, RETURN stock movements, sticky admin order list header, shipment status and tracking for customers): DONE. Verified 2026-10-31 in the dev container: `makemigrations --check`, `migrate` (4 migrations reversed and re-applied, incl. a data migration), `pytest` (578 passed), `ruff check`, `ruff format --check`, `check_stock_ledger`, `docker build --target prod`, browser check of the admin and the customer page (2 issues found and fixed).
Step 3.9 Imports (D29: `ImportJob`, streaming CSV/JSON Lines readers, `ProductRow` validation, `catalog.services.upsert_product`, `inventory.services.set_on_hand`, per-row savepoints, whole-file dry run, admin upload with error table and CSV download, `import_products` command, example files in `docs/imports/`): DONE. Verified 2026-10-31 in the dev container: `makemigrations --check`, `migrate` (imports reversed and re-applied), `pytest` (632 passed), `ruff check`, `ruff format --check`, `check_stock_ledger`, `docker build --target prod`, browser check of an upload with deliberate mistakes (2 issues found and fixed).
Step 3.10 Reports (D30: read-only SQLAlchemy Core engine, reporting views via reversible `RunSQL`, `text()` queries for daily sales / top products / low stock, Pydantic DTOs, staff report pages with CSV export): DONE. Verified 2026-10-31 in the dev container: `makemigrations --check`, `migrate` (reports reversed and re-applied), `pytest` (662 passed), `ruff check`, `ruff format --check`, `check_stock_ledger`, `docker build --target prod`, browser check of the report pages against the demo data (3 issues found and fixed).
Step 3.11a Request IDs and log redaction (D31: `RequestIdMiddleware`, `RequestIdFilter` and `RedactingFilter` on the log handler, `sensitive_post_parameters` / `sensitive_variables` for error reports): DONE. Verified 2026-10-31 in the dev container: `makemigrations --check`, `migrate`, `pytest` (694 passed, incl. checks that fail without the decorators), `ruff check`, `ruff format --check`, `docker build --target prod`, live log lines against the dev database.
Step 3.11b i18n (D32: `LocaleMiddleware`, language cookie from the profile and the footer switcher, Ukrainian catalog with plural forms, `.po` and `.mo` committed and tested, lazy error messages, translated status reasons): DONE. Verified 2026-11-01 in the dev container: `makemigrations --check`, `migrate`, `makemessages` (no change), `msgfmt --check`, `pytest` (718 passed), `ruff check`, `ruff format --check`, `check_stock_ledger`, `docker build --target prod`, browser check in both languages at 375 px and 1280 px (2 issues found and fixed).
Step 3.11c Customer emails (D33: placed/paid/shipped/cancelled emails after commit from the status module, customer's language and timezone, text + HTML, `SITE_URL`, SMTP settings): DONE. Verified 2026-11-01 in the dev container: `makemigrations --check`, `migrate`, `makemessages` (no change), `pytest` (734 passed, incl. checks that fail without `on_commit` or the language override), `ruff check`, `ruff format --check`, `check_stock_ledger`, `docker build --target prod`, rendered emails checked in both languages at 375 px and 1280 px.
Step 3.11d Documentation site (D34: Zensical + mkdocstrings from `mkdocs.yml`, API reference for every app, `docs` image and Compose profile, docstrings completed, reference test): DONE. Verified 2026-11-01: `zensical build --strict --clean` (no warnings), `makemigrations --check`, `migrate`, `pytest` (776 passed), `ruff check`, `ruff format --check`, `check_stock_ledger`, `docker build --target prod`, browser check of the site at 375 px and 1280 px (1 issue found and fixed).
Step 3.11e Production media (D35: `compose.prod.yml` with nginx for TLS, HTTP redirect, product images only, request IDs; `/health/` redirect exemption; `.env.prod` and certificates kept out of git and images): DONE. Verified 2026-11-01 by running the stack locally (redirect, image headers, private import files, static files, HTTPS login with Secure cookies, request IDs in both logs, image contents), plus `makemigrations --check`, `migrate`, `pytest` (777 passed), `ruff check`, `ruff format --check`, `check_stock_ledger`, `docker build --target prod`. Browser check through the proxy not possible (self-signed certificate refused by the in-app browser).
Step 3 is complete.
Step 3.12 Closing the Partial checklist items (D20 fixes: `ImportFileError` moved to `apps/imports/exceptions.py`, `UnknownGatewayError` based on `ShopBaseError`; `test_query_counts` for every admin list and the account page; `test_architecture` for the dependency rules and D20; whole-schema migration round trip): DONE. Verified 2026-11-01: `pytest` (805 passed), `makemigrations --check`, `migrate`, scratch-database round trip (38 -> 0 -> 38, nothing left), `ruff check`, `ruff format --check`, `check_stock_ledger`, docs build, `docker build --target prod`. All 25 checklist items were Done.
Step 3.13 Static analysis (D36: extended ruff rules, mypy with django-stubs and the Pydantic plugin, pip-audit, `check --deploy` test, `scripts/check.sh`, GitHub Actions workflow): DONE. Verified 2026-11-01: `sh scripts/check.sh` passes (ruff, format, mypy with no issues in 131 files, migrations, pip-audit, pytest 806 passed), each tool shown to catch a planted mistake; the workflow will first run on GitHub at the next push. Checklist item 26 added and Done.
Step 3.14 OOP review (`docs/design-patterns.md`: patterns, what was kept and why; improvements: shared `ReadOnlyModelAdmin` / read-only inlines in `apps/common/admin.py`, `TransitionTable` in `apps/common/transitions.py` for the order and shipment state machines, `gateway_class()` in the payment factory and a `TestModeGateway` base): DONE. Verified 2026-11-01: `sh scripts/check.sh` (pytest 823 passed, mypy clean), docs build, planted mistakes caught.
Step 3.15 Code review (`docs/code-review.md`; fixed: CSV formula injection via shared `apps/common/downloads.csv_download`, dev server bound to 127.0.0.1, failed refunds retryable (`retry_refund`, admin "Retry refund", `retry_refunds` command), `scheduler` service in `compose.prod.yml` for `release_expired_reservations` and `retry_refunds` every 5 minutes, crashed imports end as FAILED): DONE. Verified 2026-11-01: `sh scripts/check.sh` (pytest 846 passed), scheduler run on the production stack, docs build.
Step 3.16 Authentication review (D37: user-admin privilege escalation closed, login throttling, password change, `docs/authentication.md`): DONE. Verified 2026-11-01: `sh scripts/check.sh` (pytest 863 passed), migration reversed and re-applied, planted mistakes caught.
Next: to be agreed with the developer.
Step 3 order: accounts -> catalog + storage -> inventory -> cart -> pricing/orders/checkout -> payments -> shipping + admin -> imports -> reports -> docs and polish.

Update this status section whenever a step finishes.

## 9. Developer environment and process notes

- The developer works on **Windows with PowerShell**. Give single-line commands: no `\` line continuations (PowerShell uses a backtick), no bash-only syntax. Docker commands run the same everywhere.
- Lock files are compiled on Windows but installed inside a Linux image, so always compile with `--universal`:
  `uv pip compile requirements/base.in --universal --generate-hashes --python-version 3.12 -o requirements/base.txt`
  then `uv pip compile requirements/dev.in --universal --generate-hashes --python-version 3.12 --constraint requirements/base.txt -o requirements/dev.txt`
- A step is **done** only when these pass locally, and the checklist's verification log records real results, never assumptions:
  `docker compose run --rm web sh scripts/check.sh` (ruff, format, mypy, `makemigrations --check`, pip-audit, pytest) and `python manage.py migrate`. If something could not be run, say so in the log.
- PostgreSQL must be running for `pytest` (`docker compose up -d db`).
- Process the developer asked for on every task: (1) explain what and why, (2) list affected files, (3) implement, (4) add tests, (5) explain important decisions and trade-offs with a recommendation, (6) update README, `docs/` and the checklist. Do not build several features at once.
- The project is a hiring evaluation piece: the developer must be able to explain every line. Prefer simple, readable code over clever or abstract code, and comment non-obvious reasoning.
- Field encryption keys (D18) and every other secret live only in `.env`, never in git.
