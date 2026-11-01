# ShopBase architecture

Reference for the design agreed in Step 1. `CLAUDE.md` holds the rules and the decision list (D1-D20);
this file holds the detail behind them. If the code and this file disagree, flag it and fix whichever
is wrong in the same change. Planned items are marked *(planned)*; the current status of each step is
in `CLAUDE.md` section 8 and `docs/evaluation-checklist.md`.

## 1. Layout

```
config/            Django project: settings/{env,base,dev,test,prod}.py, urls, wsgi, asgi
apps/              Business apps (modular monolith, one PostgreSQL database)
infrastructure/    database/ (SQLAlchemy engine, sql/*.sql), payments/ (mock gateways + factory),
                   storage/ (image checks and re-encoding; done)  -- others created when first needed
templates/ static/ locale/uk/
tests/             unit/ (no DB), integration/ (PostgreSQL), functional/, fakes/ (test doubles)
docs/              this file, evaluation-checklist.md, MkDocs sources (planned)
requirements/      *.in (direct deps) + compiled hashed *.txt
```

Each app follows the same shape: `models.py`, `services.py` (writes, business rules), `selectors.py`
(complex reads), `forms.py`, `schemas.py` (Pydantic), `exceptions.py`, `views.py` (thin), `urls.py`,
`admin.py`. Create only the files an app actually needs.

## 2. Apps and responsibilities

| App | Responsibility | Status |
|---|---|---|
| `common` | `ShopBaseError`, middleware, `Clock`, money helpers, `TimeStampedModel`, log redaction | health check, `ShopBaseError`, `EncryptedTextField`, `TimezoneMiddleware`, `RequestIdMiddleware`, log filters, `Clock` |
| `accounts` | Custom user (email login), customer profile, addresses, registration/login/logout | user, registration, login, logout, profile, addresses |
| `catalog` | Categories, products, images, search/filter/sort selectors, storefront views | categories, products, search, storefront |
| `inventory` | Stock quantities, reservations, stock-movement ledger | done |
| `cart` | Cart and cart items, availability validation | done |
| `orders` | Checkout orchestration, pricing/discounts, orders and items, status machine, history | coupons, pricing, placing, cancel, expiry |
| `payments` | `Payment` records, `PaymentService`, gateway selection | done |
| `shipping` | Delivery info snapshot, shipment status | done |
| `imports` | CSV/JSON product import with row-level validation and error report | done |
| `reports` | Sales and inventory analytics via SQLAlchemy Core, staff-only pages | done |

## 3. Dependency rules (no cycles)

```
common  <-  accounts, catalog  <-  inventory  <-  cart
payments, shipping: leaf services; they never import orders code (FK to orders by string label)
orders: orchestrates checkout (inventory + payments + shipping + cart); reads accounts for emails
reports: reads the database only through SQLAlchemy, imports no other app's code
imports: calls catalog / inventory services
```

These rules are checked by `tests/unit/test_architecture.py`, which fails on any import an app
is not allowed (and on exceptions outside D20). Public interface of an app = its `services.py`
and `selectors.py`. Other apps do not reach into its
models for writes. `inventory` never imports `orders`; reservations are linked to orders by a
`token` UUID stored on the order (D8).

## 4. Entities

Money is `Decimal` (`numeric(12,2)`), one currency from settings. All timestamps are `timestamptz`
(stored in UTC).

**accounts**
- `User` *(done)*: email (unique, case-insensitive via `UniqueConstraint(Lower("email"))`), first_name,
  last_name, is_staff, is_active, date_joined. `USERNAME_FIELD = "email"`.
- `CustomerProfile` *(done)*: 1:1 User (`related_name="profile"`); phone (encrypted, D18, stored as
  E.164 such as `+380671234567`), preferred language (CHECK constraint: one of `LANGUAGES`), timezone
  (IANA name, checked in Python because the list changes with tzdata). Created by `register_user` in
  the same transaction; `ensure_profile()` creates it for users made in the admin or by `createsuperuser`.
- `Address` *(done)*: User FK (`related_name="addresses"`); recipient_name, line1/line2 (encrypted, D18),
  city, postal_code, country (one of `SHOP_SHIPPING_COUNTRIES` in settings), `is_default`. At most one
  default per user, enforced by a partial `UniqueConstraint` (`... WHERE is_default`). Rule kept by the
  services: a customer with addresses has exactly one default; the first address becomes it, and deleting
  it promotes the oldest remaining one. Every address-book change locks the user row (`select_for_update`)
  so concurrent changes for one customer run in turn. Orders will copy the address (snapshot).

**catalog**
- `Category` *(done)*: name, unique slug, nullable parent (`PROTECT`: no deleting a category that has
  subcategories or products). CHECK: not its own parent; longer loops are rejected in `clean()` using the
  ancestors query. Tree queries are recursive CTEs in `selectors.py`, with a depth limit of 20.
- `Product` *(done)*: sku (unique, stored upper case), name, slug, description, price (`numeric(12,2)`,
  CHECK `price > 0`), category FK (`PROTECT`), `is_active` (deactivate, never delete; delete is disabled
  in the admin), created/updated timestamps. `search_vector` is a PostgreSQL generated column
  (`GeneratedField`, D12): name and SKU at weight A, description at weight B, `simple` config, GIN index.
  Search uses `websearch` syntax (words, "phrases", -exclusions) ranked by `SearchRank`; whole words
  only, no prefix matching.
- Slugs (D21): generated from the name when left empty, keep Cyrillic letters (`allow_unicode`), fall
  back to the SKU, numbered on collision (`-2`, `-3`), and do not change when the product is renamed.
- `ProductImage` *(done)*: product FK (CASCADE), image (WebP under `products/<uuid>.webp`), width and
  height (filled by Django, used in `<img width height>`), alt text, position, `is_primary` (partial
  `UniqueConstraint`: one main image per product). `Product.main_image` is the main image, else the first
  by position. Uploads go through `infrastructure.storage.images.prepare_image()` (size, pixel and format
  checks; EXIF orientation applied, metadata stripped, scaled to 2000 px). Files are deleted only after
  commit (`post_delete` signal, and on replacement in `save()`).
- Admin inlines with a single flag per parent (default address, main image) use
  `apps.common.admin.SingleFlagInlineFormSet`: Django does not validate conditional unique constraints
  across inline forms, so the formset checks and moves the flag itself.
- Storefront: `/products/` (GET filters: `q`, `category` slug incl. subcategories, `min_price`,
  `max_price`, `sort`; 24 per page) and `/products/<slug>/` with breadcrumbs. Filters go through
  `ProductFilterForm` -> `ProductQuery` (Pydantic) -> `search_products()` (D17).

**inventory** *(done)*
- `StockItem` *(done)*: 1:1 Product (`related_name="stock"`, `PROTECT`); `on_hand`, `reserved`; available =
  `on_hand - reserved`. CHECK `on_hand >= 0`, `reserved >= 0`, `reserved <= on_hand`. Created on the first
  stock receipt; a product without one has 0 available.
- `StockMovement` *(done)*: append-only ledger: kind (RESTOCK, ADJUSTMENT, RESERVE, RELEASE, EXPIRE, SALE),
  `on_hand_delta`, `reserved_delta` (a reservation moves only `reserved`, a sale both), reference
  (reservation token), note, actor (`PROTECT`), created_at. CHECK: at least one delta is non-zero. A
  PostgreSQL trigger (raw SQL migration `0002`) rejects UPDATE and DELETE.
- `Reservation` *(done)*: `token` UUID shared by all lines of one checkout, product, quantity (> 0), status
  ACTIVE / COMMITTED / RELEASED / EXPIRED, created_at, `expires_at`. Unique (token, product); partial index
  on `expires_at` for active rows.
- Services (`services.py`): `receive_stock`, `adjust_stock`, `reserve` (all or nothing;
  `InsufficientStockError` lists every short product), `commit_reservation` (idempotent; an active
  reservation past its time can still be committed until the expiry job has run), `release_reservation`
  (idempotent), `expire_reservations(clock)` (returns the expired tokens). Each locks `StockItem` rows in
  product-id order, then reservation rows, and writes one ledger row per change.
- `selectors.py`: `available_quantities()` (one query); `stock_mismatches()` (raw SQL `GROUP BY`/`HAVING`)
  behind the `check_stock_ledger` management command.
- Storefront: `{% stock_badge %}` (inventory template tag) shows "Out of stock", and on the product page
  "In stock" / "Only N left" (at most 5). Catalog joins `stock` by relation name; it never imports
  inventory code.

**cart** *(done)*
- `Cart` *(done)*: one per customer (`OneToOneField` to the user, D25), created on first add and
  emptied after a paid checkout. No cart history: orders keep their own snapshot.
- `CartItem` *(done)*: cart, product (`PROTECT`), quantity (CHECK 1 to `CART_MAX_QUANTITY` = 99),
  `price_when_added` (only to show "price changed"; the current price is always charged), added_at.
  Unique (cart, product).
- Services: `add_to_cart`, `set_quantity` (0 removes; only increases are checked against stock and
  the product being sold), `remove_from_cart`, `clear_cart`. Each locks the customer's cart row
  first. Stock is checked when adding for a friendly early answer; nothing is held until
  `inventory.reserve()` at checkout.
- `get_cart_summary()`: lines with current price, Decimal line totals, units available and a
  problem flag (unavailable, out of stock, not enough stock); subtotal; `can_checkout`. Two queries.
- Pages (login required, D9): `/cart/` (table that scrolls sideways on phones with a sticky product
  column), add/update/remove as POST + redirect with messages. The product page shows the
  add-to-cart form via the `{% add_to_cart %}` tag, or "Log in to buy" for visitors. Header shows
  "Cart (N)" through a lazy context processor (one query, logged-in pages only).

**orders** *(placing done; payment in Step 7)*
- `Order` *(done)*: random public number (`SB-XXXX-XXXX`, `secrets`, alphabet without 0/O/1/I/L/U), user
  (`PROTECT`), status, currency, subtotal, discount_total, total (CHECK total = subtotal - discount),
  coupon code copy, `reservation_token` (unique, D8), `checkout_key` (unique, D26), placed/paid/cancelled at.
- `OrderItem` *(done)*: product (`PROTECT`) plus **product_name, sku, unit_price copies**, quantity (> 0),
  line_total (CHECK = unit_price * quantity). Unique (order, product).
- `OrderStatusHistory` *(done)*: from, to, reason, actor, time. Written only by `status.change_status()`
  (or `record_placed()` for the first row).
- Status machine (`apps/orders/status.py`): PENDING_PAYMENT -> PAID | CANCELLED; PAID -> SHIPPED |
  CANCELLED (staff, with refund and RETURN stock movements); SHIPPED -> DELIVERED; DELIVERED and
  CANCELLED final. Anything else raises `InvalidStatusTransition` and records nothing. The caller holds a
  lock on the order row.
- `place_order(user, CheckoutCommand)` (phase 1, one transaction): lock the cart; same checkout key ->
  return the existing order; own address; cart not empty and without problems; `quote()` (an unusable
  coupon stops the order); `inventory.reserve()` with a new token; create order, line copies, shipment
  address copy, first history row. The cart is kept until payment.
- `cancel_order()` (customer, awaiting payment only) releases the reservation. `cancel_expired_orders()`
  (command `release_expired_reservations`) expires reservations, then cancels every unpaid order whose
  reservation is expired, which also repairs an earlier interrupted run.
- Pages: `/checkout/` (summary, address radio list, coupon preview, place order), `/orders/`,
  `/orders/<number>/` (lines, address, timeline via `itertools.pairwise`, cancel). Other customers' numbers
  give 404. Admin: orders read-only with lines, shipment and history.
- `Coupon` *(done)*: code (stored upper case, unique regardless of case), kind (PERCENT / FIXED), value,
  `is_active`, `valid_from` (inclusive) / `valid_until` (exclusive, optional), optional `min_subtotal`.
  CHECKs: value > 0, percent <= 100, end after start, minimum >= 0. No usage limits yet.
- Pricing *(done)*, `apps/orders/pricing.py`: `quote(subtotal, coupon_code, clock)` returns a `PriceQuote`
  (subtotal, discount, total, applied code, or the reason a code was refused). Discounts use the Strategy
  pattern (`NoDiscount`, `PercentageDiscount`, `FixedAmountDiscount`) chosen by the factory
  `discount_strategy_for(coupon)`. Percentages round once on the order total (half up); a discount
  never exceeds the subtotal.

**payments** *(done)*
- `Payment` *(done)*: one attempt; order (by label `"orders.Order"`, `PROTECT`), amount (> 0), currency,
  status PENDING / SUCCEEDED / DECLINED / FAILED / REFUNDED, gateway code, test scenario, unique
  `idempotency_key`, provider and refund references, failure code, created/completed times. At most one
  PENDING and one SUCCEEDED per order (partial unique indexes). No card data, ever.
- Services: `start_payment` (or resume the pending attempt, same key), `call_gateway` (no DB writes),
  `record_outcome` (idempotent), `refund` (gateway call, then a short transaction; a failed refund is
  logged for staff and can be retried with the same key).
- Gateways (`infrastructure/payments/`): `PaymentGateway` protocol, `TestCardGateway`,
  `TestWalletGateway` (declines above its balance), factory `get_gateway()` from `PAYMENT_GATEWAYS`.

**shipping** *(done)*
- `Shipment` *(done)*: order 1:1 (by label `"orders.Order"`); recipient and address copy (street lines
  encrypted, D18); status PENDING -> PACKED -> SHIPPED -> DELIVERED, or CANCELLED before shipping
  (`services.TRANSITIONS`, `InvalidShipmentTransition`); tracking number (CHECK: required once shipped);
  packed/shipped/delivered/cancelled times. Services take an order id and plain values:
  `create_shipment`, `mark_packed`, `mark_shipped(tracking)`, `mark_delivered`, `cancel_shipment`.
- Staff workflow (D28), in the admin order page: "Mark packed", "Ship…" (tracking form), "Mark
  delivered", "Cancel and refund…" (reason form); bulk "mark packed/delivered" on the list. Each calls
  an orders service that locks the order and moves both status machines in one transaction.
  Permissions `orders.fulfil_order` and `orders.cancel_paid_order`; the order admin stays read-only
  otherwise. Every order cancellation also cancels the shipment.
- Customer emails (D33, `emails.py`): placed (items, total, pay-by time), paid, shipped (tracking
  number), cancelled (reason; "will be refunded" / "has been refunded" when there was a payment);
  none for delivered. `status.py` schedules one per status change with `transaction.on_commit`, so a
  rolled-back change sends nothing and every path (customer, staff, expiry command, late payment) is
  covered. Rendered in the customer's language and timezone; plain text plus an HTML alternative
  (`templates/emails/`, inline styles). Links use `SITE_URL`. No street lines. Sent synchronously
  (no task queue); a failure is logged with the traceback and never raised.

**imports** *(done, D29)*
- `ImportJob` *(done)*: file (storage, random name), original name, format (CSV / JSON Lines), dry run,
  status PENDING / RUNNING / DONE / FAILED, counters (rows read, products created / updated / unchanged,
  rows failed), errors (JSON, at most 1000), file error, started by, uploaded / started / finished times.
  Permission `imports.run_import`.
- Readers (`readers.py`): generators yielding `RawRow(line, data, problem)`; CSV with comma or semicolon
  and Excel BOM; JSON Lines with `parse_float=Decimal`. Whole-file problems raise `ImportFileError`.
- `ProductRow` (Pydantic) -> `catalog.services.upsert_product` (by SKU; empty cells leave fields
  unchanged; category by slug, never created) and `inventory.services.set_on_hand` (ADJUSTMENT of the
  difference, note "import #N"). Each row in its own savepoint; a dry run is one transaction rolled back
  at the end.
- Entry points: admin upload (runs immediately, 5 MB / 20,000 rows, `IMPORT_MAX_*` settings) and the
  `import_products <file> [--dry-run] [--user email]` command (no limit). Error report downloadable as CSV.

**reports** *(done, D30)*
- No tables. `Report` (`managed = False`) only carries the permission `reports.view_reports`.
- Reporting views (migration `0002`, reversible `RunSQL`): `reporting_sales_orders` and
  `reporting_sales_lines` (orders that are paid, shipped or delivered, dated by `paid_at`; cancelled
  and refunded orders are not sales) and `reporting_stock_levels` (on hand, reserved, available per
  product). A later migration changing a table used by a view must drop and re-create the view.
- Engine (`infrastructure/database/engine.py`): SQLAlchemy Core `create_engine()` from Django's
  database settings, read-only transactions enforced by PostgreSQL on every connection.
- Queries (`queries.py`): `text()` SQL with bound parameters: daily sales (every day of the range,
  grouped by local day in the viewer's timezone), top products, low stock (`SHOP_LOW_STOCK_LEVEL`).
  Results are Pydantic DTOs (`schemas.py`). `reports` imports no other app's code (only `apps.common`).
- Pages: `/staff/reports/` (sales), `top-products/`, `low-stock/`, in the admin's look, with a
  "Reports" link in the admin header; date range form (default last 30 days); CSV download of each.

## 5. Workflows

**Checkout** (three phases, so the gateway call never holds database locks):

1. *Placing the order (`place_order`, one transaction).* Validate the cart. Lock the `StockItem` rows
   with `select_for_update()` in product-id order (prevents deadlocks). Check available stock
   (`on_hand - reserved`), create reservations and RESERVE movements. Price the order (Decimal + discount
   strategies). Create Order, OrderItems (snapshots) and Shipment. Commit.
2. *Paying (`pay_order`).* Phase A, one transaction: lock the order, create a PENDING Payment (or resume
   the pending one, same idempotency key). Phase B, outside any transaction: the selected
   `PaymentGateway` is called. (The Payment is created when the customer presses Pay, not when the order
   is placed: an order can have several attempts, e.g. a decline and a retry.)
3. *Phase C, one transaction:* lock the order and the cart, record the result.
   - Success: Payment SUCCEEDED, reservations COMMITTED (`on_hand` and `reserved` both drop, SALE
     movement), Order PAID, the bought quantities removed from the cart (items added later stay).
   - Money arrived but the order can no longer be fulfilled (reservation expired and released, or the
     order was cancelled meanwhile): Order CANCELLED, then phase D refunds outside the transaction.
   - Decline: Payment DECLINED, order stays PENDING_PAYMENT with its reservation; the customer may retry
     until expiry (D11).
   - Expiry: management command `release_expired_reservations` (orders step) calls
     `inventory.services.expire_reservations()`, which returns the units and the expired tokens, then
     cancels the orders with those tokens. Each app changes only its own data (D8, D11).

`payments` never changes order status: it returns a `PaymentResult` and `orders` decides. Order status
changes go through an explicit transition table (`InvalidStatusTransition`) and are recorded in
`OrderStatusHistory`. Payment calls carry an idempotency key.

**Import:** upload a file, stream it row by row, validate each row with a Pydantic model, upsert valid
rows via catalog services, collect failures in the job's error report. One bad row does not abort the file.

**Reporting:** SQLAlchemy Core engine (read-only), SQL aggregation over the reporting views for daily
sales, top products and low stock, returned as Pydantic DTOs and rendered on staff-only pages or as CSV.

## 6a. Deployment (D35)

`compose.prod.yml` runs the production image behind nginx:

```
browser --HTTPS--> nginx (proxy) --HTTP--> gunicorn (app, prod image) ---> PostgreSQL (db)
                     |  /media/products/<32 hex>.webp from the media volume (read-only)
                     |  any other /media/ path: 404 (import uploads stay private)
                     +  X-Request-ID = nginx $request_id, X-Forwarded-Proto
```

- TLS ends at nginx; plain HTTP redirects to `SITE_URL`. Django trusts `X-Forwarded-Proto` only with
  `TRUST_FORWARDED_PROTO=true`, and sends HSTS and `Secure` cookies.
- Static files: WhiteNoise in the app (hashed names, compressed); media: nginx. Only the app writes
  to the media volume.
- The app's health check calls `/health/` over plain HTTP inside the container, so that path is
  exempt from the HTTPS redirect (`SECURE_REDIRECT_EXEMPT`).
- Migrations run as a one-off command before `up`, never automatically on start.
- Own project name and volumes (`shopbase-prod`), settings in the git-ignored `.env.prod`, certificate
  in the git-ignored `deploy/certs/`; `.dockerignore` keeps both out of images.

## 6. Cross-cutting conventions

- **Validation boundary (D17):** Django forms validate HTTP input and build a Pydantic command; services
  accept only the command. Database constraints are the last line of defence.
- **Errors (D20):** `ShopBaseError` in `apps/common/exceptions.py`; each app raises its own subclasses
  from its own `exceptions.py`. Views catch the specific error and turn it into a form error or message.
- **Schema (D5, D19):** Django migrations own the whole schema. Use native constraints and indexes when
  Django can express the rule; use reversible `RunSQL` only for what it cannot. SQLAlchemy never creates tables.
- **Concurrency (D7):** pessimistic row locks in a fixed order plus CHECK constraints as a backstop.
- **Time:** `USE_TZ=True`, UTC storage; `apps/common/clock.py` `Clock` is injected into services that
  depend on "now" (reservation expiry); tests pass `tests/fakes/clock.FakeClock`.
  `TimezoneMiddleware` (`apps/common/middleware.py`) activates the customer's timezone for display. It
  reads the name from the session, so it costs no query per request; `accounts` writes the session value
  at login (`user_logged_in` receiver) and when the profile is saved. A profile change made in the admin
  takes effect at the customer's next login.
- **Logging:** one line per record to stdout with the request ID (`%(asctime)s %(levelname)s %(name)s [%(request_id)s]: %(message)s`). `RequestIdMiddleware` is
  first in the middleware list; it reuses a safe incoming `X-Request-ID` (from the reverse proxy)
  or makes one, and returns it in the response. Both filters in `apps/common/log.py` sit on the
  handler, so they also cover Django's and third-party loggers.
- **Privacy:** log ids, never emails or other personal data; `RedactingFilter` is the safety net
  (masks secrets, phone and street fields, shortens emails, also in tracebacks); error reports hide
  POST passwords, phone and street lines (`sensitive_post_parameters`) and service commands
  (`sensitive_variables`; such a function opens its transaction with `with`, not as a decorator,
  because a wrapper frame would still show the value). Secrets are `SecretStr`; sensitive columns
  are encrypted with Fernet keys (D18) by `apps.common.fields.EncryptedTextField`. Keys come from
  `FIELD_ENCRYPTION_KEYS` (first encrypts, all decrypt; a saved row moves to the newest key). Encrypted
  columns cannot be filtered, sorted or indexed, so the field allows only `isnull` lookups.
- **i18n (D15, D32):** English is the source language; `locale/uk` holds the Ukrainian catalog,
  committed as `.po` and compiled `.mo` (tests check both). `LocaleMiddleware` reads Django's language
  cookie, then `Accept-Language`. `accounts` sets the cookie from the profile at login and on profile
  save, and through the footer switcher (`accounts:set_language`, which also saves a customer's
  choice). Error messages shown with `str(error)` are `gettext_lazy`; data stays in English in the
  database (status reasons are `gettext_noop` and translated when shown; staff-typed text and import
  errors are shown as written). Product content stays single-language. `makemessages` and
  `compilemessages` need GNU gettext (in the dev image only).
- **Static analysis (D36):** `scripts/check.sh` runs ruff (extended rules), mypy with the Django and
  Pydantic plugins, `makemigrations --check`, pip-audit and pytest (which includes `check --deploy`
  and the architecture rules); CI runs the same script.
- **Tests:** PostgreSQL for anything touching the database. External boundaries (payment gateway, clock,
  storage) are replaced with fakes from `tests/fakes/` via dependency injection.

## 7. Implementation order (Step 3)

1. Accounts part 1 (registration, login, logout): done
2. Accounts part 2a (profile, field encryption, `TimezoneMiddleware`): done
   Accounts part 2b (addresses with encrypted street lines, one default address per user): done
3. Catalog part a (categories, products, search, storefront): done
   Catalog part b (storage and product images): done
   Storefront styling (CSS, checklist items 7-9): done; layout rules in `docs/layout.md`
4. Inventory: done
5. Cart: done
6. Pricing, orders and checkout, in parts:
   6a pricing and coupons: done
   6b orders and placing an order (stock reserved, awaiting payment), minimal shipping app for the
      address snapshot, status machine, cancel and expiry command: done
7. Payments: done
8. Shipping and admin: done
9. Imports: done
10. Reports: done
11. Docs and polish, in parts:
    11a request IDs and log redaction: done
    11b i18n (LocaleMiddleware, language from the profile, Ukrainian catalog): done
    11c customer emails: done
    11d documentation site (Zensical + mkdocstrings, D34): done
    11e serving media in production (nginx in compose.prod.yml, D35): done

Each slice ships with tests, an updated evaluation checklist and an updated `CLAUDE.md` status.
